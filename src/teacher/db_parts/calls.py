# -*- coding: utf-8 -*-
"""TeacherDB · calls 域。

由 src/teacher/db.py 拆分而来；首个参数 _db 是 TeacherDB 实例。
"""
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

from .base import CALL_KEEP, INDEXES, SCHEMA, UNSORTED_SUB, _DAY, _day_range


__all__ = ("add_call", "rename_student", "set_call_state", "take_calls", "call_owner", "help_state", "close_help", "call_states", "set_ban_help", "ban_help")


def add_call(_db, klass, student, host, kind, text="", qid="",
             src="teacher", state="pending"):
    """记一条呼叫/求助，返回它的 id。"""
    now = int(time.time())
    with _db._lock:
        cur = _db.con.execute(
            "INSERT INTO calls(klass,student,host,src,kind,text,qid,"
            "state,ts,ack_ts) VALUES(?,?,?,?,?,?,?,?,?,0)",
            (klass or "", student or "", host or "", src, kind,
             text or "", str(qid or ""), state, now))
        _db.con.commit()
        return cur.lastrowid


def rename_student(_db, klass, student, new_klass, new_student):
    """把某个学生（班级 + 姓名）的历史记录整体改名。

    返回 ``(成绩条数, 在线行数, 呼叫行数)``。

    ★ 为什么三张表一起改：教师端全靠 **(班级, 姓名)** 认人。
      只改 reports 会出现"成绩挂在新名字上、在线状态还留在旧名字里"，
      学生页立刻多出一个幽灵行，老师点名时会以为来了两个人。
      ``seen`` 主键是 ``(student, host)``，改名还可能撞上"新身份已有的同机位
      行"，所以先把会撞的旧行删掉（新身份那行才是当前状态）。

    ★ 归档区（archives）**不动**：那是当时的快照，改了反而失真 ——
      老师要的是"那节课当时是谁"，不是"后来改成了谁"。
    """
    new_klass = str(new_klass or "").strip()
    new_student = str(new_student or "").strip()
    if not new_student:
        raise ValueError("新姓名不能为空")
    if new_klass == klass and new_student == student:
        return (0, 0, 0)
    with _db._lock:
        try:
            _db.con.execute(
                "DELETE FROM seen WHERE klass=? AND student=?"
                " AND host IN (SELECT host FROM seen WHERE student=?)",
                (klass, student, new_student))
            n_seen = _db.con.execute(
                "UPDATE seen SET klass=?, student=?"
                " WHERE COALESCE(klass,'')=? AND student=?",
                (new_klass, new_student, klass, student)).rowcount
            n_rep = _db.con.execute(
                "UPDATE reports SET klass=?, student=?"
                " WHERE COALESCE(klass,'')=? AND student=?",
                (new_klass, new_student, klass, student)).rowcount
            n_call = _db.con.execute(
                "UPDATE calls SET klass=?, student=?"
                " WHERE COALESCE(klass,'')=? AND student=?",
                (new_klass, new_student, klass, student)).rowcount
            _db.con.commit()
        except Exception:
            _db.con.rollback()
            raise
    _db._cache_drop()      # 可能改出了一个新班级，班级下拉要重算
    return (n_rep, n_seen, n_call)


def set_call_state(_db, cid, state):
    """改一条呼叫的状态（学生端回执 / 老师手动处理）。"""
    try:
        cid = int(cid)
    except Exception:
        return 0
    with _db._lock:
        cur = _db.con.execute(
            "UPDATE calls SET state=?, ack_ts=? WHERE id=?",
            (state, 0 if state == "pending" else int(time.time()), cid))
        _db.con.commit()
        return cur.rowcount


def take_calls(_db, klass, student, limit=8):
    """学生端来取"发给我的、还没送达的"呼叫：``[{id,kind,text,qid,ts}]``。

    ★ 在**取走的那一刻**就标 seen，而不是等学生端回 call_ack：
      取走 = 这条 JSON 已经写进 TCP 连接（局域网基本不会丢），
      若等 ack 才标，学生端崩一次就会反复弹同一个窗。
      学生点「我已完成」再推 done，老师那边照样看得见"他确认了"。

    ``limit`` 防止一次塞一屏（正常也就一两条）。
    """
    if not student:
        return []
    now = int(time.time())
    with _db._lock:
        rows = _db.con.execute(
            "SELECT id,kind,text,qid,ts FROM calls WHERE src='teacher'"
            " AND COALESCE(klass,'')=? AND COALESCE(student,'')=?"
            " AND state='pending' AND ts>=? ORDER BY id LIMIT ?",
            (klass or "", student, now - CALL_KEEP, limit)).fetchall()
        if rows:
            _db.con.executemany(
                "UPDATE calls SET state='seen', ack_ts=? WHERE id=?",
                [(now, r[0]) for r in rows])
            _db.con.commit()
    return [{"id": r[0], "kind": r[1], "text": r[2] or "",
             "qid": r[3] or "", "ts": r[4] or 0} for r in rows]


def call_owner(_db, cid):
    """某条呼叫是发给谁的：``(klass, student)``；不存在返回 None。

    用途：学生端回执时**核对这条呼叫确实是发给他的**。教室里谁都能连教师端，
    不能让学生 A 随手把发给学生 B 的呼叫标成"已完成"。
    """
    try:
        cid = int(cid)
    except Exception:
        return None
    row = _db.q.execute(
        "SELECT COALESCE(klass,''), COALESCE(student,'') FROM calls"
        " WHERE id=?", (cid,)).fetchone()
    return (row[0], row[1]) if row else None


def help_state(_db, klass, student):
    """这个学生当前的求助状态：``open`` / ``handled`` / ``cancel`` / ``""``。

    学生端每次轮询都会拿到它 —— 老师在教师端点了「已处理」，
    学生那边的「求指教」按钮才能自己复原，不用学生再点一次。
    """
    if not student:
        return ""
    row = _db.q.execute(
        "SELECT state FROM calls WHERE src='student' AND kind='help'"
        " AND COALESCE(klass,'')=? AND COALESCE(student,'')=?"
        " AND ts>=? ORDER BY id DESC LIMIT 1",
        (klass or "", student, int(time.time()) - CALL_KEEP)).fetchone()
    return (row[0] if row else "") or ""


def close_help(_db, klass, student, state="handled"):
    """把该生**尚未处理**的求助收掉（老师点了已处理 / 学生自己撤回）。"""
    with _db._lock:
        cur = _db.con.execute(
            "UPDATE calls SET state=?, ack_ts=? WHERE src='student'"
            " AND kind='help' AND state='open'"
            " AND COALESCE(klass,'')=? AND COALESCE(student,'')=?",
            (state, int(time.time()), klass or "", student or ""))
        _db.con.commit()
        return cur.rowcount


def call_states(_db, klass=None):
    """每个学生**当前**的呼叫状态：``{(班级, 姓名): {...}}``。

    只取最近 :data:`CALL_KEEP` 内的记录，同一人取**最后一条**（后来的覆盖
    先前的）—— "老师点名 → 学生确认 → 老师结束"这条链自然收敛到最新状态，
    界面不用自己算时序。

    返回项的字段：``id/klass/student/host/src/kind/text/qid/state/ts``。
    """
    # ★ 5.1.3：`kind='close'` 只是"叫学生端关窗"的一次性指令，
    #   不是一种状态。它默认 state='pending'，排在最后一条时会盖住
    #   真正的"已结束"状态 —— 老师点「结束呼叫」后卡片反而还在黄铃。
    #   这里把它排除，状态永远取最近一条**真实**呼叫。
    sql = ("SELECT id,klass,student,host,src,kind,text,qid,state,ts"
           " FROM calls WHERE ts>=? AND COALESCE(kind,'')<>'close'")
    args = [int(time.time()) - CALL_KEEP]
    if klass:
        sql += " AND klass=?"
        args.append(klass)
    sql += " ORDER BY id"
    out = {}
    for (cid, k, stu, host, src, kind, text, qid, state, ts) in \
            _db.q.execute(sql, args).fetchall():
        out[(k or "", stu or "")] = {
            "id": cid, "klass": k or "", "student": stu or "",
            "host": host or "", "src": src or "", "kind": kind or "",
            "text": text or "", "qid": qid or "", "state": state or "",
            "ts": ts or 0}
    return out


def set_ban_help(_db, on):
    """一键「禁止请教」：开启后学生端求指教无法点击/生效。"""
    _db.set_flag("ban_help", "1" if on else "0")


def ban_help(_db):
    """当前是否禁止请教。"""
    return _db.get_flag("ban_help") == "1"

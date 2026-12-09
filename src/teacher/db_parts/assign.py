# -*- coding: utf-8 -*-
"""TeacherDB · assign 域。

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


__all__ = ("assign_set", "timer_presets", "assign_extend", "assign_clear", "assign_get", "has_reports_after", "assign_progress", "assign_class_progress", "mark_assign_done", "assign_round_progress", "assign_round_answered", "mark_round_completions", "completed_map", "points_map", "points_of", "points_summary", "clear_points")


def assign_set(_db, qids, klass="", duration=None, auto_sec=0,
               on_expire="none"):
    """老师下发这批题（替换上一次的下发）。

    ★ 4.3.1 同时记下 ``base_id`` = 下发那一刻 reports 表最后一行的 id。
      本轮进度一律只认 ``id > base_id`` 的成绩：学生端上报的 ts 只有
      整秒精度，教师端下发时刻是浮点秒，靠 ts>=下发时刻 在同一秒内连发
      两轮（选错题立刻重发）时无法区分，上一轮满分会被算进新轮。
    """
    # ★ 5.1.3：题号去重（保序）。原来不去重，勾选时同一题被算两次，
    #   total 就会比真实题数大 1 —— 学生把全部题做满也只显示 16/17，
    #   全班永远达不到"完成"，下发状态退不掉。
    ids = list(dict.fromkeys(
        int(x) for x in (qids or []) if str(x).strip().isdigit()))
    with _db._lock:
        try:
            row = _db.con.execute(
                "SELECT COALESCE(MAX(id),0) FROM reports").fetchone()
            base_id = int((row[0] if row else 0) or 0)
        except Exception:
            base_id = 0
        now = time.time()
        # ★ 5.1.1 计时：duration=None/0 → 不计时；否则 deadline = now + duration。
        #   duration 是老师手改的秒数，auto_sec 留着回显"自动本该多少"。
        dur = 0
        try:
            dur = max(0, int(duration or 0))
        except (TypeError, ValueError):
            dur = 0
        dur = min(dur, 12 * 3600)          # 上限 12 小时，挡住乱填
        deadline = (now + dur) if dur else 0.0
        # ★ 5.1.2：DELETE + INSERT 必须是**一个原子动作**。
        #   原来这两句裸跑：万一 INSERT 抛错（磁盘满、列被改、库被锁），
        #   DELETE 已经生效、commit 没执行 —— 事务悬在那儿，下一次任意
        #   commit 就会把"空的下发"落库，学生端题目栏凭空恢复全部题目。
        #   现在失败就回滚，做到"要么全换、要么保持上一轮"。
        try:
            _db.con.execute("DELETE FROM assign")
            if ids:
                _db.con.execute(
                    "INSERT INTO assign(id,ts,qids,klass,base_id,"
                    "duration_sec,deadline_ts,auto_sec,on_expire) "
                    "VALUES(1,?,?,?,?,?,?,?,?)",
                    (now, ",".join(str(i) for i in ids),
                     klass or "", base_id, dur, deadline,
                     int(auto_sec or dur), on_expire or "none"))
            _db.con.commit()
        except Exception:
            try:
                _db.con.rollback()
            except Exception:
                pass
            raise
    return ids


def timer_presets(_db):
    """``{"op": 180, "choice": 120}`` —— 单题预设秒数。"""
    def _get(key, dflt):
        try:
            v = int((_db.get_flag(key) or "").strip())
            return v if 30 <= v <= 1800 else dflt
        except (TypeError, ValueError):
            return dflt
    return {"op": _get(_db.TIMER_OP_KEY, 180),
            "choice": _get(_db.TIMER_CHOICE_KEY, 120)}


def assign_extend(_db, sec):
    """把本轮截止时间往后推 ``sec`` 秒（「+1 分钟」）。"""
    try:
        add = max(1, min(3600, int(sec)))
    except (TypeError, ValueError):
        return None
    with _db._lock:
        row = _db.q.execute(
            "SELECT deadline_ts, duration_sec FROM assign WHERE id=1").fetchone()
        if not row or not float(row[0] or 0):
            return None
        new_dl = float(row[0]) + add
        _db.con.execute(
            "UPDATE assign SET deadline_ts=?, duration_sec=COALESCE(duration_sec,0)+? "
            "WHERE id=1", (new_dl, add))
        _db.con.commit()
    return new_dl


def assign_clear(_db):
    """结束下发（学生端下次轮询就恢复普通列表）。"""
    with _db._lock:
        _db.con.execute("DELETE FROM assign")
        _db.con.commit()


def assign_get(_db):
    """当前下发 ``{"ids", "ts", "klass", "base_id"}``，没有则 None。"""
    try:
        r = _db.q.execute(
            "SELECT ts, qids, klass, COALESCE(base_id,0), "
            "COALESCE(duration_sec,0), COALESCE(deadline_ts,0), "
            "COALESCE(auto_sec,0), COALESCE(on_expire,'none') "
            "FROM assign WHERE id=1").fetchone()
    except Exception:
        # 极老库还没补上 base_id 列时退回三列查询。
        try:
            r = _db.q.execute(
                "SELECT ts, qids, klass FROM assign WHERE id=1").fetchone()
            r = tuple(r) + (0,) if r else None
        except Exception:
            return None
    if not r:
        return None
    ids = [int(x) for x in (r[1] or "").split(",") if x.strip().isdigit()]
    if not ids:
        return None
    return {"ids": ids, "ts": r[0] or 0, "klass": r[2] or "",
            "base_id": int(r[3] or 0),
            "duration_sec": int(r[4] or 0),
            "deadline_ts": float(r[5] or 0),
            "auto_sec": int(r[6] or 0),
            "on_expire": str(r[7] or "none")}


def has_reports_after(_db, base_id):
    """本轮下发之后有没有任何新成绩（判断"自动结束下发"够不够格用）。"""
    try:
        row = _db.q.execute(
            "SELECT 1 FROM reports WHERE id > ? LIMIT 1",
            (int(base_id or 0),)).fetchone()
        return bool(row)
    except Exception:
        return False


def assign_progress(_db, klass, student, ids, since=0, base_id=0):
    """这位同学在**本轮**下发的题里算完成的有几道 → ``(完成题数, 总题数)``。

    ★ 判满分用「有没有哪一次提交 score >= total」，不是取 MAX(score) 再比 ——
      后者会把"满分那次的满分"和"另一次的低满分"配错对。
    ★ 4.3.1 用 ``base_id`` 水位线切分轮次；5.1.3 起补上"下发前已满分"的题
      （见 ``_done_qid_sql``），否则"先打开做对、再下发"的那道题永远算不进来，
      学生做完了还显示 16/17。
    """
    if not ids or not student:
        return (0, len(ids or []))
    sql, args = _db._done_qid_sql(ids, base_id, since, klass, student)
    try:
        row = _db.q.execute(
            "SELECT COUNT(DISTINCT qid) FROM (%s)" % sql, args).fetchone()
        done = int((row[0] if row else 0) or 0)
    except Exception:
        return (0, len(ids))
    return (min(done, len(ids)), len(ids))


def assign_class_progress(_db, klass, ids, since=0, base_id=0,
                          since_act=None):
    """全班在这批下发题上的完成度 → ``(参与人数, 已完成人数)``。

    ★ 4.2.3「全班做完自动结束下发」的判据：
      · 参与人 = 自下发以来有过活动的学生（``seen.last_seen >= since``）。
        没登录的不算，不会因为一个人卡住全班。
      · 完成 = 下发的**每道**题都算完成（与 assign_progress 同一口径）。
      klass 为空 = 不限班（按 (klass, student) 去重）。
    """
    if not ids:
        return (0, 0)
    inner, inner_args = _db._done_qid_sql(ids, base_id, since, klass, None)
    w = " AND klass=?" if klass else ""
    # 参与人按**下发之后**有过活动的人算（有人早早离线不该卡住全班）；
    # 成绩判定用 since（本堂开始），两件事不要混。
    act_since = int(since_act if since_act is not None else (since or 0))
    act_args = [act_since] + ([klass] if klass else [])
    sql = ("SELECT COUNT(*), "
           "SUM(CASE WHEN IFNULL(dn.n, 0) >= %d THEN 1 ELSE 0 END) "
           "FROM (SELECT klass, student FROM seen "
           "      WHERE last_seen >= ?%s GROUP BY klass, student) act "
           "LEFT JOIN ("
           "  SELECT klass, student, COUNT(DISTINCT qid) AS n FROM (%s) "
           "  GROUP BY klass, student"
           ") dn ON dn.klass = act.klass AND dn.student = act.student"
           % (len(ids), w, inner))
    try:
        r = _db.q.execute(sql, act_args + inner_args).fetchone()
    except Exception:
        return (0, 0)
    return (int(r[0] or 0), int(r[1] or 0))


def mark_assign_done(_db, ts, klass, student, done, total):
    """记一次「本轮下发题全部满分」→ 是否新记了一行。

    唯一键 ``(ts, klass, student)`` + ``INSERT OR IGNORE``：学生端每 2.5
    秒轮询一次，做完那一轮会反复回来，一人一轮只能 +1。
    """
    if not student or not ts:
        return False
    try:
        with _db._lock:
            cur = _db.con.execute(
                "INSERT OR IGNORE INTO assign_points"
                "(ts,klass,student,done,total,finished_at) "
                "VALUES(?,?,?,?,?,?)",
                (float(ts), str(klass or ""), str(student),
                 int(done or 0), int(total or 0), int(time.time())))
            _db.con.commit()
        return cur.rowcount > 0
    except Exception:
        return False


def assign_round_progress(_db, ids, since=0, klass=None, base_id=0):
    """全班在本轮下发题上「各完成几道」→ ``{(klass, student): done}``。

    教师端网格/分组卡一次拿全，不要 56 个人各跑一条 SQL。
    """
    if not ids:
        return {}
    inner, args = _db._done_qid_sql(ids, base_id, since, klass, None)
    sql = ("SELECT klass, student, COUNT(DISTINCT qid) FROM (%s) "
           "GROUP BY 1,2" % inner)
    try:
        rows = _db.q.execute(sql, args).fetchall()
    except Exception:
        return {}
    n = len(ids)
    return {(r[0] or "", r[1] or ""): min(n, int(r[2] or 0))
            for r in rows}


def assign_round_answered(_db, ids, since=0, klass=None, base_id=0):
    """本轮下发题里「学生至少提交过一次」的去重题数 → ``{(klass, student): n}``。

    与 ``assign_round_progress`` 的区别：后者只数**满分**题；这里数**已交**
    （部分得分也算），用于卡片区分“未开始 / 作答中 / 已交齐”。
    下发前已经满分的题仍按 5.1.3 的口径算已交，否则会出现“全对 1 题但
    已交 0 题”的矛盾。
    """
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    w_k = " AND klass=?" if klass else ""
    extra = [klass] if klass else []
    base = int(base_id or 0)
    since = int(since or 0)
    if base:
        inner = (
            "SELECT klass, student, qid FROM reports "
            "WHERE qid IN (%s) AND id > ? AND ts >= ?%s"
            " UNION "
            "SELECT r.klass, r.student, r.qid FROM reports r "
            "WHERE r.qid IN (%s) AND r.total>0 AND r.score>=r.total "
            "AND r.id <= ? AND r.ts >= ?"
            " AND NOT EXISTS (SELECT 1 FROM reports r2"
            "   WHERE r2.klass=r.klass AND r2.student=r.student"
            "   AND r2.qid=r.qid AND r2.id > ?)%s"
            % (ph, w_k, ph, w_k)
        )
        args = (list(ids) + [base, since] + extra
                + list(ids) + [base, since, base] + extra)
    else:
        inner = ("SELECT klass, student, qid FROM reports "
                 "WHERE qid IN (%s) AND ts >= ?%s" % (ph, w_k))
        args = list(ids) + [since] + extra
    try:
        rows = _db.q.execute(
            "SELECT klass, student, COUNT(DISTINCT qid) FROM (%s) "
            "GROUP BY 1,2" % inner, args).fetchall()
    except Exception:
        return {}
    n = len(ids)
    return {(r[0] or "", r[1] or ""): min(n, int(r[2] or 0))
            for r in rows}


def mark_round_completions(_db, ts, ids, since=0, klass=None, base_id=0):
    """把本轮已经全对的人**全部**落库（自动清 assign 之前必须调用）。

    全班做完时内核会删掉 assign 行，题号一没就再也算不出谁完成过；
    而且最后做完的那位可能还没轮到下一次轮询。这里按 reports 全量
    扫一遍补名单，返回新记上的行数。
    """
    prog = _db.assign_round_progress(ids, since, klass, base_id)
    n = len(ids)
    made = 0
    for (k, stu), done in prog.items():
        if done >= n and _db.mark_assign_done(ts, k, stu, done, n):
            made += 1
    return made


def completed_map(_db, ts=None):
    """本轮已完成名单 → ``{"班级\\u0000姓名", …}``。

    ``ts`` 给下发时刻就只认这一轮；不给（或给 0）则认**最近一轮**。
    4.3.1：全班做完时内核会自动清掉 assign 表，题号一没就再也算不出
    谁完成过 —— 教师端仍要显示绿边完成态，就得从积分表里把刚结束
    那一轮的名单读回来。下课 / 上课都会 clear_points，所以这里天然
    只可能读到本堂的最后一轮，不会串堂。
    """
    try:
        if not ts:
            row = _db.q.execute(
                "SELECT MAX(ts) FROM assign_points").fetchone()
            ts = (row[0] if row else 0) or 0
        if not ts:
            return set()
        # 精确匹配轮次时间戳：ABS(ts-?)<0.001 的容差会把同一秒内连发的
        # 两轮并成一轮（ts 是浮点下发时刻，一轮一人一行的唯一键）。
        rows = _db.q.execute(
            "SELECT COALESCE(klass,''), student FROM assign_points "
            "WHERE ts=?", (float(ts),)).fetchall()
    except Exception:
        return set()
    return {"%s\u0000%s" % (r[0] or "", r[1] or "") for r in rows}


def points_map(_db, since=0, klass=None):
    """本堂累计积分 → ``{"班级\\u0000姓名": 满分完成轮数}``。"""
    w = " AND klass=?" if klass else ""
    args = [int(since or 0)] + ([klass] if klass else [])
    try:
        rows = _db.q.execute(
            "SELECT COALESCE(klass,''), student, COUNT(*) "
            "FROM assign_points WHERE ts>=?%s GROUP BY 1,2" % w,
            args).fetchall()
    except Exception:
        return {}
    return {"%s\u0000%s" % (r[0] or "", r[1] or ""): int(r[2] or 0)
            for r in rows}


def points_of(_db, klass, student, since=None):
    """这位同学本堂积分；``since`` 不给就读当前课堂的上课时刻。"""
    if since is None:
        _sk, since = _db.classroom_scope()
    if not student:
        return 0
    try:
        r = _db.q.execute(
            "SELECT COUNT(*) FROM assign_points "
            "WHERE COALESCE(klass,'')=? AND student=? AND ts>=?",
            (str(klass or ""), str(student), int(since or 0))).fetchone()
    except Exception:
        return 0
    return int(r[0] or 0)


def points_summary(_db, since=0):
    """下课归档用：本堂积分总表（按轮数降序）。"""
    try:
        rows = _db.q.execute(
            "SELECT COALESCE(klass,''), student, COUNT(*) AS n "
            "FROM assign_points WHERE ts>=? GROUP BY 1,2 "
            "ORDER BY n DESC, 1, 2", (int(since or 0),)).fetchall()
    except Exception:
        return []
    return [{"班级": r[0] or "", "姓名": r[1] or "",
             "满分完成轮数": int(r[2] or 0)} for r in rows]


def clear_points(_db):
    """下课（归档写完后）/ 上课开新周期时清空积分表。"""
    with _db._lock:
        _db.con.execute("DELETE FROM assign_points")
        _db.con.commit()

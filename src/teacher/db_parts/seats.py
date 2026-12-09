# -*- coding: utf-8 -*-
"""TeacherDB · seats 域。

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


__all__ = ("seat_map", "seat_plan", "_seat_log", "seat_history", "seat_set", "seat_swap", "seat_clear", "seat_place", "seat_auto", "seat_from_online", "seat_clear_all", "check_seat")


def seat_map(_db, klass):
    """该班座位表：``{座号: {"id","student"}}`` + ``{学生: 座号}``。"""
    rows = _db.roster_rows(klass or None) if klass else []
    by_seat, by_name = {}, {}
    for r in rows:
        sk = _db._seat_key(r.get("seat"))
        if not sk:
            continue
        by_seat[sk] = {"id": r["id"], "student": r["student"]}
        by_name.setdefault(r["student"], sk)
    return by_seat, by_name


def seat_plan(_db, klass):
    """给界面用：名单 + 座位 + 最近调整。"""
    k = str(klass or "").strip()
    by_seat, by_name = _db.seat_map(k)
    rows = _db.roster_rows(k)
    unseated = [{"id": r["id"], "student": r["student"]}
                for r in rows if not _db._seat_key(r.get("seat"))]
    return {"rows": rows, "bySeat": by_seat, "byName": by_name,
            "unseated": unseated,
            "log": _db.seat_history(k, 12),
            "count": len(rows), "seated": len(by_seat)}


def _seat_log(_db, klass, student, frm, to, kind=""):
    try:
        _db.con.execute(
            "INSERT INTO seat_log(klass, student, from_seat, to_seat, kind, ts)"
            " VALUES(?,?,?,?,?,?)",
            (klass, student, frm, to, kind, int(time.time())))
        _db.con.commit()
    except Exception:
        pass


def seat_history(_db, klass, limit=12):
    sql = ("SELECT student, from_seat, to_seat, kind, ts FROM seat_log"
           + (" WHERE klass=?" if klass else "")
           + " ORDER BY ts DESC LIMIT ?")
    args = ([klass] if klass else []) + [int(limit)]
    return [{"student": r[0], "from": r[1] or "", "to": r[2] or "",
             "kind": r[3] or "", "ts": r[4] or 0}
            for r in _db.q.execute(sql, args).fetchall()]


def seat_set(_db, klass, student, seat, kind="manual", quiet=False):
    """把某人放到某个座位；该座位原来的人**不自动挪走**，由调用方决定。"""
    k = str(klass or "").strip()
    n = str(student or "").strip()
    sk = _db._seat_key(seat)
    if not (k and n):
        return False
    row = _db.q.execute(
        "SELECT id, seat FROM roster WHERE klass=? AND student=? LIMIT 1",
        (k, n)).fetchone()
    if not row:
        return False
    old = _db._seat_key(row[1])
    _db.con.execute(
        "UPDATE roster SET seat=?, updated_at=? WHERE id=?",
        (sk, int(time.time()), row[0]))
    _db.con.commit()
    if not quiet and old != sk:
        _db._seat_log(k, n, old, sk, kind)
    return True


def seat_swap(_db, klass, seat_a, seat_b):
    """两个座位互换（任一边为空就是"搬过去"）。"""
    k = str(klass or "").strip()
    a, b = _db._seat_key(seat_a), _db._seat_key(seat_b)
    if not (k and a and b) or a == b:
        return False
    by_seat, _ = _db.seat_map(k)
    pa, pb = by_seat.get(a), by_seat.get(b)
    if not pa and not pb:
        return False
    if pa:
        _db.seat_set(k, pa["student"], b, "swap", quiet=True)
    if pb:
        _db.seat_set(k, pb["student"], a, "swap", quiet=True)
    names = " ↔ ".join([x for x in [(pa or {}).get("student", ""),
                                    (pb or {}).get("student", "")] if x])
    _db._seat_log(k, names, a, b, "swap")
    return True


def seat_clear(_db, klass, seat):
    k = str(klass or "").strip()
    sk = _db._seat_key(seat)
    by_seat, _ = _db.seat_map(k)
    occ = by_seat.get(sk)
    if not occ:
        return False
    _db.con.execute(
        "UPDATE roster SET seat='', updated_at=? WHERE id=?",
        (int(time.time()), occ["id"]))
    _db.con.commit()
    _db._seat_log(k, occ["student"], sk, "", "clear")
    return True


def seat_place(_db, klass, seat, student):
    """把某人安排到某座：该座原来的人 → 如果这人原来有座就跟他换，否则清出来。"""
    k = str(klass or "").strip()
    n = str(student or "").strip()
    sk = _db._seat_key(seat)
    if not (k and n and sk):
        return False
    by_seat, by_name = _db.seat_map(k)
    occ = (by_seat.get(sk) or {}).get("student", "")
    mine = by_name.get(n, "")
    if occ == n:
        return True
    if occ:
        if mine:
            _db.seat_set(k, occ, mine, "swap", quiet=True)
        else:
            _db.seat_clear(k, sk)
    return _db.seat_set(k, n, sk, "place")


def seat_auto(_db, klass, start=1):
    """按名单顺序（姓名排序）从 start 号起依次排座 —— 第一次用的"一键排座"。"""
    k = str(klass or "").strip()
    if not k:
        return 0
    rows = _db.roster_rows(k)
    n = 0
    for i, r in enumerate(rows):
        _db.seat_set(k, r["student"], str(int(start) + i), "auto", quiet=True)
        n += 1
    if n:
        _db._seat_log(k, "", "", "%d 号起共 %d 人" % (int(start), n), "auto")
    return n


def seat_from_online(_db, klass):
    """按**当前在线机器**回填座位：学生已经坐好了，老师点一下即可成表。

    取 seen 里最近一次心跳的 ip → 机号；只处理本班、且能解析出机号的记录。
    """
    k = str(klass or "").strip()
    if not k:
        return 0
    rows = _db.q.execute(
        "SELECT student, ip, MAX(last_seen) FROM seen"
        " WHERE klass=? GROUP BY student", (k,)).fetchall()
    n = 0
    for student, ip, _ts in rows:
        sk = _db._seat_key(_db.seat_no(ip))
        if not sk:
            continue
        if _db.seat_set(k, student, sk, "from_online", quiet=True):
            n += 1
    if n:
        _db._seat_log(k, "", "", "按当前在线回填 %d 人" % n, "from_online")
    return n


def seat_clear_all(_db, klass):
    k = str(klass or "").strip()
    if not k:
        return 0
    cur = _db.con.execute(
        "UPDATE roster SET seat='', updated_at=? WHERE klass=? AND COALESCE(seat,'')<>''",
        (int(time.time()), k))
    _db.con.commit()
    _db._seat_log(k, "", "", "清空座位表", "clear_all")
    return int(cur.rowcount or 0)


def check_seat(_db, klass, student, seat_no):
    """座位判定：``ok`` / ``wrong_seat``（附带 occupant / mine）。

    规则（老师指定座位 → 就该按座位坐）：
      · 该班没排座位表        → 不校验座位（老师还没排，别耽误上课）
      · 取不到机号            → 不校验（IP 异常不是学生的错）
      · 这台机器就是他自己    → 过
      · 这台机器是别人        → wrong_seat（带 occupant 与 mine）
      · 这台机器空着、但他有指定座位 → wrong_seat（带 mine，让他回自己座位）
      · 这台机器空着、他也没指定座位 → 过（允许自由入座）
    """
    k = str(klass or "").strip()
    n = str(student or "").strip()
    sk = _db._seat_key(seat_no)
    if not (k and n and sk):
        return {"status": "ok"}
    try:
        by_seat, by_name = _db.seat_map(k)
    except Exception:
        return {"status": "ok"}
    if not by_seat:
        return {"status": "ok"}
    mine = by_name.get(n, "")
    occ = (by_seat.get(sk) or {}).get("student", "")
    if occ == n:
        return {"status": "ok", "seat": sk, "mine": mine}
    if occ:
        return {"status": "wrong_seat", "seat": sk, "occupant": occ, "mine": mine}
    if mine and mine != sk:
        return {"status": "wrong_seat", "seat": sk, "occupant": "", "mine": mine}
    return {"status": "ok", "seat": sk, "mine": mine}

# -*- coding: utf-8 -*-
"""TeacherDB · progress 域。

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


__all__ = ("teach_progress_set", "teach_progress_current", "teach_progress_all", "teach_progress_observed", "teach_progress_taught", "teach_progress_cancel", "teach_progress_overview", "teach_progress_history")


def teach_progress_set(_db, klass, qid, qids=None, qtitle="", subject="",
                       note="", source="manual", lesson_id=None):
    """记一条授课进度。qids 是本次一组题，qid 是当前题。"""
    with _db._lock:
        _db.con.execute(
            "INSERT INTO teach_progress(klass,lesson_id,qids,qid,qtitle,"
            "subject,note,source,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (str(klass or "").strip(), lesson_id,
             json.dumps(qids or [], ensure_ascii=False), int(qid or 0),
             qtitle or "", subject or "", note or "",
             source or "manual", int(time.time())))
        _db.con.commit()
    return True


def teach_progress_current(_db, klass):
    """某班当前进度；没手动记录时从长期/活动明细自动推断，并标注来源。"""
    klass = str(klass or "").strip()
    if not klass:
        return None
    row = _db.q.execute(
        "SELECT klass,qid,qids,qtitle,subject,note,source,updated_at "
        "FROM teach_progress WHERE klass=? ORDER BY updated_at DESC,id DESC LIMIT 1",
        (klass,)).fetchone()
    if row:
        return _db._tp_dict(row)
    row = _db.q.execute(
        "SELECT qid,subject,ts FROM lesson_reports WHERE klass=? "
        "ORDER BY ts DESC,id DESC LIMIT 1", (klass,)).fetchone()
    if not row:
        row = _db.q.execute(
            "SELECT qid,subject,ts FROM reports WHERE klass=? "
            "AND COALESCE(demo,0)=0 ORDER BY ts DESC,id DESC LIMIT 1",
            (klass,)).fetchone()
    if not row or not row[0]:
        return None
    return {"klass": klass, "qid": int(row[0]), "qids": [int(row[0])],
            "qtitle": "", "subject": row[1] or "", "note": "",
            "source": "auto", "updated_at": int(row[2] or 0)}


def teach_progress_all(_db):
    """按班总览：每个班一条当前进度，按更新时间倒序。"""
    klasses = set()
    try:
        klasses.update(_db.klass_book() or [])
    except Exception:
        pass
    for sql in ("SELECT DISTINCT klass FROM teach_progress",
                "SELECT DISTINCT klass FROM lesson_reports",
                "SELECT DISTINCT klass FROM reports"):
        try:
            for r in _db.q.execute(sql):
                if r[0]:
                    klasses.add(str(r[0]).strip())
        except Exception:
            pass
    out = []
    for k in sorted(x for x in klasses if x):
        cur = _db.teach_progress_current(k)
        if cur:
            out.append(cur)
    out.sort(key=lambda x: -(x.get("updated_at") or 0))
    return out


def teach_progress_observed(_db, klass):
    """某班学生**实际练过**的题：``{qid: 最近一次练习时间}``。

    这是进度自动化的第二条腿：老师不一定每道题都「下发」，但学生只要
    在教师端留下了这道题的作答，就一定上过 / 练过。把它并进「已覆盖」，
    不需要老师再手动点一遍，也不会因为忘记录而漏掉。
    """
    k = str(klass or "").strip()
    if not k:
        return {}
    rows = _db.q.execute(
        "SELECT qid, MAX(ts) FROM ("
        "  SELECT qid, ts FROM lesson_reports WHERE klass=?"
        "  UNION ALL"
        "  SELECT qid, ts FROM reports WHERE klass=? AND COALESCE(demo,0)=0"
        ") WHERE qid IS NOT NULL GROUP BY qid",
        (k, k)).fetchall()
    out = {}
    for qid, ts in rows:
        try:
            qi = int(qid)
        except (TypeError, ValueError):
            continue
        if qi:
            out[qi] = int(ts or 0)
    return out


def teach_progress_taught(_db, klass):
    """某班**已覆盖**题集合：manual/auto/undo + 学生实际练过（observed）。

    ★ 5.0.9 起「已讲」不再只看 manual：
      · 下发题目 = 讲过（source=auto，见 /teacher/assign）；
      · 老师口头讲、没下发的，仍可手动记（manual）；
      · 记错了点「取消」→ 写一条 undo，**比它更早的标记作废**；
      · 学生练过但老师没点下发的题 → source=observed，自动补进覆盖。
    ★ undo 是显式否决：只要这道题在 teach_progress 里出现过（含 undo），
      就不再由 observed 自动补回来，避免“取消了又冒出来”。
    """
    k = str(klass or "").strip()
    if not k:
        return {}
    rows = _db.q.execute(
        "SELECT qids, source FROM teach_progress WHERE klass=?"
        " ORDER BY updated_at ASC, id ASC", (k,)).fetchall()
    taught = {}
    touched = set()
    for raw, src in rows:
        try:
            ids = json.loads(raw or "[]")
        except Exception:
            ids = []
        for q in ids or []:
            try:
                qi = int(q)
            except (TypeError, ValueError):
                continue
            touched.add(qi)
            if src == "undo":
                taught.pop(qi, None)
            else:
                taught[qi] = src or "manual"
    for qi in _db.teach_progress_observed(k):
        if qi not in touched:
            taught[qi] = "observed"
    return taught


def teach_progress_cancel(_db, klass, qid):
    """取消某题「已讲」（写一条 undo 记录，不改历史）。"""
    k = str(klass or "").strip()
    try:
        qi = int(qid)
    except (TypeError, ValueError):
        return False
    if not (k and qi):
        return False
    _db.teach_progress_set(k, qi, [qi], "", "", "", "undo")
    return True


def teach_progress_overview(_db):
    """全部班级概览：每班已讲题集合 + 最近记录时间。

    班级来源要全：班级簿（老师用过的）、**名单里的班**（还没上过也要出现，
    否则"漏了哪个班"看不出来）、进度表 / 成绩表里出现过的。
    """
    klasses = []
    seen = set()

    def _add(k):
        s = str(k or "").strip()
        if s and s not in seen:
            seen.add(s)
            klasses.append(s)

    for k in _db.klass_book() or []:
        _add(k)
    for sql in ("SELECT DISTINCT klass FROM roster",
                "SELECT DISTINCT klass FROM teach_progress",
                "SELECT DISTINCT klass FROM lesson_reports",
                "SELECT DISTINCT klass FROM reports"):
        try:
            for r in _db.q.execute(sql):
                _add(r[0])
        except Exception:
            pass

    out = []
    for k in klasses:
        taught = _db.teach_progress_taught(k)
        observed = _db.teach_progress_observed(k)
        row = _db.q.execute(
            "SELECT MAX(updated_at) FROM teach_progress WHERE klass=?",
            (k,)).fetchone()
        last_progress = int((row[0] if row else 0) or 0)
        last_observed = max(observed.values(), default=0)
        sources = {"auto": 0, "manual": 0, "observed": 0}
        for src in taught.values():
            if src in sources:
                sources[src] += 1
            else:
                sources["manual"] += 1
        out.append({"klass": k,
                    "qids": sorted(taught.keys()),
                    "lastAt": max(last_progress, last_observed),
                    "sources": sources,
                    "observed": len(observed),
                    "taught": {str(q): src for q, src in taught.items()}})
    out.sort(key=lambda x: (-x["lastAt"], x["klass"]))
    return out


def teach_progress_history(_db, klass, limit=30):
    rows = _db.q.execute(
        "SELECT klass,qid,qids,qtitle,subject,note,source,updated_at "
        "FROM teach_progress WHERE klass=? "
        "ORDER BY updated_at DESC,id DESC LIMIT ?",
        (str(klass or "").strip(), max(1, min(200, int(limit or 200))))
    ).fetchall()
    return [_db._tp_dict(r) for r in rows]

# -*- coding: utf-8 -*-
"""TeacherDB · groups 域。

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


__all__ = ("group_rank_of", "add_deduction", "deductions", "clear_deductions", "group_deduct", "group_panel")


def group_rank_of(_db, klass, student, within=None):
    """这个学生所在的小组，以及它在全部组里的名次（组间竞赛用）。

    分组结果存在 flags 的 students_layout 里（教师端分组页写的），
    这里只做**只读解析**：组内均值取"有成绩的人的平均正确率"，
    与教师端组头显示的口径完全一致（no data → None，不当作 0%）。

    返回 None 的情况：没分过组 / 这个人不在任何组里。
    """
    try:
        layout = json.loads(_db.get_flag("students_layout") or "{}")
    except Exception:
        return None
    groups = layout.get("groups") or []
    if not groups:
        return None

    rows = _db.students(within=within)
    # (班级, 姓名) → 正确率 & 是否已交卷
    rate = {(r[0], r[1]): float(r[6] or 0.0) for r in rows}
    graded = {(r[0], r[1]) for r in rows if (r[5] or 0) > 0}

    def split(k):
        k = str(k or "")
        if "\u0000" in k:
            a, b = k.split("\u0000", 1)
            return a, b
        return "", k

    stats = []
    for g in groups:
        mem = _db._real_members([str(x) for x in (g.get("members") or [])])
        vals = []
        for k in mem:
            kk, sn = split(k)
            if (kk, sn) in graded:
                vals.append(rate.get((kk, sn), 0.0))
        stats.append({"members": mem,
                      "avg": (sum(vals) / len(vals)) if vals else None})
    if not stats:
        return None

    mine = None
    want = (klass or "", student or "")
    for i, st in enumerate(stats):
        if any(split(k) == want for k in st["members"]):
            mine = i
            break
    if mine is None:
        return None

    # 名次：均值降序；没成绩的组排最后（并列按组号先后）
    order = sorted(range(len(stats)),
                   key=lambda i: (-(stats[i]["avg"] if stats[i]["avg"] is not None else -1.0), i))
    return {
        "name": "第 %d 组" % (mine + 1),
        "index": mine + 1,
        "size": len(stats[mine]["members"]),
        "rate": stats[mine]["avg"],
        "rank": order.index(mine) + 1,
        "total": len(stats),
    }


def add_deduction(_db, klass, student, seat, reason, delta, group_id=""):
    """记一条课堂扣分；返回这条记录。

    ★ 一人扣分**全组连坐**：记录里带上当时的 group_id，
      组表现分按 group_id 汇总 —— 换组/换班之后新分组不会被旧账影响。
    """
    rec = {
        "ts": int(time.time()),
        "klass": str(klass or ""),
        "student": str(student or ""),
        "seat": str(seat or ""),
        "reason": str(reason or "").strip()[:40],
        "delta": max(1, int(delta or 1)),
        "group": str(group_id or ""),
    }
    arr = _db.deductions()
    arr.append(rec)
    _db.set_flag("deductions", json.dumps(arr, ensure_ascii=False))
    return rec


def deductions(_db, klass=None, group_id=None):
    """当堂扣分记录（可按班级/组过滤）。"""
    try:
        arr = json.loads(_db.get_flag("deductions") or "[]")
    except Exception:
        return []
    if not isinstance(arr, list):
        return []
    out = []
    for r in arr:
        if not isinstance(r, dict):
            continue
        if klass and r.get("klass") != klass:
            continue
        if group_id and r.get("group") != group_id:
            continue
        out.append(r)
    return out


def clear_deductions(_db):
    _db.set_flag("deductions", "[]")


def group_deduct(_db, group_id):
    """某组当堂累计扣分（连坐：把组内每个人的扣分加起来）。"""
    return sum(int(r.get("delta") or 0)
               for r in _db.deductions(group_id=group_id))


def group_panel(_db, klass, student, limit=3):
    """学生端右栏 / 教师端组头要的全部数据。

    计分口径（4.1.8 起，按老师定的口径）：
      · 每组课堂表现 **10 分底**，一人扣分**全组连坐**（组内扣分累加）
      · 表现百分制 = max(0, 10 - 组扣分) × 10
      · 正确率百分制 = 组内已交卷学生平均正确率 × 100（无人交卷 = 空）
      · 综合分 = 正确率 × 50% + 表现 × 50%（无人交卷时综合 = 表现）
    三个名次一起算：综合、正确率、表现 —— 老师讲评时三项都能说。
    """
    try:
        layout = json.loads(_db.get_flag("students_layout") or "{}")
    except Exception:
        layout = {}
    groups = layout.get("groups") or []
    session = _db.session()
    if not groups:
        return {"on": True, "group": None, "wrongs": [], "more": 0,
                "session": session}

    rows = _db.students()
    rate = {(r[0], r[1]): float(r[6] or 0.0) for r in rows}
    graded = {(r[0], r[1]) for r in rows if (r[5] or 0) > 0}

    def split(k):
        k = str(k or "")
        if "\u0000" in k:
            a, b = k.split("\u0000", 1)
            return a, b
        return "", k

    stats = []
    for g in groups:
        mem = _db._real_members([str(x) for x in (g.get("members") or [])])
        vals = [rate.get(split(k), 0.0) for k in mem if split(k) in graded]
        rate_avg = (sum(vals) / len(vals)) if vals else None
        gid = str(g.get("id") or "")
        deduct = _db.group_deduct(gid)
        score10 = max(0, 10 - deduct)
        perf = score10 * 10
        r100 = (rate_avg * 100) if rate_avg is not None else None
        comp = (r100 * 0.5 + perf * 0.5) if r100 is not None else float(perf)
        stats.append({"id": gid, "members": mem, "rate": rate_avg,
                      "deduct": deduct, "score10": score10, "perf": perf,
                      "r100": r100, "comp": comp})

    def ranks(key):
        """竞赛式并列名次：同分同名次，下一名按位次跳（1,1,3）。

        要点：表现分都是 10 分的组必须都显示"第 1"，
        而不是被依次标成 1~10 —— 后者会被老师读成"这组被扣了很多"。
        """
        def val(i):
            v = stats[i][key]
            return -1.0 if v is None else float(v)

        order = sorted(range(len(stats)), key=lambda i: (-val(i), i))
        out = [0] * len(stats)
        prev_v = None
        prev_rank = 0
        for pos, i in enumerate(order):
            v = val(i)
            if prev_v is not None and abs(v - prev_v) < 1e-9:
                out[i] = prev_rank
            else:
                out[i] = pos + 1
                prev_rank = pos + 1
                prev_v = v
        return out

    rk_all, rk_rate, rk_perf = ranks("comp"), ranks("r100"), ranks("perf")

    want = (klass or "", student or "")
    mine = None
    for i, st in enumerate(stats):
        if any(split(k) == want for k in st["members"]):
            mine = i
            break
    if mine is None:
        return {"on": True, "group": None, "wrongs": [], "more": 0,
                "session": session}

    st = stats[mine]
    base = {
        "name": "第 %d 组" % (mine + 1),
        "index": mine + 1,
        "size": len(st["members"]),
        "rate": st["rate"],
        "rank": rk_all[mine],
        "rankRate": rk_rate[mine],
        "rankPerf": rk_perf[mine],
        "total": len(stats),
        "deduct": st["deduct"],
        "score10": st["score10"],
        "perf": st["perf"],
        "composite": st["comp"],
    }

    # 本组扣分明细（学生端要看"扣了谁、为什么"）
    base["deductions"] = [
        {"seat": r.get("seat") or "", "student": r.get("student") or "",
         "reason": r.get("reason") or "", "delta": int(r.get("delta") or 0),
         "ts": int(r.get("ts") or 0)}
        for r in _db.deductions(group_id=st["id"])
    ][-6:]

    # 本组错题（互助卡）
    try:
        wrows = _db.wrong_items(False, klass or None, None)
    except Exception:
        wrows = []
    try:
        last = _db.last_attempt(False, klass or None, None)
    except Exception:
        last = {}
    want_set = {split(k) for k in st["members"]}
    wrongs = []
    seen = set()
    for (ts, k, stu, qid, subj, title, sub, sub_text, label,
         sc, tt, sec, *_rest) in wrows:
        if (k, stu) not in want_set:
            continue
        la = last.get((k, stu, qid))
        if la and la[1] and la[0] >= la[1] - 1e-6:
            continue
        key = (qid, k, stu)
        if key in seen:
            continue
        seen.add(key)
        wrongs.append({"qid": qid, "student": stu,
                       "lost": max(0, int(round(float(tt or 0) - float(sc or 0)))),
                       "text": (sub_text or label or title or "").strip()})
    wrongs.sort(key=lambda r: (-int(r.get("lost") or 0), str(r.get("qid"))))
    base["wrongs"] = wrongs[:limit]
    base["more"] = max(0, len(wrongs) - limit)
    return {"on": True, "group": base, "wrongs": base["wrongs"],
            "more": base["more"], "session": session}

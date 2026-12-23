# -*- coding: utf-8 -*-
"""TeacherDB · stats 域。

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


__all__ = ("count", "count_demo", "overview", "overview_bundle", "session_view", "lesson_last", "score_dist", "subject_rates", "hard_questions", "question_list", "ranking", "weak_tree")


def overview(_db, include_demo=False, klass=None, day=None):
    """概览卡片用的几个总数。"""
    # ★ 7.2.1：未归档 reports ∪ 已归档 lesson_reports。
    #   只查 reports 时，一旦下课归档（archive_all 会清空 reports）首屏就全 0，
    #   老师看到的现象是"学情整个空了"——7.2.0 真机课堂就栽在这条上。
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    pw = (" WHERE " + " AND ".join(parts)) if parts else ""
    lw = (" WHERE " + " AND ".join(lparts)) if lparts else ""
    src = (
        "(SELECT COALESCE(klass,'') AS klass, student, score, total,"
        " COALESCE(seconds,0) AS seconds, qid FROM reports" + pw
        + " UNION ALL SELECT COALESCE(klass,'') AS klass, student, score, total,"
        " COALESCE(seconds,0) AS seconds, qid FROM lesson_reports" + lw + ")"
    )
    row = _db.q.execute(
        # ★ 认人不认机：按 (班级, 姓名) 去重，与学生页口径一致
        "SELECT COUNT(*), COUNT(DISTINCT COALESCE(klass,'')||'@'||student),"
        " COALESCE(SUM(score),0), COALESCE(SUM(total),0),"
        " SUM(CASE WHEN total>0 AND score>=total-0.0001 THEN 1 ELSE 0 END),"
        " COUNT(DISTINCT qid), COALESCE(SUM(COALESCE(seconds,0)),0)"
        " FROM " + src, list(args) + list(largs)).fetchone()
    n, stu, s, t, full, nq, sec = row or (0, 0, 0, 0, 0, 0, 0)
    return {
        "reports": n or 0,
        "students": stu or 0,
        "rate": (s / t) if t else 0.0,
        "full": full or 0,
        "full_rate": (full / n) if n else 0.0,
        "questions": nq or 0,
        "seconds": int(sec or 0),
        "avg_seconds": int(sec / n) if n else 0,
    }


def overview_bundle(_db, include_demo=False, klass=None, day=None,
                    bins=10, hard_limit=8):
    """概览页四块内容**一次扫描**全算出来。

    返回 ``{"ov": overview(), "dist": score_dist(), "subjects":
    subject_rates(), "hard": hard_questions()}`` —— 与那四个方法逐字段等价。

    ★ 为什么合并：这四项的过滤条件完全相同，分开查就是**把同一张表扫四遍**。
      实测 6.5 万条时四趟 210ms，合并成一趟扫描 + 一遍 Python 汇总约 70ms。
      概览是首屏、且每 5 秒被动刷新一次，这 140ms 直接决定"跟不跟手"。
    """
    # ★ 7.2.1：与 overview() 同源——未归档 reports ∪ 已归档 lesson_reports。
    #   lesson_reports 没有 qtitle 列，题面留空（前端按 qid 兜底显示题号）。
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    pw = (" WHERE " + " AND ".join(parts)) if parts else ""
    lw = (" WHERE " + " AND ".join(lparts)) if lparts else ""
    src = (
        "(SELECT score, total, COALESCE(seconds,0) AS seconds,"
        " COALESCE(klass,'') AS klass, student, COALESCE(subject,'') AS subject,"
        " qid, COALESCE(qtitle,'') AS qtitle FROM reports" + pw
        + " UNION ALL SELECT score, total, COALESCE(seconds,0) AS seconds,"
        " COALESCE(klass,'') AS klass, student, COALESCE(subject,'') AS subject,"
        " qid, '' AS qtitle FROM lesson_reports" + lw + ")"
    )
    cur = _db.q.execute(
        "SELECT score, total, seconds, klass, student, subject, qid, qtitle"
        " FROM " + src, list(args) + list(largs))
    n = 0
    s = t = sec = 0.0
    full = 0
    people, qids = set(), set()
    step = 100.0 / bins
    cnt = [0] * bins
    subs, qs = {}, {}
    for sc, tt, se, kl, stu, subj, qid, title in cur:
        sc = sc or 0.0
        tt = tt or 0.0
        n += 1
        s += sc
        t += tt
        sec += se or 0
        if tt > 0 and sc >= tt - 0.0001:
            full += 1
        if stu:                     # 与 SQL 的 ||student 语义对齐：NULL 不计
            people.add(kl + "@" + stu)
        if qid is not None:
            qids.add(qid)
        if tt > 0:
            i = int((sc / tt * 100.0) // step)
            cnt[min(bins - 1, max(0, i))] += 1
        a = subs.get(subj)
        if a is None:
            a = subs[subj] = [0, 0.0, 0.0]
        a[0] += 1
        a[1] += sc
        a[2] += tt
        q = qs.get(qid)
        if q is None:
            # [人次, 分数和, 满分和, 题面, 科目]；科目取首次出现的那一行，
            # 与 hard_questions 的 "GROUP BY qid 里取任意一行" 口径一致
            q = qs[qid] = [0, 0.0, 0.0, "", subj]
        q[0] += 1
        q[1] += sc
        q[2] += tt
        if title and not q[3]:
            q[3] = title
    # 人次太少的不算"难"（可能只是个别人做错），至少 2 人次才进榜
    hard = [(k, v[4], v[3], v[0], (v[1] / v[2]) if v[2] else 0.0)
            for k, v in qs.items() if v[0] >= 2]
    hard.sort(key=lambda r: (r[4], str(r[0])))
    return {
        "ov": {"reports": n, "students": len(people),
               "rate": (s / t) if t else 0.0, "full": full,
               "full_rate": (full / n) if n else 0.0,
               "questions": len(qids), "seconds": int(sec),
               "avg_seconds": int(sec / n) if n else 0},
        "dist": [(str(int(i * step)), cnt[i]) for i in range(bins)],
        "subjects": sorted(
            [(k, v[0], (v[1] / v[2]) if v[2] else 0.0)
             for k, v in subs.items()], key=lambda r: -r[1]),
        "hard": hard[:hard_limit],
    }


def session_view(_db, klass=None, goal=0, bins=10):
    """本堂（本轮下发之后）的逐题进度 + 计数 —— 概览页「堂课驾驶舱」数据源。

    ★ 为什么单独一个方法：``overview_bundle`` 是"按班级/日期"的口径，一堂课
      里老师可能上午下午各一班，按天算会把两堂课混在一起；而本堂的权威切分
      是 ``assign.base_id``（下发那一刻的报告 id 水位线，见 4.3.1）。
      这里只扫 ``id > base_id``，课中/课后（下课前的这一瞬间）都准确。

    返回 ``{"questions": [...], "submitted", "rate", "full", "dist",
    "subjects", "reports", "base_id"}``；逐题含 ``n / rate / full``。
    """
    a = _db.assign_get() or {}
    base = int(a.get("base_id") or 0)
    ids = [int(x) for x in (a.get("ids") or [])]
    kk = a.get("klass") or klass or ""
    since = int((_db.session() or {}).get("started_at") or 0)
    if not a and not since:
        return {"assign": None, "klass": kk, "base_id": 0,
                "goal": int(goal or 0), "questions": [], "reports": 0,
                "submitted": 0, "full": 0, "rate": 0.0,
                "dist": [(str(int(i * 100.0 / bins)), 0)
                         for i in range(bins)],
                "subjects": [], "on": False}
    # 「本堂」= 上课之后 **且** 本轮下发之后。两个条件都要：
    #   · 只有 base_id 时，上一堂遗留的、上课前就存在的行会被算进来；
    #   · 只有 started_at 时，同一堂课连发两轮会串（见 4.3.1 的水位线）。
    parts = []
    args = []
    if a:
        parts.append("id>?")
        args.append(base)
    if since:
        parts.append("ts>=?")
        args.append(since)
    parts.append("COALESCE(demo,0)=0")
    if kk:
        parts.append("klass=?")
        args.append(kk)
    try:
        cur = _db.q.execute(
            "SELECT qid, COALESCE(qtitle,''), COALESCE(subject,''),"
            " COALESCE(score,0), COALESCE(total,0), COALESCE(student,'')"
            " FROM reports WHERE " + " AND ".join(parts) + " ORDER BY id",
            args)
        rows = cur.fetchall()
    except Exception:
        rows = []
    step = 100.0 / bins
    # ★ 同一学生对同一题可能反复提交（重做 / 补发），逐题统计要**按人取最后一次**，
    #   否则 n 会随着重做次数虚涨、满分人数也会重复计。
    last1 = {}
    for qid, title, subj, sc, tt, stu in rows:
        last1[(stu, qid)] = (qid, title or "", subj or "",
                             sc or 0.0, tt or 0.0)
    per = {}          # qid -> [人次, 分和, 满分和, 满分人次, 题面, 科目]
    subs = {}
    people = set()
    cnt = [0] * bins
    s = t = 0.0
    full = 0
    for (stu, qid), (qid2, title, subj, sc, tt) in last1.items():
        ok = tt > 0 and sc >= tt - 0.0001
        if stu:
            people.add(stu)
        s += sc
        t += tt
        if ok:
            full += 1
        if tt > 0:
            cnt[min(bins - 1, max(0, int((sc / tt * 100.0) // step)))] += 1
        v = per.get(qid)
        if v is None:
            v = per[qid] = [0, 0.0, 0.0, 0, title, subj]
        v[0] += 1
        v[1] += sc
        v[2] += tt
        if ok:
            v[3] += 1
        a2 = subs.get(subj)
        if a2 is None:
            a2 = subs[subj] = [0, 0.0, 0.0]
        a2[0] += 1
        a2[1] += sc
        a2[2] += tt
    questions = []

    def _one(qid, v):
        return {"qid": qid, "title": v[4], "subject": v[5], "n": v[0],
                "rate": round(v[1] / v[2], 3) if v[2] else 0.0,
                "full": v[3]}

    for qid in ids:
        v = per.get(qid)
        questions.append(_one(qid, v) if v else
                         {"qid": qid, "title": "", "subject": "", "n": 0,
                          "rate": 0.0, "full": 0})
    # 下发列表里没有、但本轮真交上来的题也带上（老师可能口头让学生做了别的题）
    for qid, v in per.items():
        if qid not in ids:
            questions.append(_one(qid, v))
    return {
        "assign": a or None,
        "klass": kk,
        "base_id": base,
        "on": True,
        "goal": int(goal or 0),
        "questions": questions,
        "reports": len(rows),
        "submitted": len(people),
        "full": full,
        "rate": round(s / t, 3) if t else 0.0,
        "dist": [(str(int(i * step)), cnt[i]) for i in range(bins)],
        # ★ 展开成字典：前端按 s.subject / s.rate 读，裸数组会渲染成 NaN%
        #   （/overview 也是这么展开的，两处保持一致）
        "subjects": sorted(
            [{"subject": k, "n": v[0],
              "rate": round(v[1] / v[2], 3) if v[2] else 0.0}
             for k, v in subs.items()], key=lambda r: -r["n"]),
    }


def lesson_last(_db, klass=None):
    """最近一堂**已归档**课的成绩摘要 —— 概览页「与上一堂比」用。"""
    sql = ("SELECT id, COALESCE(klass,''), COALESCE(label,''),"
           " COALESCE(started_at,0), COALESCE(ended_at,0) FROM lessons")
    args = []
    if klass:
        sql += " WHERE klass=?"
        args.append(klass)
    sql += " ORDER BY id DESC LIMIT 1"
    try:
        r = _db.q.execute(sql, args).fetchone()
    except Exception:
        return None
    if not r:
        return None
    lid, k, label, st, en = r
    try:
        rows = _db.q.execute(
            "SELECT COALESCE(score,0), COALESCE(total,0), COALESCE(student,'')"
            " FROM lesson_reports WHERE lesson_id=?", (lid,)).fetchall()
    except Exception:
        rows = []
    n = len(rows)
    s = sum(x[0] for x in rows)
    t = sum(x[1] for x in rows)
    full = sum(1 for sc, tt, _ in rows if tt > 0 and sc >= tt - 0.0001)
    return {"lesson_id": lid, "klass": k, "label": label,
            "started_at": st, "ended_at": en, "reports": n,
            "people": len({x[2] for x in rows if x[2]}),
            "rate": round(s / t, 3) if t else 0.0, "full": full}


def score_dist(_db, include_demo=False, bins=10, klass=None, day=None):
    """得分率分布：[(档位标签, 人次)]，用于直方图。
    按**每条记录**的得分率分档（不是按人），这样能看出"多数提交落在哪档"。
    """
    # ★ 7.2.1：未归档 reports ∪ 已归档 lesson_reports（同 overview 口径）
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    parts = parts + ["total>0"]
    lparts = lparts + ["total>0"]
    src = ("(SELECT score, total FROM reports WHERE " + " AND ".join(parts)
           + " UNION ALL SELECT score, total FROM lesson_reports WHERE "
           + " AND ".join(lparts) + ")")
    rows = _db.q.execute("SELECT score, total FROM " + src,
                         list(args) + list(largs)).fetchall()
    step = 100.0 / bins
    cnt = [0] * bins
    for sc, tt in rows:
        try:
            r = float(sc) / float(tt) * 100.0
        except Exception:
            continue
        i = int(r // step)
        cnt[min(bins - 1, max(0, i))] += 1
    # 标签只写下界数字：写成 "0-10%" 在窄窗口下 10 个标签会挤成一团
    return [(str(int(i * step)), cnt[i]) for i in range(bins)]


def subject_rates(_db, include_demo=False, klass=None, day=None):
    """各科目得分率：[(科目, 作答人次, 平均得分率)]"""
    # ★ 7.2.1：并源（lesson_reports 的 subject 列与 reports 同义）
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    pw = (" WHERE " + " AND ".join(parts)) if parts else ""
    lw = (" WHERE " + " AND ".join(lparts)) if lparts else ""
    src = ("(SELECT COALESCE(subject,'') AS subject, score, total FROM reports" + pw
           + " UNION ALL SELECT COALESCE(subject,'') AS subject, score, total"
           " FROM lesson_reports" + lw + ")")
    rows = _db.q.execute(
        "SELECT subject, COUNT(*), COALESCE(SUM(score),0),"
        " COALESCE(SUM(total),0) FROM " + src + " GROUP BY subject",
        list(args) + list(largs)).fetchall()
    out = [(s or "", n, (sc / tt) if tt else 0.0) for s, n, sc, tt in rows]
    out.sort(key=lambda r: -r[1])
    return out


def hard_questions(_db, limit=10, include_demo=False, klass=None,
                 day=None):
    """得分率最低的题（最该讲的题）：[(题号, 科目, 标题, 人次, 得分率)]"""
    # ★ 7.2.1：并源。lesson_reports 没有 qtitle，题面留空（前端按 qid 兜底）
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    pw = (" WHERE " + " AND ".join(parts)) if parts else ""
    lw = (" WHERE " + " AND ".join(lparts)) if lparts else ""
    src = ("(SELECT qid, COALESCE(subject,'') AS subject,"
           " COALESCE(qtitle,'') AS qtitle, score, total FROM reports" + pw
           + " UNION ALL SELECT qid, COALESCE(subject,'') AS subject,"
           " '' AS qtitle, score, total FROM lesson_reports" + lw + ")")
    rows = _db.q.execute(
        "SELECT qid, subject, MAX(qtitle), COUNT(*),"
        " COALESCE(SUM(score),0), COALESCE(SUM(total),0) FROM " + src
        + " GROUP BY qid", list(args) + list(largs)).fetchall()
    out = []
    for qid, subj, title, n, sc, tt in rows:
        out.append((qid, subj or "", title or "", n, (sc / tt) if tt else 0.0))
    # 人次太少的不算"难"（可能只是个别人做错），至少 2 人次才进榜
    out = [r for r in out if r[3] >= 2]
    out.sort(key=lambda r: r[4])
    return out[:limit]


def question_list(_db, include_demo=False, klass=None, day=None):
    """本作用域内有上报的题号清单，供「按题排名」下拉：``[(qid, 标题)]``，按 qid 升序。

    只列学生真正交过的题，老师选起来不会落到空题上。

    ★ 缓存：``GROUP BY qid`` 要扫一遍全表（6.5 万行 79ms），而题号清单
      就是题库里那几十道题，一学期都不会变。只有新题号第一次出现才作废。
    """
    key = ("qlist", bool(include_demo), klass or "", day or "")
    hit = _db._cache_get(key)
    if hit is not None:
        return list(hit)
    # ★ 7.2.1：并源，否则下课归档后「按题排名」下拉是空的
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    pw = (" WHERE " + " AND ".join(parts)) if parts else ""
    lw = (" WHERE " + " AND ".join(lparts)) if lparts else ""
    src = ("(SELECT qid, COALESCE(qtitle,'') AS qtitle FROM reports" + pw
           + " UNION ALL SELECT qid, '' AS qtitle FROM lesson_reports" + lw + ")")
    rows = _db.q.execute(
        "SELECT qid, MAX(qtitle) FROM " + src +
        " GROUP BY qid ORDER BY qid", list(args) + list(largs)).fetchall()
    out = [(r[0], r[1] or "") for r in rows]
    # 与 days() 同理：窄范围查到的是子集，登记偏少只会多算一次，不会算错
    with _db._cache_lock:
        _db._known["qlist"] = set(q for q, _t in out)
    _db._cache_set(key, out, 900.0)
    return list(out)


def ranking(_db, qid, include_demo=False, klass=None, day=None):
    """某题的得分 / 用时排名。

    每人取该题**最新一次**提交（按 ``ts`` 最大），再按：

    - 得分降序（得分高者在前）；
    - 同分则用时升序（用时短者靠前）。

    返回列表（已排序）每项::

        {"klass", "student", "host", "score", "total", "seconds", "ts"}

    ★ 口径与全班其它页一致：默认排除演示（``include_demo=False``）、
    可叠加班级 / 日期筛选。
    """
    # ★ 每人取最新一次交给 SQL 的 ROW_NUMBER，不再把整题的所有提交拉回来
    #   在 Python 里比 ts（一道题做 5 遍 × 60 人就是 300 行白读）。
    # ★ 6.2.2：未归档 reports ∪ 已归档 lesson_reports（后者没有 host/ip，用 '' 顶位），
    #   排行榜页点「按题排名」在下课后 / 切到别班时也看得到历史。
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    parts.append("qid=?")
    args.append(qid)
    lparts.append("qid=?")
    largs.append(qid)
    src = (
        "(SELECT id, klass, student, COALESCE(host,'') AS host, score, total,"
        " COALESCE(seconds,0) AS seconds, COALESCE(ip,'') AS ip, ts"
        " FROM reports WHERE " + " AND ".join(parts)
        + " UNION ALL SELECT id, klass, student, '' AS host, score, total,"
        " COALESCE(seconds,0) AS seconds, '' AS ip, ts FROM lesson_reports"
        " WHERE " + " AND ".join(lparts) + ")"
    )
    rows = _db.q.execute(
        "SELECT COALESCE(klass,''), COALESCE(student,''),"
        " COALESCE(host,''), score, total, COALESCE(seconds,0),"
        " COALESCE(ip,''), COALESCE(ts,0) FROM ("
        " SELECT *, ROW_NUMBER() OVER (PARTITION BY COALESCE(klass,''),"
        "   COALESCE(student,'') ORDER BY ts DESC, id DESC) AS rn"
        " FROM " + src + ") WHERE rn=1", list(args) + list(largs)).fetchall()
    out = []
    for kl, stu, host, sc, tt, sec, ip, ts in rows:
        out.append({"klass": kl, "student": stu or "", "host": host,
                    "ip": ip, "score": sc or 0.0, "total": tt or 0.0,
                    "seconds": int(sec or 0), "ts": ts})
    # 得分降序；同分用时升序
    out.sort(key=lambda r: (-(r["score"] or 0), r["seconds"] or 0))
    return out


def weak_tree(_db, include_demo=False, klass=None, day=None):
    """薄弱考点三级树：**题目 → 小题 → 考点**。

    返回列表（按该题错误总数降序），每项::

        {"qid", "subject", "title", "attempts", "errors",
         "subs": [{"sub", "text", "errors",
                   "ops": [{"op", "label", "cnt", "students"}]}]}

    ``failed_items`` 是新版学生端上报的结构化错误（带小题号与考点中文名）。
    **旧版本只有 failed_ops**（一串算子名，没有题号也没有小题）——
    这些记录归到 ``sub=None`` 的「未分小题」组，保证老数据不丢、界面不空。
    """
    w, args = _db._cond(include_demo, klass, day)
    # ★ 7.2.1 并源：薄弱点树要跨课看，只查活动表的话下课一归档就整棵树空了。
    rows = _db.q.execute(
        "SELECT qid, subject, COALESCE(qtitle,''), COALESCE(failed_ops,''),"
        " COALESCE(failed_items,''), student, COALESCE(host,'') FROM v_reports"
        + w, args).fetchall()
    qs = {}
    for qid, subj, title, fops, fitems, stu, host in rows:
        q = qs.get(qid)
        if q is None:
            q = qs[qid] = {"qid": qid, "subject": subj or "", "title": "",
                           "attempts": 0, "errors": 0, "subs": {}}
        q["attempts"] += 1
        if title and not q["title"]:
            q["title"] = title
        for it in _db._items_of(fops, fitems):
            skey = (it["sub"] if it["sub"] is not None else -1,
                    it["sub_text"] or "")
            sub = q["subs"].get(skey)
            if sub is None:
                sub = q["subs"][skey] = {"sub": it["sub"], "text": it["sub_text"],
                                         "errors": 0, "ops": {}}
            sub["errors"] += 1
            q["errors"] += 1
            okey = (it["op"], it["label"])
            op = sub["ops"].get(okey)
            if op is None:
                op = sub["ops"][okey] = {"op": it["op"], "label": it["label"],
                                         "cnt": 0, "students": set()}
            op["cnt"] += 1
            op["students"].add((stu or "", host))
    out = []
    for q in qs.values():
        subs = []
        for sub in q["subs"].values():
            ops = sorted(sub["ops"].values(), key=lambda o: -o["cnt"])
            for o in ops:
                o["students"] = len(o["students"])
            sub["ops"] = ops
            subs.append(sub)
        subs.sort(key=lambda s: ((s["sub"] if s["sub"] is not None else 999),))
        q["subs"] = subs
        out.append(q)
    # 并列时按题号兜底排序：否则每次刷新的行序可能不同，界面会"跳"
    out.sort(key=lambda q: (-q["errors"], str(q["qid"])))
    return out


def count(_db):
        # ★ 7.2.1 并源：界面上这个数字是"库里一共有多少条成绩"。
        #   只查报告表的话，归档后显示 0，老师会以为数据被清了。
        return _db.q.execute("SELECT COUNT(*) FROM v_reports").fetchone()[0]


def count_demo(_db):
        """来自教师机自己那台学生端的条数（默认不计入统计的那部分）。

        为什么单列：教师在本机讲题时上报的记录会被标 demo 并**默认排除**，
        界面三张表因此可能是空的——教师会以为"学生端没上报"。
        这里给出一个持久化的数字（重启教师端也还在），界面据此显眼提示。
        """
        try:
            return _db.q.execute(
                "SELECT COUNT(*) FROM v_reports WHERE COALESCE(demo,0)=1").fetchone()[0]
        except Exception:
            return 0

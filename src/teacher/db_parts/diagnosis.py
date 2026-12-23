# -*- coding: utf-8 -*-
"""TeacherDB · diagnosis 域。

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


__all__ = ("wrong_items", "last_attempt", "wrong_students", "student_weak", "questions",
           "weak_ops", "student_detail", "board")


def wrong_items(_db, include_demo=False, klass=None, day=None,
                limit=3000, labels=None, include_archive=False):
    """**错题明细**：一条提交里的每个错误点展开成一行。

    返回 ``[(ts, 班级, 姓名, 题号, 科目, 题面, 小题, 小题题面,
             考点, 得分, 满分, 用时, 规则主键, 算子号)]``，按时间倒序。

    ★ 7.1.0：末两位是 ``rid``（评分规则主键）与 ``prop``（算子号）。错题行靠
      rid 才能精确对到"这一条要求"的操作提示 —— 光有考点名，0502004 三个
      「单元格填充色」谁也说不清是哪一列。调用方请用 ``*_rest`` 解包，
      12 元/14 元都能吃（旧归档数据没有这两列）。

    ``labels``：只保留这些考点标签（能力热点过滤用）。None = 不过滤。
    ``include_archive``：按热点从学情页跳错题时也要能看到已归档课堂；只对
    指定班级生效，避免跨班串数据。

    ★ 满分提交没有 ``failed_items``，自然不产生行 —— 这是**纯错题口径**，
    不需要额外"只要错题"的开关。
    """
    w, args = _db._cond(include_demo, klass, day)
    lw, largs = _db._lr_parts(klass, day)
    # ★ 只取"有错点"的提交（SQL 侧过滤）：满分提交不产生错题行，
    #   以前是把整表拉回 Python 再逐条跳过，等于白搬几百兆 JSON。
    # ★ 6.2.2：近端（reports，未归档）与已归档长期明细（lesson_reports）合并取，
    #   这样下课之后、上课中切到别的班 / 选「全部」「某天」都能看到历史错题；
    #   「本堂」= day="session" 时两边都只取上课以来的记录。
    flt = "(COALESCE(failed_items,'')<>'' OR COALESCE(failed_ops,'')<>'')"
    wr = w[7:] if w.startswith(" WHERE ") else ""     # _cond 给的是一整段 " WHERE ..."
    base = (
        "SELECT ts, klass, student, qid, subject, COALESCE(qtitle,''),"
        " COALESCE(failed_ops,''), COALESCE(failed_items,''),"
        " score, total, COALESCE(seconds,0) FROM reports"
        + " WHERE " + " AND ".join([x for x in (wr, flt) if x])
        + " UNION ALL SELECT ts, klass, student, qid, subject,"
        " COALESCE(qtitle,''),"
        " COALESCE(failed_ops,''), COALESCE(failed_items,''),"
        " score, total, COALESCE(seconds,0) FROM lesson_reports"
        + " WHERE " + " AND ".join(list(lw) + [flt])
    )
    args = list(args) + list(largs)
    # 已归档行可能仍没有 qtitle（7.2.1 之前归档的）：借活动表 / 授课进度 /
    # 新归档明细里的题面补一下，补不到就空着
    try:
        titles = {int(q): (t or "") for q, t in _db.q.execute(
            "SELECT qid, MAX(qtitle) FROM ("
            " SELECT qid, qtitle FROM reports WHERE COALESCE(qtitle,'')<>''"
            " UNION ALL SELECT qid, qtitle FROM lesson_reports"
            " WHERE COALESCE(qtitle,'')<>''"
            " UNION ALL SELECT qid, qtitle FROM teach_progress"
            " WHERE COALESCE(qtitle,'')<>'') GROUP BY qid").fetchall()}
    except Exception:      # noqa: BLE001
        titles = {}
    rows = _db.q.execute("SELECT * FROM (" + base + ") ORDER BY ts DESC", args)
    out = []
    # 用游标迭代而不是 fetchall：够 limit 行就停，后面的行连读都不读
    for (ts, k, stu, qid, subj, title, fops, fitems, sc, tt, sec) in rows:
        if not title:
            title = titles.get(qid, "")
        for it in _db._items_of(fops, fitems):
            if labels is not None and it["label"] not in labels:
                continue
            out.append((ts or 0, k or "", stu or "", qid, subj or "",
                        title or "", it["sub"], it["sub_text"],
                        it["label"], sc or 0, tt or 0, sec or 0,
                        it.get("rid") or 0, it.get("prop") or ""))
            if len(out) >= limit:
                return out
    return out


def last_attempt(_db, include_demo=False, klass=None, day=None,
                 include_archive=False):
    """每个学生每道题的**最后一次**提交：``{(班级,姓名,题号): (score,total,ts,seconds)}``。

    错题本上"还不会"和"已经改对了"必须分开看 —— 否则老师会把早就改对的人
    再讲一遍。这个表就是给错题行补"后来改对没有"的判据。
    """
    w, args = _db._cond(include_demo, klass, day)
    lw, largs = _db._lr_parts(klass, day)
    inner = (
        "SELECT klass, student, qid, score, total, ts,"
        " COALESCE(seconds,0) AS seconds, id FROM reports" + w
    )
    args = list(args)
    # ★ 6.2.2：和 wrong_items 同一口径 —— 已归档课堂也一起算，
    #   「还没改对 / 已改对」才不会被下课归档一刀切清空。
    inner += (
        " UNION ALL SELECT klass, student, qid, score, total, ts,"
        " COALESCE(seconds,0) AS seconds, id FROM lesson_reports"
        + (" WHERE " + " AND ".join(lw) if lw else "")
    )
    args += list(largs)
    # ★ 每人每题的"最后一次"交给 SQL 的 ROW_NUMBER：原来拉全表再按 ts 覆盖，
    #   10 万行时要搬 10 万个元组（实测 138ms）；现在只回 1000 多行。
    rows = _db.q.execute(
        "SELECT COALESCE(klass,''), COALESCE(student,''), qid, score,"
        " total, COALESCE(ts,0), seconds FROM ("
        " SELECT klass, student, qid, score, total, ts, seconds,"
        # ★ klass 必须进 PARTITION：不同班有同名学生会串（原实现 key 是
        #   (班,人,题) 三元组，这里不能退化成 (人,题)）。
        " ROW_NUMBER() OVER (PARTITION BY klass, student, qid"
        "   ORDER BY ts DESC, id DESC) AS rn"
        " FROM (" + inner + ")) WHERE rn=1", args).fetchall()
    out = {}
    for k, stu, qid, sc, tt, ts, sec in rows:
        out[(k or "", stu or "", qid)] = (sc or 0, tt or 0, ts or 0,
                                          sec or 0)
    return out


def wrong_students(_db, include_demo=False, klass=None, day=None,
                   qid=None, sub=None, op=None, label=None):
    """错在某个点上的**学生名单**（讲评点名用）。

    ``qid`` 必填（树上点到的总是某道题）。``sub`` / ``op`` / ``label`` 可选：
    * ``sub`` 传 ``None`` = 不按小题过滤（点的是题目行）
    * ``sub`` 传 ``UNSORTED_SUB`` = 只要"未分小题"那组（旧版上报）

    返回 ``[{"klass","student","host","cnt","score","total","seconds","last"}]``，
    按错误次数降序；``score/total`` 是该生在这道题上的**累计**得分（看得出
    是整题不会还是只错了一点）。
    """
    parts, args = _db._parts(include_demo, klass, day)
    if qid is not None:
        parts.append("qid=?")
        args.append(qid)
    w = (" WHERE " + " AND ".join(parts) if parts else "")
    rows = _db.q.execute(
        "SELECT klass, student, COALESCE(host,''), score, total,"
        " COALESCE(seconds,0), COALESCE(failed_ops,''),"
        " COALESCE(failed_items,''), ts FROM reports" + w, args).fetchall()
    want_sub = None if sub == UNSORTED_SUB else sub
    agg = {}
    for k, stu, host, sc, tt, sec, fops, fitems, ts in rows:
        key = (k or "", stu or "")
        a = agg.get(key)
        if a is None:
            a = agg[key] = {"klass": k or "", "student": stu or "",
                            "host": host, "cnt": 0, "score": 0.0,
                            "total": 0.0, "seconds": 0, "last": 0}
        a["score"] += sc or 0
        a["total"] += tt or 0
        a["seconds"] += sec or 0
        a["last"] = max(a["last"], ts or 0)
        a["host"] = host or a["host"]
        # ★ 过滤条件一个都不给时也要累加（点的是题目行 = 这道题上所有的错）
        for it in _db._items_of(fops, fitems):
            if sub is not None and it["sub"] != want_sub:
                continue
            if op and it["op"] != op:
                continue
            if label and it["label"] != label:
                continue
            a["cnt"] += 1
    out = [a for a in agg.values() if a["cnt"] > 0]
    out.sort(key=lambda a: (-a["cnt"], a["klass"], a["student"]))
    return out


def student_weak(_db, name, host="", klass=None, include_demo=False,
                 day=None):
    """单个学生的薄弱考点（明细窗里"他到底错在哪"）。

    ★ 认人不认机：只按 (班级,) 姓名匹配，``host`` 仅作兜底
    （老数据可能没记班级）。换过机位也不会丢掉他的记录。
    """
    sql = ("SELECT qid, COALESCE(failed_ops,''), COALESCE(failed_items,'')"
           " FROM reports WHERE student=?")
    args = [name]
    if klass:
        sql += " AND klass=?"
        args.append(klass)
    elif host:
        sql += " AND COALESCE(host,'')=?"
        args.append(host or "")
    if not include_demo:
        sql += " AND COALESCE(demo,0)=0"
    if day:
        sql += " AND " + _DAY + "=?"
        args.append(day)
    # ★ 7.2.0：并上已归档明细。下课归档只清 reports，不碰 lesson_reports；
    #   原来这里只查 reports → 归档后学生的"薄弱考点"永远空（7.1.0 课堂现象）。
    #   归档表没有 host/demo 列，所以只按班级与日期筛。
    lsql = ("SELECT qid, COALESCE(failed_ops,''), COALESCE(failed_items,'')"
            " FROM lesson_reports WHERE student=?")
    largs = [name]
    if klass:
        lsql += " AND klass=?"
        largs.append(klass)
    if day:
        lsql += " AND " + _DAY + "=?"
        largs.append(day)
    rows = _db.q.execute(sql + " UNION ALL " + lsql, args + largs).fetchall()
    agg = {}
    for qid, fops, fitems in rows:
        for it in _db._items_of(fops, fitems):
            # ★ 7.1.0：聚合到评分点（rid）而不是考点名。同名考点在同一题里
            #   可能有好几个点（0502004 三个「单元格填充色」），按名字合并会
            #   把三列混成一条，学生看不出"到底哪一列没做对"。
            k = (qid, it["sub"], it["label"], it.get("rid") or 0)
            a = agg.get(k)
            if a is None:
                a = agg[k] = {"qid": qid, "sub": it["sub"], "op": it["op"],
                              "label": it["label"], "cnt": 0,
                              "rid": it.get("rid") or 0,
                              "prop": it.get("prop") or ""}
            a["cnt"] += 1
    out = sorted(agg.values(), key=lambda a: -a["cnt"])
    return out


def _src_all(_db, include_demo=False, klass=None, day=None, extra=None):
    """★ 6.2.2 统一成绩源：未归档的 reports ∪ 已归档的 lesson_reports。

    排行榜 / 题目清单 / 错题都走这一份：下课归档清空 reports 之后页面不会变空，
    上课中切到别的班 / 选「全部」「某天」「本堂」看到的都是同一套口径。
    返回 (子查询 SQL, 参数)；已归档表没有 demo / qtitle 列，用 '' 顶位。
    """
    parts, args = _db._parts(include_demo, klass, day)
    lparts, largs = _db._lr_parts(klass, day)
    if extra:
        parts.append(extra)
        lparts.append(extra)
    sql = (
        "(SELECT id, klass, student, qid, subject, score, total,"
        " COALESCE(seconds,0) AS seconds, ts, COALESCE(qtitle,'') AS qtitle"
        " FROM reports WHERE " + " AND ".join(parts)
        + " UNION ALL SELECT id, klass, student, qid, subject, score, total,"
        " COALESCE(seconds,0) AS seconds, ts, '' AS qtitle FROM lesson_reports"
        + (" WHERE " + " AND ".join(lparts) if lparts else "") + ")"
    )
    return sql, list(args) + list(largs)


def questions(_db, include_demo=False, klass=None, day=None):
    """按题汇总：[(题号, 科目, 标题, 作答人次, 平均得分率, 满分人次, 平均用时)]"""
    src, args = _src_all(_db, include_demo, klass, day)
    rows = _db.q.execute(
        "SELECT qid, subject, MAX(qtitle), COUNT(*),"
        " SUM(score), SUM(total),"
        " SUM(seconds),"
        " SUM(CASE WHEN total>0 AND score>=total-0.0001 THEN 1 ELSE 0 END)"
        " FROM " + src + " GROUP BY qid, subject", args).fetchall()
    out = []
    for qid, subj, title, n, s, t, sec, full in rows:
        rate = (s / t) if t else 0.0
        avg = int(sec / n) if n else 0
        out.append((qid, subj, title, n, rate, full, avg))
    out.sort(key=lambda r: (str(r[1]), r[0] or 0))
    return out


def board(_db, include_demo=False, klass=None, day=None):
    """教师端「排行榜」三块数据：总览 / 科目榜 / 题目榜 / 记录榜。

    口径（**必须与 questions、ranking 同一套**，否则老师会发现两页数字对不上）：

    - 正确率 = ``SUM(score) / SUM(total)``，按人次加权。不是"把每人的
      百分比再平均" —— 那样 1 人做 10 题和 1 人做 1 题权重一样，会偏。
    - 平均用时 = ``SUM(seconds) / COUNT(*)``，只统计 ``total>0`` 的记录。
    - 满分 = ``score >= total - 0.0001``（浮点误差，与 questions 一致）。
    - 记录榜 = 该题**满分记录里用时最短**的那条；同秒取 ``ts`` 更早的
      （先做到的人保持记录），再同则按 id 兜底，保证刷新不跳人。

    记录榜跟随筛选：选"全部班级"= 全校记录；选了班 = 那个班的记录。
    两边同时给没有意义（全部班级时"班记录"该列哪个班？），所以只给一份，
    前端按当前范围改标题。
    """
    src, args = _src_all(_db, include_demo, klass, day, extra="total>0")

    row = _db.q.execute(
        "SELECT COUNT(*), COUNT(DISTINCT COALESCE(klass,'')||'/'||COALESCE(student,'')),"
        " SUM(score), SUM(total), SUM(seconds),"
        " SUM(CASE WHEN score>=total-0.0001 THEN 1 ELSE 0 END)"
        " FROM " + src, args).fetchone()
    n, people, s, t, sec, full = [x or 0 for x in row]
    summary = {
        "calls": n, "people": people,
        "rate": (s / t) if t else 0.0,
        "avgSeconds": int(sec / n) if n else 0,
        "full": full,
        "fullRate": (full / n) if n else 0.0,
    }

    subjects = []
    for sj, cn, ss, st, cs, cf in _db.q.execute(
            "SELECT COALESCE(subject,''), COUNT(*), SUM(score), SUM(total),"
            " SUM(seconds),"
            " SUM(CASE WHEN score>=total-0.0001 THEN 1 ELSE 0 END)"
            " FROM " + src + " GROUP BY COALESCE(subject,'')", args).fetchall():
        cn = cn or 0
        subjects.append({
            "subject": sj, "n": cn,
            "rate": (ss / st) if st else 0.0,
            "avgSeconds": int((cs or 0) / cn) if cn else 0,
            "full": cf or 0,
            "fullRate": ((cf or 0) / cn) if cn else 0.0,
        })
    # 弱科在前：正确率升序，同率按人次多的在前（样本大的更可信）
    subjects.sort(key=lambda x: (x["rate"], -x["n"], x["subject"]))

    questions = []
    for qid, sj, title, cn, ss, st, cs, cf in _db.q.execute(
            "SELECT qid, COALESCE(subject,''), MAX(qtitle), COUNT(*),"
            " SUM(score), SUM(total), SUM(seconds),"
            " SUM(CASE WHEN score>=total-0.0001 THEN 1 ELSE 0 END)"
            " FROM " + src + " GROUP BY qid, COALESCE(subject,'')",
            args).fetchall():
        cn = cn or 0
        questions.append({
            "qid": qid, "subject": sj, "qtitle": title, "n": cn,
            "rate": (ss / st) if st else 0.0,
            "avgSeconds": int((cs or 0) / cn) if cn else 0,
            "full": cf or 0,
        })
    # 最难的在前：正确率升序，同率按人次多的在前
    questions.sort(key=lambda x: (x["rate"], -x["n"], x["qid"] or 0))

    recs = []
    # ★ 满分过滤必须写在子查询里：写在外层会让"每题第一次提交"先被挑出来、
    #   再因不满分被丢掉 —— 记录榜会整片空掉。
    for qid, sj, ti, kl, stu, se, tot, ts in _db.q.execute(
            "SELECT qid, COALESCE(subject,''), COALESCE(qtitle,''),"
            " COALESCE(klass,''), COALESCE(student,''), COALESCE(seconds,0),"
            " total, COALESCE(ts,0) FROM ("
            "  SELECT *, ROW_NUMBER() OVER (PARTITION BY qid ORDER BY"
            "    COALESCE(seconds,0) ASC, COALESCE(ts,0) ASC, id ASC) AS rn"
            "  FROM " + src + " WHERE score>=total-0.0001) WHERE rn=1",
            args).fetchall():
        recs.append({"qid": qid, "subject": sj, "qtitle": ti, "klass": kl,
                     "student": stu, "seconds": se, "total": tot, "ts": ts})
    recs.sort(key=lambda x: x["seconds"])

    return {"summary": summary, "subjects": subjects,
            "questions": questions, "records": recs}


def weak_ops(_db, limit=15, include_demo=False):
    """全班最常错的**判分算子**（薄弱考点排行）。

    ★ 7.1.0：按算子号 ``prop`` 聚合，不再按考点名字符串。
      "插入文本框" 这种考点名在 5 道题里都出现，按名字合并等于把 5 道题
      混成一条，老师看不出是哪个知识点薄弱；按 prop_no 聚合才是同一类操作。
      旧数据（7.1.0 之前上报的 failed_items 没有 prop）回落到考点名，不丢数据。

    返回 ``[(展示名, 次数)]``，展示名取该算子下最常见的考点名。
    """
    parts, args = _db._parts(include_demo)
    w = (" WHERE " + " AND ".join(parts)) if parts else ""
    # ★ 7.2.0：归档表一起算。之前只查 reports，一次下课归档后"薄弱考点"
    #   整片空白，老师以为学情丢了（实际数据都在 lesson_reports 里）。
    lw, largs = _db._lr_parts(None, None)
    lw_sql = (" WHERE " + " AND ".join(lw)) if lw else ""
    rows = _db.q.execute(
        "SELECT COALESCE(failed_items,''), COALESCE(failed_ops,'') FROM reports" + w
        + " UNION ALL SELECT COALESCE(failed_items,''), COALESCE(failed_ops,'')"
          " FROM lesson_reports" + lw_sql,
        list(args) + list(largs)).fetchall()
    cnt: dict[str, int] = {}
    names: dict[str, dict[str, int]] = {}
    for fitems, fops in rows:
        for it in _db._items_of(fops, fitems):
            key = it.get("prop") or ("op:" + it["label"])
            cnt[key] = cnt.get(key, 0) + 1
            nm = names.setdefault(key, {})
            nm[it["label"]] = nm.get(it["label"], 0) + 1
    out = []
    for key, n in sorted(cnt.items(), key=lambda x: -x[1])[:limit]:
        best = max(names.get(key, {"": 0}).items(), key=lambda x: x[1])[0]
        out.append((best or key, n))
    return out


def student_detail(_db, name, host="", klass=None, day=None):
    """某个学生的逐条记录（双击查看用）。

    ★ 认人不认机：只按 (班级,) 姓名匹配，换过机位也能看到他全部记录。
    """
    sk, since = _db.classroom_scope()
    if since:
        # 课中详情抽屉同样只看本堂（别把上节课这人的旧记录混进来）
        klass = sk or klass
        day = None
    # ★ 7.0.1 课堂 Beta：带上 used_hint，抽屉里才能标出"这条是看提示做出来的"。
    sql = ("SELECT qid, subject, score, total, seconds, ts,"
           " COALESCE(used_hint,0) FROM reports"
           " WHERE student=?")
    args = [name]
    if klass:
        sql += " AND klass=?"
        args.append(klass)
    elif host:
        sql += " AND COALESCE(host,'')=?"
        args.append(host or "")
    if since:
        sql += " AND ts>=?"
        args.append(since)
    if day:
        sql += " AND " + _DAY + "=?"
        args.append(day)
    # ★ 7.2.0：并上归档明细，否则双击学生看"逐条记录"时下过课就空了。
    lsql = ("SELECT qid, subject, score, total, seconds, ts,"
            " COALESCE(used_hint,0) FROM lesson_reports WHERE student=?")
    largs = [name]
    if klass:
        lsql += " AND klass=?"
        largs.append(klass)
    if since:
        lsql += " AND ts>=?"
        largs.append(since)
    if day:
        lsql += " AND " + _DAY + "=?"
        largs.append(day)
    return _db.q.execute(
        "SELECT * FROM (" + sql + " UNION ALL " + lsql + ")"
        " ORDER BY ts DESC LIMIT 200", args + largs).fetchall()

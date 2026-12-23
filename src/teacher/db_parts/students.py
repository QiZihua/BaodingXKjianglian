# -*- coding: utf-8 -*-
"""TeacherDB · students 域。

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


__all__ = ("students", "_students_of_day", "goal_state", "set_goal", "seats_spec", "set_seats", "unsigned_seats", "answered_map", "hint_used_map", "below_goal_list")


def students(_db, within=None, include_demo=False, klass=None, day=None):
    """按**人**（班级 + 姓名）汇总：[(班级, 姓名, 机名, IP, 最近时间, 答题次数, 得分率, 总用时)]

    ★ 聚合维度是 **(班级, 姓名)，不是机位也不是 IP**。
    机房同一台机器一节课换一个人：机位/IP 不变但人换了，按机位聚合会把
    上一位和新一位混在一起、也没法判断谁还在。
    按姓名聚合后，"上一位"的 last_seen 停留在本节课开始之前 → 界面判离线、沉底。

    机位/IP 只作展示，取**这个人最近一次活动**的那台（换过机位就显示最新的）。

    ``include_demo=False``（默认）排除**教师机自己的演示记录**：
    教师在教师机上开学生端讲题，那些满分演示不该算进班级统计。

    ``day='YYYY-MM-DD'`` 只看那一天（同一个班不同日期是不同一节课）。

    ★ 一条 SQL 出全部字段。旧实现是"先 GROUP BY 拿名单，再对**每个学生**
      各跑 3 条 SQL"——一个班 60 人就是 181 条语句，是刷新耗时的主要来源之一。
      现在用窗口函数在库里一次算完（``ROW_NUMBER`` 取每人最近一条），
      60 人的查询从 18ms 降到 1~2ms，且**不随人数线性增长**。
    """
    # ★ 6.2.5 修复（学生页课中一张卡都没有）：6.2.2 起课中 ``_filter`` 默认给
    #   ``day="session"``，这里原来只要 day 非空就走 ``_students_of_day`` ——
    #   那条路的名单来自 reports（"那天谁交过卷"），于是只登录签到、还没交卷的
    #   学生整班消失（能收下发、学生页却没卡）。"session" 不是日历日期，应该
    #   走下面 seen 名单的常规路：act 自带「本班 + 上课之后还在活动」筛选，
    #   聚合仍按 _cond(day="session") 只看本堂成绩。
    if day and str(day).strip() != "session":
        return _db._students_of_day(day, include_demo, klass)
    w, wargs = _db._cond(include_demo, klass, day)
    # 名单来自 seen：课中同样只认「本班 + 上课之后还在活动的人」，
    # 否则上节课坐过这台机器的学生会变成一张张灰色空卡。
    # 课中传了 klass（老师切到别的班看历史，day 不是 session）时按那个班
    # 看全量 seen，不能再套上课班的 since，否则别班历史一个学生都出不来。
    sk, since = _db.classroom_scope()
    day_s = str(day or "").strip()
    klass_s = str(klass or "").strip()
    session_scope = (day_s == "session") or (not day_s and not klass_s and bool(since))
    kk = klass_s or (sk if session_scope else "") or None
    if session_scope and since:
        if kk:
            sw = " WHERE klass=? AND last_seen>=?"
            sargs = [kk, since]
        else:
            sw = " WHERE last_seen>=?"
            sargs = [since]
    elif kk:
        sw = " WHERE klass=?"
        sargs = [kk]
    else:
        sw = ""
        sargs = []
    sql = _db._STU_SQL.format(
        # 名单来自 seen（不限日期时"谁在线"就是 seen 的事）
        act=("SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
             " MAX(last_seen) AS last_seen FROM seen" + sw
             + " GROUP BY nk, ns"),
        spot=("SELECT nk, ns, host, ip FROM ("
              "SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
              " COALESCE(host,'') AS host, COALESCE(ip,'') AS ip,"
              " ROW_NUMBER() OVER (PARTITION BY COALESCE(klass,''),"
              "   COALESCE(student,'') ORDER BY last_seen DESC) AS rn"
              " FROM seen) WHERE rn=1"),
        src="v_reports", cond=w,
        cond2=(w.replace(" WHERE ", " AND ") if w else ""))
    rows = _db.q.execute(sql, sargs + wargs * 2).fetchall()
    out = []
    now = time.time()
    for r in rows:
        if within and now - (r[4] or 0) > within:
            continue
        t = r[7] or 0
        out.append((r[0], r[1], r[2], r[3], r[4] or 0, r[5] or 0,
                    (r[6] / t) if t else 0.0, int(r[8] or 0),
                    r[9], r[10], r[11], r[12]))
    # 班级升序、同班内**最近活动时间降序**（在线的人自然浮到前面）；
    # 姓名兜底，保证并列时行序稳定（卡片/表格不会每轮刷新就换位置）
    out.sort(key=lambda r: (r[0], -(r[4] or 0), r[1]))
    return out


def _students_of_day(_db, day, include_demo=False, klass=None):
    """某一天的学生名单。

    ★ 不能拿 ``seen`` 表判断"那天谁在"：它只存**最近一次**活动，
    一个学生这节课还在用（last_seen=今天），查昨天那节课时就会把他漏掉。
    所以带日期筛选时，名单直接从**当天的 reports** 里出。
    """
    w, args0 = _db._cond(include_demo, klass, day)
    # {cond} 在模板里出现两次（agg / lastq），{act} 一次、{spot} 一次 → 参数共 4 组
    # ★ 7.2.1 并源：v_reports 覆盖「活动表 + 归档明细」，否则按日期查历史课时
    #   （reports 已被清空）名单会是空的 —— 老师看到"这天一个人都没做"。
    sql = _db._STU_SQL.format(
        act=("SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
             " MAX(ts) AS last_seen FROM v_reports" + w + " GROUP BY nk, ns"),
        spot=("SELECT nk, ns, host, ip FROM ("
              "SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
              " COALESCE(host,'') AS host, COALESCE(ip,'') AS ip,"
              " ROW_NUMBER() OVER (PARTITION BY COALESCE(klass,''),"
              "   COALESCE(student,'') ORDER BY ts DESC, id DESC) AS rn"
              " FROM v_reports" + w + ") WHERE rn=1"),
        src="v_reports", cond=w,
        cond2=(w.replace(" WHERE ", " AND ") if w else ""))
    rows = _db.q.execute(sql, args0 * 4).fetchall()  # act+spot+agg+lastq
    out = []
    for r in rows:
        t = r[7] or 0
        out.append((r[0], r[1], r[2], r[3], r[4] or 0, r[5] or 0,
                    (r[6] / t) if t else 0.0, int(r[8] or 0),
                    r[9], r[10], r[11], r[12]))
    out.sort(key=lambda r: (r[0], -(r[4] or 0), r[1]))
    return out


def goal_state(_db):
    """本堂达标线 ``{goal, manual, auto, assignCount}``。

    默认跟随本轮下发题数（没下发时至少 1 题）；老师手改过就以手改值为准，
    直到点「自动」或下一堂课重新上课为止。
    """
    raw = (_db.get_flag(_db.GOAL_KEY) or "").strip()
    try:
        manual = int(raw)
    except (TypeError, ValueError):
        manual = 0
    if not 1 <= manual <= 30:
        manual = 0
    try:
        a = _db.assign_get()
        n = len(a["ids"]) if a else 0
    except Exception:
        n = 0
    return {"goal": manual or max(1, n), "manual": manual,
            "auto": manual == 0, "assignCount": n}


def set_goal(_db, n=None):
    """设达标线；``None / 0 / "auto"`` = 回到自动跟随下发题数。"""
    if n is None or str(n).strip().lower() in ("", "0", "auto"):
        _db.set_flag(_db.GOAL_KEY, "")
    else:
        try:
            v = max(1, min(30, int(n)))
        except (TypeError, ValueError):
            v = 1
        _db.set_flag(_db.GOAL_KEY, str(v))
    return _db.goal_state()


def seats_spec(_db):
    return (_db.get_flag(_db.SEATS_KEY) or "").strip()


def set_seats(_db, spec):
    _db.set_flag(_db.SEATS_KEY, str(spec or "").strip()[:60])


def unsigned_seats(_db, sk=None, since=0):
    """机号范围里**本堂没有签到**的机位（学生端没开 / 没登记 / 断网）。

    这些机位连 seen 都没有，靠成绩表永远发现不了 —— 座位表是唯一分母。
    """
    spec = _db.seats_spec()
    seats = _db.parse_seats(spec)
    if not seats:
        return []
    if sk is None and not since:
        sk, since = _db.classroom_scope()
    sql = "SELECT student, ip FROM seen WHERE 1=1"
    args = []
    if sk:
        sql += " AND klass=?"
        args.append(sk)
    if since:
        sql += " AND last_seen>=?"
        args.append(int(since))
    try:
        rows = _db.q.execute(sql, args).fetchall()
    except Exception:
        rows = []
    taken = set()
    for student, ip in rows:
        no, _src = _db.seat_of_student(sk, student, ip)
        if no:
            taken.add(int(no))
    return [n for n in seats if n not in taken]


def answered_map(_db, sk=None, since=0):
    """``{(班级, 姓名): 本堂去重作答题数}``。

    分子只认 ``reports``（自主评分产生的成绩）；分母在 :meth:`roster` 里
    来自 ``seen``。两者相减就是「谁没做 / 做少了」，不需要新增任何采集。
    """
    parts = ["COALESCE(demo,0)=0"]
    args = []
    if sk:
        parts.append("klass=?")
        args.append(sk)
    if since:
        parts.append("ts>=?")
        args.append(int(since))
    try:
        # ★ 7.2.1 并源：本堂没上课（since=0）时看的是"累计做过几题"，
        #   只查活动表的话归档后全班都变成 0 题。
        rows = _db.q.execute(
            "SELECT COALESCE(klass,''), student, COUNT(DISTINCT qid) "
            "FROM v_reports WHERE " + " AND ".join(parts) +
            " GROUP BY 1,2", args).fetchall()
    except Exception:
        return {}
    return {(r[0] or "", r[1] or ""): int(r[2] or 0) for r in rows}


def hint_used_map(_db, include_demo=False, klass=None, day=None):
    """``{(班级, 姓名): 本轮看过操作提示的题数}``。

    ★ 单独一条聚合，不塞进 ``_STU_SQL``：students() 的 12 元组被
      overview / reward / groups / roster 四处按位置解包，加列就要同改四处，
      而提示用量只有学生卡要用 —— 一条 GROUP BY 的代价远小于改坏四处。
    口径与 ``reports.used_hint`` 一致（1=看过提示卡），同一题多次提交只算一次
    （``COUNT(DISTINCT qid)``），排除演示记录。
    """
    w, args = _db._cond(include_demo, klass, day)
    parts = ["COALESCE(used_hint,0)=1"]
    if w:
        parts.append(w.replace(" WHERE ", "", 1))
    try:
        # ★ 7.2.1 并源：归档后活动表为空，学生卡上的"看过提示"会全部归 0。
        rows = _db.q.execute(
            "SELECT COALESCE(klass,''), student, COUNT(DISTINCT qid) "
            "FROM v_reports WHERE " + " AND ".join(p for p in parts if p) +
            " GROUP BY 1,2", args).fetchall()
    except Exception:
        return {}
    return {(r[0] or "", r[1] or ""): int(r[2] or 0) for r in rows}


def below_goal_list(_db, people=None):
    """未达标名单（带姓名机号，**只写进教师机本地的成绩归档**）。"""
    rows = people if people is not None else _db.roster()
    out = []
    for r in rows:
        if r["level"] not in ("zero", "below"):
            continue
        seat = r.get("seat")
        out.append({
            "机号": ("%02d" % seat) if seat else "",
            "姓名": r["student"],
            "作答": r["answered"],
            "达标线": r["goal"],
            "状态": "零作答" if r["level"] == "zero" else "未达标",
        })
    return out

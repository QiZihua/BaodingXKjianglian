# -*- coding: utf-8 -*-
"""学情追踪诊断引擎（4.3.4 新增）。

数据底座：``teacher.db`` 的 ``reports`` 表（``klass + student`` 维度、跨课堂持久化、
从不随下课清空）。本模块**只读** ``reports``，只在两张新增的映射表里写：

  ``kpoint_map(label, module, standard, enabled)``      考点 → 能力模块
  ``identity_map(klass, raw_name, canonical_name, verified)``  姓名校正 / 合并

长期追踪语义：默认按 ``klass`` **全历史**聚合，故意绕过课中 ``classroom_scope`` 的
本堂锁定（学情追踪要的就是跨课堂）。

掌握度阈值与 4.3.3 达标线同源：``<0.5`` 红 / ``0.5~0.79`` 琥珀 / ``>=0.8`` 绿。
"""
import json
import math
import time
from collections import defaultdict

# 掌握度阈值（与 4.3.3 达标线同源）
RED, AMBER = 0.50, 0.80

# 近因衰减半衰期（秒）：约 60 天，越近的提交权重越大
_DECAY_TAU = 60 * 86400

# 能力域 = 题库科目（与 src/bank.py 的 SUBJECT_NAME 同源，这里只做展示用的长名）。
# ★ 为什么按科目而不按 kpoint_map：模块（考点）数量随题库线性增长，而科目是
#   题库自带的、老师一个字都不用维护。映射维护继续保留，用来把考点归到更细的
#   自定义域（见 _module_map）；两者取"有映射用映射、没映射用科目"的兜底关系。
_DOMAIN = {
    "word": "Word 文字处理", "excel": "Excel 电子表格", "ppt": "PPT 演示文稿",
    "win": "Windows 操作", "net": "因特网应用",
    "single": "选择判断", "judge": "选择判断", "choice": "选择判断",
}
_DOMAIN_ORDER = ["Word 文字处理", "Excel 电子表格", "PPT 演示文稿",
                 "Windows 操作", "因特网应用", "选择判断"]


def _domain_of_subject(subject):
    """科目 → 能力域长名；认不出的科目原样兜底成一个域，绝不丢数据。"""
    s = (subject or "").strip()
    if not s:
        return "其它"
    return _DOMAIN.get(s.lower(), s)


def ensure_schema(con):
    """建两张映射表（幂等，失败即说明已存在）。"""
    con.execute(
        "CREATE TABLE IF NOT EXISTS kpoint_map("
        "label TEXT PRIMARY KEY, module TEXT NOT NULL, standard TEXT, "
        "enabled INTEGER DEFAULT 1)")
    con.execute(
        "CREATE TABLE IF NOT EXISTS identity_map("
        "klass TEXT, raw_name TEXT, canonical_name TEXT, verified INTEGER DEFAULT 0, "
        "PRIMARY KEY(klass, raw_name))")
    con.commit()


# ---------------------------------------------------------------- 小工具
def _module_map(con):
    """``label → module``（只取 enabled 的）。"""
    out = {}
    for label, module in con.execute(
            "SELECT label, module FROM kpoint_map WHERE enabled=1"):
        if label:
            out[label] = module or label
    return out


def _idmap(con):
    """``(klass, raw_name) → canonical_name``（只取 verified 的）。"""
    out = {}
    for klass, raw, canon in con.execute(
            "SELECT klass, raw_name, canonical_name FROM identity_map "
            "WHERE verified=1"):
        if klass and raw:
            out[(klass, raw)] = canon or raw
    return out


def _resolve(con, klass, student):
    """canonical 名 → 它名下所有 raw_name（含自身），供按人查询。"""
    rows = con.execute(
        "SELECT raw_name FROM identity_map "
        "WHERE klass=? AND canonical_name=? AND verified=1", (klass, student))
    raws = {r[0] for r in rows}
    raws.add(student)
    return raws


def _level(rate):
    if rate is None:
        return "amber"
    if rate < RED:
        return "red"
    if rate < AMBER:
        return "amber"
    return "green"


def _rows(db, klass):
    """5.0.0 统一数据源：跨课长期明细 + 当前活动明细（课中照样能看到）。

    返回 ``(student, qid, score, total, ts, subject, failed_items,
    failed_ops, lesson_key, module_hint)``；student 已是 canonical 名，
    lesson_key 是 ``L<lesson_id>`` 或 ``active``（本堂尚未归档）。
    """
    idm = _idmap(db.q)
    out = []
    for stu, qid, sc, tt, ts, subj, fi, fo, lid, hint in db.q.execute(
            "SELECT student,qid,score,total,ts,subject,"
            "COALESCE(failed_items,''),COALESCE(failed_ops,''),"
            "lesson_id,COALESCE(module_hint,'') FROM lesson_reports "
            "WHERE klass=?", (klass,)).fetchall():
        out.append((idm.get((klass, stu), stu), qid, sc or 0, tt or 0,
                    ts or 0, subj or "", fi or "", fo or "",
                    "L%s" % lid, hint or ""))
    for stu, qid, sc, tt, ts, subj, fi, fo in db.q.execute(
            "SELECT student,qid,score,total,ts,subject,"
            "COALESCE(failed_items,''),COALESCE(failed_ops,'') FROM reports "
            "WHERE klass=? AND COALESCE(demo,0)=0", (klass,)).fetchall():
        out.append((idm.get((klass, stu), stu), qid, sc or 0, tt or 0,
                    ts or 0, subj or "", fi or "", fo or "", "active", ""))
    return out


# ---------------------------------------------------------------- 考点维护
def class_kpoints(db, klass):
    """库里出现过的考点 label + 当前映射到的 module（映射维护界面用）。"""
    counts = {}
    for _stu, _qid, _sc, _tt, _ts, _subj, fitems, fops, _key, hint in _rows(db, klass):
        for it in db._items_of(fops, fitems):
            label = it["label"]
            if label:
                counts[label] = counts.get(label, 0) + 1
        # module_hint 是归档时的模块快照：老明细即便 failed_items 丢了也还能统计
        if not fitems and hint:
            try:
                for mod in json.loads(hint):
                    if mod:
                        counts[mod] = counts.get(mod, 0) + 1
            except Exception:
                pass
    mm = _module_map(db.q)
    items = [{"label": l, "count": c, "module": mm.get(l, "")}
             for l, c in sorted(counts.items(), key=lambda kv: -kv[1])]
    return {"items": items, "modules": sorted({m for m in mm.values() if m})}


def kpoint_map_get(db):
    rows = db.q.execute(
        "SELECT label, module, standard, enabled FROM kpoint_map").fetchall()
    return [{"label": l, "module": m, "standard": st, "enabled": bool(e)}
            for l, m, st, e in rows]


def kpoint_map_set(db, label, module, standard=None, enabled=1):
    db.con.execute(
        "INSERT INTO kpoint_map(label, module, standard, enabled) VALUES(?,?,?,?) "
        "ON CONFLICT(label) DO UPDATE SET module=excluded.module, "
        "standard=excluded.standard, enabled=excluded.enabled",
        (label, module, standard, enabled))
    db.con.commit()


# ---------------------------------------------------------------- 身份校正
def identity_pending(db):
    """库里出现过、但尚未 verified 的 (klass, raw_name) 清单（按班分组）。"""
    q = db.q
    rows = q.execute(
        "SELECT DISTINCT klass, student FROM ("
        "  SELECT klass, student FROM reports WHERE COALESCE(demo,0)=0"
        "  UNION ALL"
        "  SELECT klass, student_raw AS student FROM lesson_reports"
        ") WHERE (klass, student) NOT IN ("
        "  SELECT klass, raw_name FROM identity_map WHERE verified=1)"
        " ORDER BY klass, student").fetchall()
    out = defaultdict(list)
    for klass, student in rows:
        out[klass or ""].append(student or "")
    return [{"klass": k, "names": v} for k, v in out.items()]


def identity_merge(db, klass, raw_name, canonical_name):
    db.con.execute(
        "INSERT INTO identity_map(klass, raw_name, canonical_name, verified) "
        "VALUES(?,?,?,1) "
        "ON CONFLICT(klass, raw_name) DO UPDATE SET "
        "canonical_name=excluded.canonical_name, verified=1",
        (klass, raw_name, canonical_name or raw_name))
    db.con.commit()


# ---------------------------------------------------------------- 概览矩阵
def overview(db, klass):
    """班级 × 模块 掌握度矩阵 + 学生分层（方案 A 热力图数据源）。

    掌握度 = 该学生在某模块上所有题（最后一次提交）的**近因加权得分率**；
    模块归属由 ``failed_items.label → kpoint_map.module`` 决定，未映射的 label
    自身即一个模块。学生名经 ``identity_map`` 归并到 canonical。

    ★ 5.0.2 新增「能力域」（``domains`` / ``domain_matrix`` / ``students[].domains``
      / ``modules_of_domain``）：模块（考点）数量随题库线性增长，一个班一学期
      就能到几十上百列，热力图横向无限变宽 —— 能力域按**题库科目**兜底分组
      （老师不用维护 kpoint_map 也能用），列数固定 ≤6，考点明细降为二级视图。
      原 ``modules`` / ``class_matrix`` / ``mastery`` 全部保留，后端零破坏。
    """
    now = int(time.time())
    mm = _module_map(db.q)
    q = db.q

    # 每题出现的模块集合（去重）+ 该题所属科目（用于能力域分组）
    # 5.0.0：数据源换成「跨课长期表 + 当前活动表」，课中/课后口径一致
    rows = _rows(db, klass)
    qmods = {}
    qsubj = {}
    for _stu, qid, _sc, _tt, _ts, subj, fitems, fops, _key, hint in rows:
        mods = {mm.get(it["label"], it["label"])
                for it in db._items_of(fops, fitems)}
        if not mods and hint:
            try:
                mods = set(json.loads(hint))
            except Exception:
                pass
        qmods.setdefault(qid, set()).update(mods)
        if subj:
            qsubj[qid] = subj

    # 每人每题最后一次提交（按 ts 升序，后写覆盖）
    last = {}
    for stu, qid, sc, tt, ts, _subj, _fi, _fo, _key, _hint in sorted(
            rows, key=lambda r: (r[4], r[1])):
        last[(stu, qid)] = (sc, tt, ts)

    stu_mod = {}
    stu_dom = {}
    # 模块 → 能力域：按"含该模块的题"的科目投票决定（同一考点跨科目时取多数）
    mod_dom_vote = {}
    for (who, qid), (sc, tt, ts) in last.items():
        if not tt:
            continue
        rate = max(0.0, min(1.0, sc / tt))
        w = math.exp(-(now - (ts or now)) / _DECAY_TAU)
        dom = _domain_of_subject(qsubj.get(qid, ""))
        for mod in (qmods.get(qid) or set()):
            stu_mod.setdefault(who, {}).setdefault(mod, []).append((rate, w))
            stu_dom.setdefault(who, {}).setdefault(dom, []).append((rate, w))
            mod_dom_vote.setdefault(mod, {}).setdefault(dom, 0)
            mod_dom_vote[mod][dom] += 1

    mod_count = {}
    for who, mm2 in stu_mod.items():
        for mod in mm2:
            mod_count[mod] = mod_count.get(mod, 0) + 1
    modules = [m for m, _ in sorted(mod_count.items(), key=lambda kv: -kv[1])]

    dom_count = {}
    for who, dd in stu_dom.items():
        for dom in dd:
            dom_count[dom] = dom_count.get(dom, 0) + 1
    domains = sorted(dom_count, key=lambda d: (
        _DOMAIN_ORDER.index(d) if d in _DOMAIN_ORDER else 99, d))

    mod_domain = {}
    modules_of_domain = {d: [] for d in domains}
    for mod in modules:
        votes = mod_dom_vote.get(mod) or {}
        dom = max(votes, key=lambda k: votes[k]) if votes else "其它"
        mod_domain[mod] = dom
        modules_of_domain.setdefault(dom, []).append(mod)

    students = []
    class_sum = {m: [0.0, 0.0] for m in modules}
    dom_class = {d: [0.0, 0.0] for d in domains}
    for who in sorted(stu_mod):
        mm2 = stu_mod[who]
        dd = stu_dom.get(who) or {}
        mastery, dmastery, ow = {}, {}, [0.0, 0.0]
        for mod in modules:
            arr = mm2.get(mod)
            if arr:
                sw = sum(w for _, w in arr)
                sr = sum(r * w for r, w in arr)
                rate = sr / sw if sw else 0
                mastery[mod] = round(rate, 3)
                class_sum[mod][0] += sr
                class_sum[mod][1] += sw
        for dom in domains:
            arr = dd.get(dom)
            if arr:
                sw = sum(w for _, w in arr)
                sr = sum(r * w for r, w in arr)
                dmastery[dom] = round(sr / sw, 3) if sw else 0
                dom_class[dom][0] += sr
                dom_class[dom][1] += sw
                ow[0] += sr
                ow[1] += sw
        overall = round(ow[0] / ow[1], 3) if ow[1] else None
        students.append({"student": who, "overall": overall,
                         "level": _level(overall), "mastery": mastery,
                         "domains": dmastery})
    class_matrix = {m: round(s[0] / s[1], 3) if s[1] else None
                    for m, s in class_sum.items()}
    domain_matrix = {d: round(s[0] / s[1], 3) if s[1] else None
                     for d, s in dom_class.items()}
    red = sum(1 for r in students if r["level"] == "red")
    amber = sum(1 for r in students if r["level"] == "amber")
    green = sum(1 for r in students if r["level"] == "green")
    return {
        "modules": modules,
        "students": students,
        "class_matrix": class_matrix,
        "domains": domains,
        "domain_matrix": domain_matrix,
        "modules_of_domain": modules_of_domain,
        "mod_domain": mod_domain,
        "summary": {"total": len(students), "red": red,
                    "amber": amber, "green": green,
                    "lesson_count": len({r[8] for r in rows}),
                    "first_ts": min((r[4] for r in rows), default=0),
                    "last_ts": max((r[4] for r in rows), default=0)},
    }


# ---------------------------------------------------------------- 个人报告
def student_report(db, klass, student):
    """学生个人纵向报告：时间轴 + 模块掌握度 + 顽固点 + 成长。

    ``student`` 可接受 canonical 或 raw 名；内部经 ``identity_map`` 解析到名下全部
    raw_name 再聚合。
    """
    now = int(time.time())
    mm = _module_map(db.q)
    idm = _idmap(db.q)
    canonical = _idmap(db.q).get((klass, student), student)
    rows = [r for r in _rows(db, klass) if r[0] == canonical]

    mod_day = defaultdict(lambda: defaultdict(list))   # mod → day → [rate]
    mod_errday = defaultdict(set)                      # mod → {day}
    mod_errlesson = defaultdict(set)                   # mod → {lesson_key}
    timeline = defaultdict(lambda: [0.0, 0])           # day → [sum_rate, count]
    last_ts_mod = {}
    for _stu, _qid, sc, tt, ts, _subj, fitems, fops, lkey, hint in rows:
        day = time.strftime("%Y-%m-%d", time.localtime(ts or now))
        rate = max(0.0, min(1.0, (sc or 0) / tt)) if tt else None
        if rate is not None:
            timeline[day][0] += rate
            timeline[day][1] += 1
        mods = [mm.get(it["label"], it["label"])
                for it in db._items_of(fops, fitems)]
        if not mods and hint:
            try:
                mods = json.loads(hint)
            except Exception:
                mods = []
        for mod in mods:
            if rate is not None:
                mod_day[mod][day].append(rate)
            mod_errday[mod].add(day)
            mod_errlesson[mod].add(lkey)
            last_ts_mod[mod] = max(last_ts_mod.get(mod, 0), ts or 0)

    modules = []
    for mod, daymap in mod_day.items():
        sr = sw = 0.0
        for day, rates in daymap.items():
            day_ts = time.mktime(time.strptime(day, "%Y-%m-%d"))
            w = math.exp(-(now - day_ts) / _DECAY_TAU) * len(rates)
            sr += sum(rates) * w
            sw += w
        rate = round(sr / sw, 3) if sw else 0
        err_days = len(mod_errday.get(mod, set()))
        err_lessons = len(mod_errlesson.get(mod, set()))
        modules.append({"module": mod, "rate": rate, "level": _level(rate),
                        "stubborn": err_days >= 2 or err_lessons >= 2,
                        "err_days": err_days, "err_lessons": err_lessons,
                        "last_ts": last_ts_mod.get(mod, 0)})
    modules.sort(key=lambda x: (x["level"] != "red", -x["rate"]))

    # 5.0.0：按堂课聚合的时间轴（前端可切换，回应「同班不同课」）
    lesson_acc = defaultdict(lambda: [0.0, 0, 0])
    for _stu, _qid, sc, tt, ts, _subj, _fi, _fo, lkey, _hint in rows:
        if not tt:
            continue
        acc = lesson_acc[lkey]
        acc[0] += max(0.0, min(1.0, sc / tt))
        acc[1] += 1
        acc[2] = min(acc[2] or (ts or now), ts or now) if acc[2] else (ts or now)
    lesson_tl = [
        {"lesson": k, "rate": round(v[0] / v[1], 3), "count": v[1],
         "ts": v[2]}
        for k, v in sorted(lesson_acc.items(), key=lambda kv: kv[1][2])
    ]

    tl = sorted(timeline.items(), key=lambda kv: kv[0])
    tl = [{"date": d, "rate": round(s / c, 3), "count": c}
          for d, (s, c) in tl]
    cutoff = now - 30 * 86400
    recent = [t["rate"] for t in tl
              if time.mktime(time.strptime(t["date"], "%Y-%m-%d")) >= cutoff]
    earlier = [t["rate"] for t in tl
               if time.mktime(time.strptime(t["date"], "%Y-%m-%d")) < cutoff]
    overall_now = round(sum(recent) / len(recent), 3) if recent else None
    overall_before = round(sum(earlier) / len(earlier), 3) if earlier else None
    growth = (round(overall_now - overall_before, 3)
              if overall_now is not None and overall_before is not None else None)
    stubborn = [m["module"] for m in modules if m["stubborn"]]
    return {
        "student": canonical, "overall_now": overall_now,
        "overall_before": overall_before, "growth": growth,
        "lesson_count": len({r[8] for r in rows}),
        "first_ts": min((r[4] for r in rows), default=0),
        "last_ts": max((r[4] for r in rows), default=0),
        "timeline": tl, "lesson_timeline": lesson_tl,
        "modules": modules, "stubborn": stubborn,
        "suggestion": _suggest(modules, overall_now, growth),
    }


def _suggest(modules, overall_now, growth):
    red = [m["module"] for m in modules if m["level"] == "red"]
    stub = [m["module"] for m in modules if m["stubborn"]]
    parts = []
    if red:
        parts.append("优先补「%s」等薄弱模块" % "、".join(red[:3]))
    if stub:
        parts.append("「%s」跨多堂课反复出错，建议个性化补偿练习" % "、".join(stub[:3]))
    if growth is not None and growth > 0.03:
        parts.append("近 30 天掌握度提升 %.0f%%，保持节奏" % (growth * 100))
    if not parts:
        return "该生近期表现稳定，暂无显著薄弱点。"
    return "；".join(parts) + "。"


# ---------------------------------------------------------------- 后进生
def _lag_level(overall, stubborn):
    if overall is None:
        return "amber"
    if overall < RED or stubborn >= 3:
        return "red"
    if overall < AMBER or stubborn >= 1:
        return "amber"
    return "green"


def laggards(db, klass):
    """后进生分层（多信号融合）：红 = 重点帮扶 / 黄 = 关注 / 绿 = 可培为小老师。

    信号：综合掌握度（近因加权）+ 顽固点数量（跨 >=2 堂仍错的模块数）+
    近 30 天低分堂次。绿层里成长明显的人可标记为「进步」。
    """
    now = int(time.time())
    mm = _module_map(db.q)
    idm = _idmap(db.q)
    stu = {}
    for sname, _qid, sc, tt, ts, _subj, fitems, fops, lkey, hint in _rows(db, klass):
        who = sname                      # _rows 已归并到 canonical
        s = stu.setdefault(who, {"rate": [0.0, 0], "mod_rate": defaultdict(list),
                                 "mod_errday": defaultdict(set),
                                 "mod_errlesson": defaultdict(set),
                                 "recent_below": 0, "days": set(),
                                 "lessons": set()})
        day = time.strftime("%Y-%m-%d", time.localtime(ts or now))
        s["days"].add(day)
        s["lessons"].add(lkey)
        rate = max(0.0, min(1.0, (sc or 0) / tt)) if tt else None
        if rate is not None:
            s["rate"][0] += rate
            s["rate"][1] += 1
            if (now - (ts or now)) <= 30 * 86400 and rate < 0.6:
                s["recent_below"] += 1
        mods = [mm.get(it["label"], it["label"])
                for it in db._items_of(fops, fitems)]
        if not mods and hint:
            try:
                mods = json.loads(hint)
            except Exception:
                mods = []
        for mod in mods:
            if rate is not None:
                s["mod_rate"][mod].append(rate)
            s["mod_errday"][mod].add(day)
            s["mod_errlesson"][mod].add(lkey)

    result = []
    for who, s in stu.items():
        overall = round(s["rate"][0] / s["rate"][1], 3) if s["rate"][1] else None
        stubborn = sum(
            1 for m, days in s["mod_errday"].items()
            if len(days) >= 2 or len(s["mod_errlesson"].get(m, set())) >= 2)
        level = _lag_level(overall, stubborn)
        # 成长：近因加权 vs 远因加权平均（粗略）
        recent_w, recent_s = 0.0, 0.0
        for m, rates in s["mod_rate"].items():
            for r in rates:
                recent_s += r
                recent_w += 1
        avg = recent_s / recent_w if recent_w else None
        improving = (overall is not None and avg is not None
                     and overall >= avg and stubborn == 0 and level != "red")
        result.append({"student": who, "overall": overall, "level": level,
                       "stubborn_count": stubborn,
                       "recent_below": s["recent_below"], "days": len(s["days"]),
                       "lessons": len(s["lessons"]),
                       "improving": bool(improving)})
    result.sort(key=lambda r: ({"red": 0, "amber": 1, "green": 2}[r["level"]],
                               -r["stubborn_count"], r["student"]))
    red = [r for r in result if r["level"] == "red"]
    amber = [r for r in result if r["level"] == "amber"]
    green = [r for r in result if r["level"] == "green"]
    return {"red": red, "amber": amber, "green": green,
            "summary": {"red": len(red), "amber": len(amber), "green": len(green)}}

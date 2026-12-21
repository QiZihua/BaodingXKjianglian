# -*- coding: utf-8 -*-
"""学情追踪诊断引擎（4.3.4 新增；6.3.1 口径纠偏）。

数据底座：``teacher.db`` 的 ``reports`` 表（活动）+ ``lesson_reports`` 表（跨课堂长期），
本模块**只读**明细，只在两张映射表里写：

  ``kpoint_map(label, subject, module, standard, enabled)``   考点 → 能力模块
  ``identity_map(klass, raw_name, canonical_name, verified)``  姓名校正 / 合并

长期追踪语义：默认按 ``klass`` **全历史**聚合，故意绕过课中 ``classroom_scope`` 的
本堂锁定（学情追踪要的就是跨课堂）。

掌握度阈值与 4.3.3 达标线同源：``<0.5`` 红 / ``0.5~0.79`` 琥珀 / ``>=0.8`` 绿。

★ 6.3.1 口径纠偏（详见 docs/6.3.1-学情页功能与逻辑优化梳理.md）：
  1. **单一分层来源**：``laggards.level`` 直接复用 ``overview`` 的学生分层
     （overall 的 ``_level``），不再用「顽固点 ≥3 即红」的一票否决——实测那会让
     一个 overall 0.96 的班 52 人里 49 人判红。顽固点只作排序与说明信号。
  2. **顽固点重定义**：= 模块「最近一次提交仍错」∩「跨 ≥2 天或 ≥2 堂课出现过错」。
     历史错、后来改对的不再算顽固（与「每题最后一次提交」口径一致）。
  3. **个人报告并轨**：``student_report`` 的模块掌握度与综合分直接取 ``overview``
     同一次计算的结果（同一学生同一模块两处数字必然相等），并修掉旧实现里
     权重多乘 ``len(rates)`` 导致掌握度能算出 1114% 的算术 bug；
     时间轴/成长也按「每题最后一次提交」聚合。
  4. **科目感知的考点映射**：``kpoint_map`` 主键 ``(label, subject)``，
     解析顺序 ``(label, subject) → (label, '') → 模式归并``（见 kpoint_seed）。
  5. **缓存**：key 用 ``(klass, 窗口标签)``（all/7d/30d），不再随每秒变化的
     ``since`` 时间戳无限增长；LRU 上限 32 条、TTL 15s（与前端 15s 轮询同拍）。
"""
import json
import math
import time
from collections import OrderedDict, defaultdict

from src.kpoint_seed import resolve_module

# 掌握度阈值（与 4.3.3 达标线同源）
RED, AMBER = 0.50, 0.80

# 近因衰减半衰期（秒）：约 60 天，越近的提交权重越大
_DECAY_TAU = 60 * 86400

# 「近期」窗口（秒）：近 30 天。用于成长对比切分、近 30 天低分题数统计；
# 与上面的衰减半衰期是两回事——半衰期是跨题加权的时间常数，这里是"近期"计数窗口。
RECENT_WINDOW = 30 * 86400

# 「低分提交」阈值：近 30 天里某题最新一次得分率低于它，计 1 道低分题。
LOW_RATE = 0.60

# 成长门槛：近 30 天与更早两侧各至少这么多个记录日、且提升 >= 3pt 才算「进步」。
GROWTH_MIN_DAYS = 2
GROWTH_MIN_DELTA = 0.03

# 相对窗口：标签 → 天数（''/all = 全历史）。
WINDOW_DAYS = {"7d": 7, "30d": 30}

# 学情原始行结果的进程内短缓存：一轮并发请求（overview/laggards/kpoints/identity）
# 共享同一次全量读取。key = (klass, 窗口标签)——不能把每秒变化的 since 时间戳
# 放进 key：前端 15s 轮询每次都会算出一个新 since，旧实现在 7d/30d 下每轮新增
# 一条永不淘汰的缓存，内存单调增长。现在 TTL 与轮询同拍（15s），LRU 上限兜底。
_ROWS_CACHE = OrderedDict()
_ROWS_TTL = 15.0
_ROWS_MAX = 32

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
    """建两张映射表（幂等）。kpoint_map 主键 (label, subject)；老表结构就地迁移。"""
    cols = [r[1] for r in con.execute("PRAGMA table_info(kpoint_map)").fetchall()]
    if cols and "subject" not in cols:
        con.executescript(
            "ALTER TABLE kpoint_map RENAME TO kpoint_map_old;"
            "CREATE TABLE kpoint_map("
            " label TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',"
            " module TEXT NOT NULL, standard TEXT, enabled INTEGER DEFAULT 1,"
            " PRIMARY KEY(label, subject));"
            "INSERT OR IGNORE INTO kpoint_map(label, subject, module, standard, enabled)"
            " SELECT label, '', module, standard, COALESCE(enabled,1) FROM kpoint_map_old;"
            "DROP TABLE kpoint_map_old;")
    else:
        con.execute(
            "CREATE TABLE IF NOT EXISTS kpoint_map("
            "label TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',"
            "module TEXT NOT NULL, standard TEXT, enabled INTEGER DEFAULT 1, "
            "PRIMARY KEY(label, subject))")
    con.execute(
        "CREATE TABLE IF NOT EXISTS identity_map("
        "klass TEXT, raw_name TEXT, canonical_name TEXT, verified INTEGER DEFAULT 0, "
        "PRIMARY KEY(klass, raw_name))")
    con.commit()


# ---------------------------------------------------------------- 小工具
def _module_map(con):
    """``{(label, subject): module}``（只取 enabled 的）；subject='' 为通用映射。"""
    out = {}
    for row in con.execute(
            "SELECT label, COALESCE(subject,''), module FROM kpoint_map WHERE enabled=1"):
        label, subject, module = row[0], (row[1] or "").strip().lower(), row[2]
        if label:
            out[(label, subject)] = module or label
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


def _bank_qid_labels():
    """题库每题断言考点全集 ``{qid: [label,...]}``；题库未载入/异常时返回 {}。

    学情诊断用它把「交过题」纳入模块覆盖：满分题没有错点记录，仅凭 failed_items
    会在模块掌握度里缺失；补上题库全集后，做对的题也按整题得分率计入对应模块。
    """
    try:
        from src import bank
        return bank.qid_labels() or {}
    except Exception:
        return {}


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


def _clamp_rate(sc, tt):
    """得分率夹紧到 [0,1]；total 为 0/空返回 None（不参与统计）。"""
    try:
        tt = float(tt or 0)
        if tt <= 0:
            return None
        r = float(sc or 0) / tt
    except Exception:  # noqa: BLE001
        return None
    return max(0.0, min(1.0, r))


def _day_of(ts, now):
    return time.strftime("%Y-%m-%d", time.localtime(ts or now))


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


# ---------------------------------------------------------------- 明细读取
def _window_tag(window):
    """把 range（'7d'/'30d'/''/all）或旧的绝对 since 时间戳归一成窗口标签。"""
    if isinstance(window, (int, float)) and window and window > 0:
        days = (time.time() - float(window)) / 86400.0
        if days <= WINDOW_DAYS["7d"] + 0.1:
            return "7d"
        if days <= WINDOW_DAYS["30d"] + 0.1:
            return "30d"
        return "all"
    w = str(window or "all").strip().lower()
    return w if w in WINDOW_DAYS else "all"


def clear_cache():
    """清空学情明细缓存（测试与数据维护用）。"""
    _ROWS_CACHE.clear()


def _cache_put(key, rows, nowc):
    _ROWS_CACHE[key] = (nowc + _ROWS_TTL, rows)
    _ROWS_CACHE.move_to_end(key)
    for k in [k for k, v in _ROWS_CACHE.items() if v[0] <= nowc]:
        _ROWS_CACHE.pop(k, None)
    while len(_ROWS_CACHE) > _ROWS_MAX:
        _ROWS_CACHE.popitem(last=False)


def _rows(db, klass, window="all"):
    """5.0.0 统一数据源：跨课长期明细 + 当前活动明细（课中照样能看到）。

    返回 ``(student, qid, score, total, ts, subject, failed_items,
    failed_ops, lesson_key, module_hint, used_hint)``；student 已是 canonical 名，
    lesson_key 是 ``L<lesson_id>`` 或 ``active``（本堂尚未归档）。

    ``window``：``'all'`` / ``'7d'`` / ``'30d'``（也兼容绝对 since 时间戳，会归到
    最近的命名窗口）。只取窗口内的提交；窗口边界在**取数时刻**按当前时间现算。
    """
    tag = _window_tag(window)
    since = 0 if tag == "all" else int(time.time()) - WINDOW_DAYS[tag] * 86400
    key = (klass, tag)
    nowc = time.time()
    hit = _ROWS_CACHE.get(key)
    if hit and hit[0] > nowc:
        _ROWS_CACHE.move_to_end(key)
        return hit[1]
    idm = _idmap(db.q)
    out = []
    lr_sql = ("SELECT student,qid,score,total,ts,subject,"
              "COALESCE(failed_items,''),COALESCE(failed_ops,''),"
              "lesson_id,COALESCE(module_hint,''),COALESCE(used_hint,0) FROM lesson_reports "
              "WHERE klass=?")
    lr_args = [klass]
    rp_sql = ("SELECT student,qid,score,total,ts,subject,"
              "COALESCE(failed_items,''),COALESCE(failed_ops,''),COALESCE(used_hint,0) FROM reports "
              "WHERE klass=? AND COALESCE(demo,0)=0")
    rp_args = [klass]
    if since > 0:
        lr_sql += " AND ts>=?"
        lr_args.append(since)
        rp_sql += " AND ts>=?"
        rp_args.append(since)
    for stu, qid, sc, tt, ts, subj, fi, fo, lid, hint, uh in db.q.execute(
            lr_sql, tuple(lr_args)).fetchall():
        out.append((idm.get((klass, stu), stu), qid, sc or 0, tt or 0,
                    ts or 0, subj or "", fi or "", fo or "",
                    "L%s" % lid, hint or "", 1 if uh else 0))
    for stu, qid, sc, tt, ts, subj, fi, fo, uh in db.q.execute(
            rp_sql, tuple(rp_args)).fetchall():
        out.append((idm.get((klass, stu), stu), qid, sc or 0, tt or 0,
                    ts or 0, subj or "", fi or "", fo or "", "active", "",
                    1 if uh else 0))
    _cache_put(key, out, nowc)
    return out


def _last_by_q(rows):
    """每人每题最后一次提交（按 ts 升序，后写覆盖）。返回 ``{(student, qid): 行}``。"""
    last = {}
    for r in sorted(rows, key=lambda x: (x[4] or 0, x[1])):
        last[(r[0], r[1])] = r
    return last


def _mods_of_items(db, mm, fitems, fops, subject, hint=""):
    """(failed_ops, failed_items) → 模块集合；没有错点且给了 module_hint 时用快照。"""
    mods = set()
    for it in db._items_of(fops, fitems):
        m = resolve_module(mm, it.get("label"), subject)
        if m:
            mods.add(m)
    if not mods and hint:
        try:
            mods = {m for m in json.loads(hint) if m}
        except Exception:  # noqa: BLE001
            mods = set()
    return mods


# ---------------------------------------------------------------- 考点维护
def class_kpoints(db, klass, since=0):
    """库里出现过的考点 label（带科目）+ 当前映射（映射维护界面用）。

    每条：``label / subject / count / module（老师精确映射，空=未映射）/ auto（模式归并结果）``。
    """
    counts = {}
    for r in _rows(db, klass, since):
        subj = (r[5] or "").strip().lower()
        items = db._items_of(r[7], r[6])
        for it in items:
            label = it["label"]
            if label:
                counts[(label, subj)] = counts.get((label, subj), 0) + 1
        # module_hint 是归档时的模块快照：老明细即便 failed_items 丢了也还能统计
        if not r[6] and r[9]:
            try:
                for mod in json.loads(r[9]):
                    if mod:
                        counts[(mod, "")] = counts.get((mod, ""), 0) + 1
            except Exception:  # noqa: BLE001
                pass
    mm = _module_map(db.q)
    items = []
    for (label, subj), c in sorted(counts.items(), key=lambda kv: -kv[1]):
        exact = mm.get((label, subj)) or mm.get((label, "")) or ""
        auto = "" if exact else (resolve_module(mm, label, subj) or "")
        items.append({"label": label, "subject": subj, "count": c,
                      "module": exact, "auto": auto})
    return {"items": items, "modules": sorted({m for m in mm.values() if m})}


def kpoint_map_get(db):
    rows = db.q.execute(
        "SELECT label, COALESCE(subject,''), module, standard, enabled FROM kpoint_map"
    ).fetchall()
    return [{"label": l, "subject": s, "module": m, "standard": st, "enabled": bool(e)}
            for l, s, m, st, e in rows]


def kpoint_map_set(db, label, module, standard=None, enabled=1, subject=""):
    """写一条映射。``subject=''`` 为通用；带科目时只对该科目的题生效（优先于通用）。"""
    db.con.execute(
        "INSERT INTO kpoint_map(label, subject, module, standard, enabled) VALUES(?,?,?,?,?) "
        "ON CONFLICT(label, subject) DO UPDATE SET module=excluded.module, "
        "standard=excluded.standard, enabled=excluded.enabled",
        (label, (subject or "").strip().lower(), module, standard, enabled))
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
def overview(db, klass, since=0):
    """班级 × 模块 掌握度矩阵 + 学生分层（方案 A 热力图数据源；全站唯一分层来源）。

    掌握度 = 该学生在某模块上所有题（最后一次提交）的**近因加权得分率**；
    模块归属 = ``failed_items.label → kpoint_map``（按科目优先）∪ 题库断言考点全集；
    未映射的 label 若命中模式归并则归大类，都不中则自身即一个模块。
    学生名经 ``identity_map`` 归并到 canonical。

    ★ 5.0.2 新增「能力域」（``domains`` / ``domain_matrix`` / ``students[].domains``
      / ``modules_of_domain``）：模块（考点）数量随题库线性增长，一个班一学期
      就能到几十上百列，热力图横向无限变宽 —— 能力域按**题库科目**兜底分组
      （老师不用维护 kpoint_map 也能用），列数固定 ≤6，考点明细降为二级视图。
      原 ``modules`` / ``class_matrix`` / ``mastery`` 全部保留，后端零破坏。
    """
    now = int(time.time())
    mm = _module_map(db.q)

    # 每题出现的模块集合（去重）+ 该题所属科目（用于能力域分组）
    # 5.0.0：数据源换成「跨课长期表 + 当前活动表」，课中/课后口径一致
    rows = _rows(db, klass, since)
    qbank = _bank_qid_labels()
    qmods = {}
    qsubj = {}
    for r in rows:
        _stu, qid, _sc, _tt, _ts, subj, fitems, fops, _key, hint, _uh = r
        mods = _mods_of_items(db, mm, fitems, fops, subj, hint)
        # 题库全集：交过这道题即覆盖其全部断言考点（含满分题无错点的情况）
        for lab in qbank.get(qid, []):
            m = resolve_module(mm, lab, subj)
            if m:
                mods.add(m)
        qmods.setdefault(qid, set()).update(mods)
        if subj:
            qsubj[qid] = subj

    # 每人每题最后一次提交（按 ts 升序，后写覆盖）
    last = _last_by_q(rows)

    stu_mod = {}
    stu_dom = {}
    # 模块 → 能力域：按"含该模块的题"的科目投票决定（同一考点跨科目时取多数）
    mod_dom_vote = {}
    for (who, qid), r in last.items():
        rate = _clamp_rate(r[2], r[3])
        if rate is None:
            continue
        ts = r[4]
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
def student_report(db, klass, student, since=0):
    """学生个人纵向报告：模块掌握度 / 综合分（直接取 overview，单一来源）
    + 时间轴 + 顽固点 + 成长 + 建议。

    ``student`` 可接受 canonical 或 raw 名；内部经 ``identity_map`` 解析到 canonical。
    模块掌握度与 ``overall_now`` 直接取 ``overview`` 的结果（与班级矩阵同数）；
    时间轴按「每天/每堂课内每题最后一次提交」去重后平均，保留纵向趋势又不被
    反复练同一题拉偏。
    """
    now = int(time.time())
    mm = _module_map(db.q)
    canonical = _idmap(db.q).get((klass, student), student)

    ov = overview(db, klass, since)
    ov_stu = next((s for s in ov["students"] if s["student"] == canonical), None)
    mastery = (ov_stu or {}).get("mastery") or {}
    rows = [r for r in _rows(db, klass, since) if r[0] == canonical]
    last = _last_by_q(rows)
    qbank = _bank_qid_labels()

    # 顽固点证据（来自全部历史提交）与「最近一次仍错」的模块
    err_days = defaultdict(set)       # mod → {day}      （错点出现的天）
    err_lessons = defaultdict(set)    # mod → {lesson}   （错点出现的堂课）
    last_ts_mod = {}
    still_wrong = set()
    for (who, qid), r in last.items():
        subj = r[5]
        mods = _mods_of_items(db, mm, r[6], r[7], subj, r[9])
        for lab in qbank.get(qid, []):
            m = resolve_module(mm, lab, subj)
            if m:
                mods.add(m)
        for mod in mods:
            last_ts_mod[mod] = max(last_ts_mod.get(mod, 0), r[4] or 0)
        rate = _clamp_rate(r[2], r[3])
        if rate is not None and rate < 1.0:
            still_wrong.update(_mods_of_items(db, mm, r[6], r[7], subj, r[9]))
    for r in rows:
        day = _day_of(r[4], now)
        for mod in _mods_of_items(db, mm, r[6], r[7], r[5], r[9]):
            err_days[mod].add(day)
            err_lessons[mod].add(r[8])
            last_ts_mod[mod] = max(last_ts_mod.get(mod, 0), r[4] or 0)

    modules = []
    for mod, rate in mastery.items():
        ed = len(err_days.get(mod, ()))
        el = len(err_lessons.get(mod, ()))
        stubborn = (mod in still_wrong) and (ed >= 2 or el >= 2)
        modules.append({"module": mod, "rate": rate, "level": _level(rate),
                        "stubborn": stubborn, "err_days": ed, "err_lessons": el,
                        "last_ts": last_ts_mod.get(mod, 0)})
    modules.sort(key=lambda x: (x["level"] != "red", x["rate"]))

    # 时间轴（按天 / 按堂课）：同一天同一题多次提交只取当天最后一次再平均
    # （反复练同一题不重复计分，也不会把当天得分率拉偏；保留跨天/跨堂的纵向趋势）。
    day_q = {}     # (day, qid)  → (ts, rate)
    les_q = {}     # (lesson, qid) → (ts, rate)
    lesson_ts = {}  # lesson → 最早 ts
    for r in rows:
        rate = _clamp_rate(r[2], r[3])
        if rate is None:
            continue
        ts = r[4] or now
        day = _day_of(ts, now)
        for key, store in (((day, r[1]), day_q), ((r[8], r[1]), les_q)):
            prev = store.get(key)
            if prev is None or ts >= prev[0]:
                store[key] = (ts, rate)
        lk = r[8]
        lesson_ts[lk] = ts if lk not in lesson_ts else min(lesson_ts[lk], ts)

    tl_acc = defaultdict(lambda: [0.0, 0])
    for (day, _qid), (_ts, rate) in day_q.items():
        tl_acc[day][0] += rate
        tl_acc[day][1] += 1
    lesson_acc = defaultdict(lambda: [0.0, 0])
    for (lk, _qid), (_ts, rate) in les_q.items():
        lesson_acc[lk][0] += rate
        lesson_acc[lk][1] += 1

    tl = sorted(tl_acc.items())
    tl = [{"date": d, "rate": round(s / c, 3), "count": c} for d, (s, c) in tl]
    lesson_tl = [{"lesson": k, "rate": round(v[0] / v[1], 3), "count": v[1],
                  "ts": lesson_ts.get(k, 0)}
                 for k, v in sorted(lesson_acc.items(), key=lambda kv: lesson_ts.get(kv[0], 0))]

    # 成长：近 30 天 vs 更早（两侧各 >=2 个记录日才算）。overall_now 取 overview 的
    # 近因加权综合分（与矩阵同数），overall_before 取更早各记录日的日均得分率均值。
    cutoff = now - RECENT_WINDOW
    recent_day_rates, early_day_rates = [], []
    for d, (s, c) in tl_acc.items():
        ts = time.mktime(time.strptime(d, "%Y-%m-%d"))
        (recent_day_rates if ts >= cutoff else early_day_rates).append(s / c)
    overall_now = (ov_stu or {}).get("overall")
    overall_before = round(_mean(early_day_rates), 3) if early_day_rates else None
    if (overall_now is not None and overall_before is not None
            and len(recent_day_rates) >= GROWTH_MIN_DAYS
            and len(early_day_rates) >= GROWTH_MIN_DAYS):
        growth = round(overall_now - overall_before, 3)
    else:
        growth = None
    stubborn = [m["module"] for m in modules if m["stubborn"]]
    return {
        "student": canonical, "overall_now": overall_now,
        "overall_before": overall_before, "growth": growth,
        "recent_days": len(recent_day_rates), "earlier_days": len(early_day_rates),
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
        parts.append("「%s」最近一次仍错且跨多堂课复现，建议个性化补偿练习" % "、".join(stub[:3]))
    if growth is not None and growth >= GROWTH_MIN_DELTA:
        parts.append("近 30 天掌握度提升 %.0f 个百分点，保持节奏" % (growth * 100))
    if not parts:
        return "该生近期表现稳定，暂无显著薄弱点。"
    return "；".join(parts) + "。"


# ---------------------------------------------------------------- 帮扶分层
def laggards(db, klass, since=0):
    """帮扶名单：三色分层直接复用 ``overview`` 的学生分层（单一来源，两处数字不再打架）。

    说明信号（只用于排序与文案，不参与分层）：
      · ``stubborn_count`` 顽固点 = 模块「最近一次提交仍错」∩「跨 >=2 天或 >=2 堂课出现过错」；
      · ``recent_below`` 近 30 天低分题数（每题最新一次 rate<LOW_RATE，按题去重，不按提交次数）；
      · ``growth`` 近 30 天日均得分率 − 更早日均（各侧 >=2 个记录日才算），
        ``improving`` = growth >= GROWTH_MIN_DELTA（3pt）。
    """
    now = int(time.time())
    mm = _module_map(db.q)
    ov = overview(db, klass, since)
    rows = _rows(db, klass, since)

    stu = {}
    for r in rows:
        who = r[0]
        s = stu.setdefault(who, {"err_days": defaultdict(set),
                                 "err_lessons": defaultdict(set),
                                 "days": set(), "lessons": set()})
        day = _day_of(r[4], now)
        s["days"].add(day)
        s["lessons"].add(r[8])
        for mod in _mods_of_items(db, mm, r[6], r[7], r[5], r[9]):
            s["err_days"][mod].add(day)
            s["err_lessons"][mod].add(r[8])

    last = _last_by_q(rows)
    still = defaultdict(set)
    recent_below = defaultdict(int)
    for (who, qid), r in last.items():
        rate = _clamp_rate(r[2], r[3])
        if rate is None:
            continue
        ts = r[4] or now
        if rate < 1.0:
            still[who].update(_mods_of_items(db, mm, r[6], r[7], r[5], r[9]))
        if now - ts <= RECENT_WINDOW and rate < LOW_RATE:
            recent_below[who] += 1

    # 成长（近 30 天 vs 更早）：用「每天每题最后一次」的日均得分率比较——若用
    # 每题最新一次，重做过的题只会出现在最近一侧，更早一侧永远是空的。
    day_q = {}     # (who, day, qid) → (ts, rate)
    for r in rows:
        rate = _clamp_rate(r[2], r[3])
        if rate is None:
            continue
        ts = r[4] or now
        k = (r[0], _day_of(ts, now), r[1])
        p = day_q.get(k)
        if p is None or ts >= p[0]:
            day_q[k] = (ts, rate)
    day_acc = defaultdict(lambda: defaultdict(lambda: [0.0, 0]))
    for (who, day, _qid), (_ts, rate) in day_q.items():
        a = day_acc[who][day]
        a[0] += rate
        a[1] += 1
    recent_daily, early_daily = defaultdict(list), defaultdict(list)
    for who, dmap in day_acc.items():
        for day, (s, c) in dmap.items():
            ts = time.mktime(time.strptime(day, "%Y-%m-%d"))
            (recent_daily if ts >= now - RECENT_WINDOW else early_daily)[who].append(s / c)

    ov_by = {s["student"]: s for s in ov["students"]}
    result = []
    for who, s in stu.items():
        o = ov_by.get(who) or {}
        overall = o.get("overall")
        level = o.get("level") or _level(overall)
        stubborn = sum(
            1 for mod in still.get(who, ())
            if len(s["err_days"].get(mod, ())) >= 2 or len(s["err_lessons"].get(mod, ())) >= 2)
        rr = recent_daily.get(who) or []
        er = early_daily.get(who) or []
        growth = (round(_mean(rr) - _mean(er), 3)
                  if len(rr) >= GROWTH_MIN_DAYS and len(er) >= GROWTH_MIN_DAYS else None)
        improving = bool(growth is not None and growth >= GROWTH_MIN_DELTA)
        result.append({"student": who, "overall": overall, "level": level,
                       "stubborn_count": stubborn,
                       "recent_below": recent_below.get(who, 0),
                       "days": len(s["days"]), "lessons": len(s["lessons"]),
                       "growth": growth, "improving": improving})
    result.sort(key=lambda r: ({"red": 0, "amber": 1, "green": 2}[r["level"]],
                               -r["stubborn_count"],
                               r["overall"] if r["overall"] is not None else 1.0,
                               r["student"]))
    red = [r for r in result if r["level"] == "red"]
    amber = [r for r in result if r["level"] == "amber"]
    green = [r for r in result if r["level"] == "green"]
    return {"red": red, "amber": amber, "green": green,
            "summary": {"red": len(red), "amber": len(amber), "green": len(green)}}
# -*- coding: utf-8 -*-
"""课堂任务域：下发 / 进度 / 逐题上报 / 结算（5.9.0 从 features.py 拆出）。

硬原则（与原 features.py 一致，勿在搬移时改动）：
  · 所有写操作都在 ``_db._lock`` 内完成并显式 commit，失败由 db.py 的写守卫回滚。
  · 发奖/扣款统一走 pet_ledger 的 ``(kind, ref_id)`` 唯一索引，重复请求不重复入账。
  · 结算封口看 ``deadline_ts``：截止后上报的题不再计入本轮，结算按完成度折算。
"""
import json
import logging
import sqlite3
import time
import uuid

from src import pet_rules as _pet_rules
from src.pet_catalog import rarity_of

from ._feat_common import _DAY, _WEEK, _audience_ok, _i, _loads, _now, _s
from .pets import _ensure_wallet, _ledger, pet_wallet

log = logging.getLogger("xk.features.tasks")

__all__ = (
    "task_create", "task_list", "task_progress", "task_claim", "task_report",
    "task_end_class",
    "task_settle", "task_settle_due", "task_settle_take",
)

_TEMPLATES = ("correct_n", "streak", "accuracy", "question")

# ★ 6.2.2 混班练习：跨班任务用 klass='*' 存一行（不再一个班建一条）。
#   读取/结算侧统一用 "(klass=? OR klass='*')"：单班任务照旧，混班任务所有班都命中。
MIXED_KLASS = "*"


def _k_or_mixed(klass):
    """班级匹配片段：本班 + 混班练习('*')。返回 (sql, args)。"""
    return "(COALESCE(klass,'')=? OR COALESCE(klass,'')=?)", [_s(klass), MIXED_KLASS]


def _task_dict(r):
    tid = _s(r[1])
    return {
        "id": _i(r[0]), "taskId": tid, "klass": _s(r[2]),
        "template": _s(r[3]), "name": _s(r[4]), "target": _i(r[5]),
        "reward": {"points": _i(r[6]), "shards": _i(r[7]), "eggs": _i(r[8])},
        "rewardPoints": _i(r[6]), "rewardShards": _i(r[7]),
        "rewardEggs": _i(r[8]),
        "audience": _s(r[9]) or "all", "roundKey": _i(r[10]),
        "status": _s(r[11]) or "active", "active": _s(r[11]) == "active",
        "createdAt": _i(r[12]), "endedAt": _i(r[13]),
        "assignTs": float(r[14] or 0),
        # ★ 5.8.7 批次快照：结算发生在截止之后，那时 assign 可能已被换掉
        "qids": [int(x) for x in _s(r[15]).split(",") if x.strip().isdigit()],
        "baseId": _i(r[16]),
        "deadlineTs": float(r[17] or 0),
    }


_TASK_COLS = ("id,task_id,klass,template,name,target,reward_points,reward_shards,"
              "reward_eggs,audience,round_key,status,created_at,ended_at,assign_ts,"
              "qids,base_id,deadline_ts")


def _get_task(_db, task_id):
    return _db.q.execute(
        "SELECT " + _TASK_COLS + " FROM class_task WHERE task_id=?",
        (_s(task_id),)).fetchone()


# ------------------------------------------------------------------ 课堂任务
def task_create(_db, klass, template, name, target, reward_points=0,
                reward_shards=0, reward_eggs=0, audience="all", task_id="",
                assign_ts=0, qids=None, base_id=0, deadline_ts=0) -> dict:
    """创建任务；task_id 全局唯一（缺省自动生成 uuid）。

    ★ 5.7.0：``assign_ts`` 传下发批次时刻 → 任务绑定该批下发的题，
      判定只统计"这批题 + 下发之后交的卷"；0 表示独立任务（5.6.x 老行为）。
    ★ 5.8.7：``qids``/``base_id``/``deadline_ts`` 是批次快照。结算写在截止之后，
      那时 ``assign`` 表很可能已被下一轮下发覆盖，所以建任务当场把题号与水位线
      抄到任务行上，结算不依赖 assign 的当前值。
    """
    klass, tid = _s(klass), _s(task_id) or uuid.uuid4().hex
    template = _s(template)
    name = _s(name)
    target = _i(target, -1)
    if not klass or template not in _TEMPLATES or not name or target <= 0:
        return {"ok": False, "error": "BAD_CONFIG"}
    audience = _s(audience) or "all"
    if audience != "all":
        try:
            arr = json.loads(audience)
        except (TypeError, ValueError):
            return {"ok": False, "error": "BAD_CONFIG"}
        if not isinstance(arr, list) or any(not isinstance(x, str) for x in arr):
            return {"ok": False, "error": "BAD_CONFIG"}
        audience = json.dumps(arr, ensure_ascii=False)
    now = _now()
    _qids = ",".join(str(int(q)) for q in (qids or []) if str(q).strip().isdigit())
    try:
        with _db._lock:
            _db.con.execute(
                "INSERT INTO class_task(klass,task_id,template,name,target,"
                "reward_points,reward_shards,reward_eggs,audience,round_key,"
                "status,created_at,ended_at,assign_ts,qids,base_id,deadline_ts)"
                " VALUES(?,?,?,?,?,?,?,?,?,0,'active',?,0,?,?,?,?)",
                (klass, tid, template, name, target, _i(reward_points),
                 _i(reward_shards), _i(reward_eggs), audience, now,
                 float(assign_ts or 0), _qids, _i(base_id),
                 float(deadline_ts or 0)))
            _db.con.commit()
    except sqlite3.IntegrityError:
        return {"ok": False, "error": "DUPLICATE"}
    return {"ok": True, "taskId": tid, "task": _task_dict(_get_task(_db, tid))}


def task_list(_db, klass, active_only=True) -> dict:
    """教师端任务列表，按创建时间倒序。

    ★ 6.2.2：klass 空 = 不限班级（全部）；非空时也带出混班练习的跨班任务（'*'）。
    """
    w = "status='active'" if active_only else "1=1"
    args = []
    if _s(klass):
        w = "(COALESCE(klass,'')=? OR COALESCE(klass,'')=?) AND " + w
        args = [_s(klass), MIXED_KLASS]
    rows = _db.q.execute(
        "SELECT " + _TASK_COLS + " FROM class_task WHERE " + w +
        " ORDER BY created_at DESC, id DESC", tuple(args)).fetchall()
    return {"items": [_task_dict(r) for r in rows]}


def task_progress(_db, klass) -> dict:
    """本班所有学生的任务进度（含已完成/已领取标记）。"""
    if _s(klass):
        # 进度行永远记学生自己的班级（混班任务也一样），按班查就是本班的人
        rows = _db.q.execute(
            "SELECT p.task_id,p.klass,p.student,p.progress,p.claimed,p.achieved_at,"
            "t.status,t.template,t.target,t.name FROM class_task_progress p"
            " LEFT JOIN class_task t ON t.task_id=p.task_id"
            " WHERE p.klass=? ORDER BY p.task_id, p.student",
            (_s(klass),)).fetchall()
    else:
        rows = _db.q.execute(
            "SELECT p.task_id,p.klass,p.student,p.progress,p.claimed,p.achieved_at,"
            "t.status,t.template,t.target,t.name FROM class_task_progress p"
            " LEFT JOIN class_task t ON t.task_id=p.task_id"
            " ORDER BY p.task_id, p.student").fetchall()
    return {"items": [{
        "taskId": _s(r[0]), "klass": _s(r[1]), "student": _s(r[2]),
        "name": _s(r[2]), "progress": _i(r[3]), "claimed": bool(_i(r[4])),
        "done": _i(r[5]) > 0, "achievedAt": _i(r[5]),
        "status": _s(r[6]) or "active", "template": _s(r[7]),
        "target": _i(r[8]), "taskName": _s(r[9]),
    } for r in rows]}


def _full_stats(_db, klass, student, since, qids=None, base_id=None, conn=None,
                until=None):
    """since 之后该生全对题数（按 qid 去重）与样本数。

    ★ 5.7.0 任务绑定下发后：额外限定
      - ``qids``：只算这批下发的题；
      - ``base_id``：只算下发之后交的卷（reports.id > base_id）。
      用 base_id 而不是仅靠 ts，因为学生端 ts 只有整秒精度，同一秒连发两轮
      时分不开（assign_set 里也是这么解决的）。
    ★ ``conn``：任务引擎在收成绩的同一把写锁内调用时**必须传写连接**。
      只读连接 q 在 WAL 下会持有旧快照，读不到刚入库的成绩，
      表现为"交卷了进度还是 0"。
    """
    cx = conn if conn is not None else _db.q
    where = ["klass=?", "student=?", "ts>=?", "COALESCE(demo,0)=0"]
    args = [_s(klass), _s(student), int(since)]
    if until:                      # ★ 5.8.9 截止封口：晚交的卷不计入本轮
        where.append("ts<=?")
        args.append(int(until))
    if base_id:
        where.append("id>?")
        args.append(int(base_id))
    if qids:
        ids = [int(q) for q in qids]
        where.append("qid IN (%s)" % ",".join("?" * len(ids)))
        args.extend(ids)
    row = cx.execute(
        "SELECT COUNT(DISTINCT CASE WHEN COALESCE(score,0)>=COALESCE(total,0)"
        " AND COALESCE(total,0)>0 THEN qid END), COUNT(*)"
        " FROM reports WHERE " + " AND ".join(where), tuple(args)).fetchone()
    return (_i(row[0]) if row else 0, _i(row[1]) if row else 0)


def _streak(_db, klass, student, since, qids=None, base_id=None, conn=None):
    """since 之后"连续全对"的最长连击（错一次归零，按时间正序）。"""
    cx = conn if conn is not None else _db.q
    where = ["klass=?", "student=?", "ts>=?", "COALESCE(demo,0)=0"]
    args = [_s(klass), _s(student), int(since)]
    if base_id:
        where.append("id>?")
        args.append(int(base_id))
    if qids:
        ids = [int(q) for q in qids]
        where.append("qid IN (%s)" % ",".join("?" * len(ids)))
        args.extend(ids)
    rows = cx.execute(
        "SELECT qid, score, total FROM reports WHERE " + " AND ".join(where) +
        " ORDER BY ts ASC, id ASC", tuple(args)).fetchall()
    best = cur = 0
    seen = set()
    for qid, score, total in rows:
        q = _s(qid)
        if q in seen:      # 同一题重复交卷不重复计连击
            continue
        seen.add(q)
        full = _i(total) > 0 and _i(score) >= _i(total)
        cur = cur + 1 if full else 0
        best = max(best, cur)
    return best


def _assign_batch(_db, conn=None):
    """当前下发批次 ``{ts, ids, base_id}``；没下发或没题时返回 None。

    ★ 复用 assign 表的 base_id（下发那一刻 reports 最大 id）作为水位线，
      比只用 ts 精确：学生端 ts 只有整秒精度，同秒连发两轮分不开。
    """
    cx = conn if conn is not None else _db.q
    try:
        r = cx.execute(
            "SELECT ts, qids, COALESCE(base_id,0) FROM assign WHERE id=1"
        ).fetchone()
    except Exception:  # noqa: BLE001
        return None
    if not r:
        return None
    ids = [int(x) for x in (r[1] or "").split(",") if str(x).strip().isdigit()]
    if not ids:
        return None
    return {"ts": float(r[0] or 0), "ids": ids, "base_id": _i(r[2])}


def task_report(_db, klass, student, qid, is_full=False, streak=0,
                accuracy=0) -> dict:
    """内核交卷回调：更新本班全部适用任务的进度，内部判定达成。"""
    student = _s(student)
    if not student:
        return {"ok": False, "error": "EMPTY"}
    now = _now()
    achieved = []
    with _db._lock:
        rows = _db.q.execute(
            "SELECT task_id,template,target,audience,created_at,"
            " COALESCE(assign_ts,0) FROM class_task"
            " WHERE " + _k_or_mixed(klass)[0] + " AND status='active'",
            tuple(_k_or_mixed(klass)[1])).fetchall()
        # ★ 5.7.0：绑定下发的任务只统计"这批题 + 下发之后交的卷"。
        #   没有绑定（assign_ts=0）的独立任务仍按整堂课统计（5.6.x 行为）。
        batch = _assign_batch(_db, _db.con)
        for r in rows:
            tid, tpl, target, audience, created, ats = (
                _s(r[0]), _s(r[1]), _i(r[2]), _s(r[3]), _i(r[4]), float(r[5] or 0))
            if not _audience_ok(audience, student):
                continue
            qids = base_id = None
            if ats:
                # 只认"属于这条任务的下发批次"：批次没了或换了就不再计入。
                # ★ 必须精确比对（1e-6）：曾用 0.5 秒容差，老师在同一秒内
                #   改题重发时两批被当成同一批，旧任务吃到新批次的成绩。
                if not batch or abs(float(batch["ts"]) - ats) > 1e-6:
                    continue
                qids, base_id = batch["ids"], batch["base_id"]
            old = _db.q.execute(
                "SELECT progress,achieved_at FROM class_task_progress"
                " WHERE task_id=? AND klass=? AND student=?",
                (tid, _s(klass), student)).fetchone()
            old_progress = _i(old[0]) if old else 0
            achieved_at = _i(old[1]) if old else 0
            progress, hit = old_progress, False
            full, samples = _full_stats(_db, klass, student, created,
                                        qids, base_id, conn=_db.con)
            if tpl == "correct_n":
                if samples:
                    progress, hit = full, full >= target
                elif qids is not None:
                    # ★ 5.7.0 绑定批次：权威统计为空 = 这批题还没交够，
                    #   不能按"本次提交次数"兜底累加（否则交非下发题也会涨进度）
                    progress, hit = old_progress, False
                else:
                    # 无绑定的独立任务（5.6.x 老行为）：按本次提交累加
                    progress = old_progress + (1 if bool(is_full) else 0)
                    hit = progress >= target
            elif tpl == "streak":
                st = _streak(_db, klass, student, created, qids, base_id,
                             conn=_db.con)
                # 绑定批次时不信任外部 streak（那只是直调调用方的自报）
                if qids is None and not samples and _i(streak) > 0:
                    st = max(old_progress, _i(streak))
                progress = max(old_progress, st)
                hit = progress >= target
            elif tpl == "accuracy":
                acc = _i(accuracy)
                progress = acc
                hit = samples >= 3 and acc >= target
            elif tpl == "question":
                # 绑定的批次里没下这道题 → 这道题的达标任务不成立
                if qids and _i(target) not in qids:
                    continue
                if _s(qid) == _s(target) and bool(is_full):
                    progress = max(old_progress, 1)
                hit = progress >= 1
            else:
                continue
            if hit and not achieved_at:
                achieved_at = now
                achieved.append(tid)
            if old:
                _db.con.execute(
                    "UPDATE class_task_progress SET progress=?,achieved_at=?"
                    " WHERE task_id=? AND klass=? AND student=?",
                    (progress, achieved_at, tid, _s(klass), student))
            else:
                _db.con.execute(
                    "INSERT OR IGNORE INTO class_task_progress"
                    "(task_id,klass,student,progress,claimed,achieved_at)"
                    " VALUES(?,?,?,?,0,?)",
                    (tid, _s(klass), student, progress, achieved_at))
        _db.con.commit()
    # ★ 5.8.7：达成即结算 —— 学生不用再去宠物面板点「领取」，
    #   星在这里直接进钱包，播报留给下一轮轮询取走（离线也能补）。
    for tid in achieved:
        t = _get_task(_db, tid)
        if not t:
            continue
        try:
            _settle_locked(_db, t, _s(klass), student, "complete", now, _db.con)
            _db.con.commit()
        except Exception:      # noqa: BLE001  结算失败不能影响收卷
            pass
    return {"ok": True, "achieved": achieved}


def _task_ratio(tpl, target, full, progress, achieved_at):
    """把任务换算成「已完成题数 / 本轮题数」，结算只靠这两个数。

    ★ 5.8.7：新模型只有一种（``correct_n``：本轮 T 题，全对 k 题）。
      老模板（正确率 / 连击 / 指定题）仍可能存在于老库，按同样口径折算，
      避免存量任务在截止结算时炸掉。
    """
    target = max(1, _i(target))
    if tpl in ("accuracy", "streak"):
        return min(target, _i(progress)), target
    if tpl == "question":
        return (1 if _i(achieved_at) else 0), 1
    return min(target, _i(full)), target


def _settle_locked(_db, t, klass, student, reason, now, conn=None):
    """写锁内结算一条任务；已结算过返回 None。

    ★ 5.8.7 规则：总星数 S 写在 ``reward_points``，本轮题数 T 写在 ``target``。
      全对完成 → 拿满 S；否则 ``floor(S × 完成题数 / T)``（全对必给全额）。
      幂等靠 ledger 唯一键 ``task:<tid>:<klass>:<student>`` —— 与 5.6/5.8.4 的
      ``task_claim``、下课结算同一个键，升级后老账不会被重复发一次。
    """
    tid = _s(t[1])
    tpl, target, S = _s(t[3]), _i(t[5]), _i(t[6])
    aud, created = _s(t[9]), _i(t[12])
    deadline = _i(t[17])
    if not _audience_ok(aud, student):
        return None
    cx = conn if conn is not None else _db.con
    old = cx.execute(
        "SELECT progress,claimed,achieved_at FROM class_task_progress"
        " WHERE task_id=? AND klass=? AND student=?",
        (tid, klass, student)).fetchone()
    if old and _i(old[1]) == 1:
        return None
    prog = _i(old[0]) if old else 0
    ach = _i(old[2]) if old else 0
    # 批次快照优先；老任务没有快照时退回"当前批次且 assign_ts 对得上"
    qids = [int(x) for x in _s(t[15]).split(",") if x.strip().isdigit()]
    base_id = _i(t[16])
    if not qids:
        ats = float(t[14] or 0)
        batch = _assign_batch(_db, cx)
        if ats and batch and abs(float(batch["ts"]) - ats) <= 1e-6:
            qids, base_id = batch["ids"], batch["base_id"]
        else:
            qids, base_id = [], 0
    full, _samples = _full_stats(_db, klass, student, created,
                                qids or None, base_id or None, conn=cx,
                                until=deadline or None)
    done, total = _task_ratio(tpl, target, full, prog, ach)
    if ach and done < total and not (deadline and ach > deadline):
        # 已达成的记录优先：达成那一刻就代表"本轮做完"。
        # 老库/人工铺底只有 achieved_at 没有 reports 明细，按比例算会发成 0 星。
        # ★ 5.8.9：但"达成"发生在截止之后就作数不得 —— 那是限时之外的完成。
        done = total
    all_done = done >= total
    stars = S if all_done else (S * done // total if S > 0 else 0)
    paid = 0
    ref = "task:%s:%s:%s" % (tid, klass, student)
    if stars > 0:
        _ensure_wallet(_db, klass, student)
        try:
            _ledger(_db, klass, student, "task_settle", dpts=stars, ref_id=ref,
                    detail={"taskId": tid, "reason": reason,
                            "done": done, "total": total},
                    operator="system")
            cx.execute(
                "UPDATE pet_wallet SET points=points+?,updated_at=?"
                " WHERE klass=? AND student=?",
                (stars, now, klass, student))
            paid = stars
        except sqlite3.IntegrityError:
            paid = 0      # 老账已发过（并发/重复结算），静默
    cx.execute(
        "INSERT INTO class_task_progress(task_id,klass,student,progress,"
        "claimed,achieved_at) VALUES(?,?,?,?,1,?)"
        " ON CONFLICT(task_id,klass,student) DO UPDATE SET"
        " progress=excluded.progress, claimed=1,"
        " achieved_at=CASE WHEN class_task_progress.achieved_at>0"
        " THEN class_task_progress.achieved_at ELSE excluded.achieved_at END",
        (tid, klass, student, max(prog, done), now if all_done else 0))
    cx.execute(
        "INSERT INTO task_settle_notice(task_id,klass,student,stars,done,total,"
        "all_done,reason,seen,created_at) VALUES(?,?,?,?,?,?,?,?,0,?)",
        (tid, klass, student, paid, done, total, 1 if all_done else 0,
         _s(reason), now))
    return {"taskId": tid, "stars": paid, "done": done, "total": total,
            "allDone": all_done, "reason": _s(reason)}


def task_settle(_db, klass, student, task_id=None, reason="complete") -> dict:
    """结算本轮任务（5.8.7）。``reason``：complete/deadline/endclass/manual。

    一次可结算全部 active 任务（``task_id`` 为空）或指定一条；已结算的跳过。
    返回 ``{"ok", "settled": [...], "wallet"}``，结算结果同时写播报表。
    """
    klass, student = _s(klass), _s(student)
    if not klass or not student:
        return {"ok": False, "error": "EMPTY"}
    now = _now()
    out = []
    with _db._lock:
        if _s(task_id):
            rows = [_get_task(_db, task_id)]
        else:
            rows = _db.q.execute(
                "SELECT " + _TASK_COLS + " FROM class_task"
                " WHERE " + _k_or_mixed(klass)[0] + " AND status='active'",
                tuple(_k_or_mixed(klass)[1])).fetchall()
        for t in rows:
            if not t or _s(t[2]) not in (klass, MIXED_KLASS):
                continue
            r = _settle_locked(_db, t, klass, student, reason, now, _db.con)
            if r:
                out.append(r)
        _db.con.commit()
    return {"ok": True, "settled": out, "wallet": pet_wallet(_db, klass, student)}


def task_settle_due(_db, klass, student) -> list:
    """限时到点的兜底结算：只碰"已过截止时间且还没结算"的任务。

    每轮轮询都会调一次，所以先做一次极便宜的检查（本班有没有过期未结算任务），
    没有就直接返回，不产生写事务。
    """
    klass, student = _s(klass), _s(student)
    if not klass or not student:
        return []
    now = _now()
    try:
        rows = _db.q.execute(
            "SELECT 1 FROM class_task WHERE " + _k_or_mixed(klass)[0] + " AND status='active'"
            " AND COALESCE(deadline_ts,0)>0 AND deadline_ts<=? LIMIT 1",
            tuple(_k_or_mixed(klass)[1]) + (now,)).fetchone()
    except Exception:      # noqa: BLE001  老库没这列也不能挡住轮询
        return []
    if not rows:
        return []
    return task_settle(_db, klass, student, None, "deadline").get("settled") or []


def task_settle_take(_db, klass, student, limit=5) -> list:
    """取走该生未播报的结算通知（取一次即置 seen=1，断线重连不重复弹）。"""
    klass, student = _s(klass), _s(student)
    if not klass or not student:
        return []
    out = []
    with _db._lock:
        rows = _db.q.execute(
            "SELECT id,task_id,stars,done,total,all_done,reason"
            " FROM task_settle_notice WHERE klass=? AND student=? AND seen=0"
            " ORDER BY id ASC LIMIT ?", (klass, student, max(1, _i(limit, 5)))
        ).fetchall()
        for r in rows:
            out.append({"id": _i(r[0]), "taskId": _s(r[1]), "stars": _i(r[2]),
                        "done": _i(r[3]), "total": _i(r[4]),
                        "allDone": bool(_i(r[5])), "reason": _s(r[6])})
            _db.con.execute("UPDATE task_settle_notice SET seen=1 WHERE id=?",
                            (_i(r[0]),))
        _db.con.commit()
    return out


def task_claim(_db, klass, student, task_id) -> dict:
    """兼容旧调用：等价于"手动结算这一条"（学生端已无领取按钮）。

    ★ 5.8.7：手动结算**必须先达成**，否则拒绝 —— 否则一次误调用就会把任务
      标成已结算（0 星），学生真做完时反而拿不到，等于把奖励吞了。
    """
    tid = _s(task_id)
    if not _s(student) or not tid:
        return {"ok": False, "error": "EMPTY"}
    row = _db.q.execute(
        "SELECT achieved_at FROM class_task_progress"
        " WHERE task_id=? AND klass=? AND student=?",
        (tid, _s(klass), _s(student))).fetchone()
    if not row or _i(row[0]) == 0:
        return {"ok": False, "error": "NOT_ACHIEVED"}
    res = task_settle(_db, klass, student, tid, "manual")
    if not res.get("ok"):
        return res
    items = res.get("settled") or []
    return {"ok": True, "duplicate": not items,
            "reward": {"points": items[0]["stars"] if items else 0,
                       "shards": 0, "eggs": 0},
            "wallet": res.get("wallet")}


def task_end_class(_db, klass) -> dict:
    """下课：把还没结算的学生逐个结算掉，再结束全部 active 任务并清零轮次。

    ★ 5.8.4 修复（S14）：以前只把 status 置 ended，而 ``task_claim`` 只认
      active —— 达成了却没点「领取」的学生，奖励下课即作废。
    ★ 5.8.7：不再有「领取」动作，结算按完成比例自动发；下课只兜底
      「截止时间没到就先下课」的那批人，口径与截止结算完全一致。
      没交过任何答卷的学生（没有 progress 行）不结算、不播报。
    """
    now = _now()
    settled = []
    with _db._lock:
        tasks = _db.q.execute(
            "SELECT " + _TASK_COLS + " FROM class_task"
            " WHERE " + _k_or_mixed(klass)[0] + " AND status='active'",
            tuple(_k_or_mixed(klass)[1])).fetchall()
        ids = [_s(t[1]) for t in tasks]
        for t in tasks:
            tid = _s(t[1])
            # ★ 6.2.2：进度行记的是学生自己的班级（混班任务也一样），
            #   所以这里不能再按任务班级过滤 —— 取回每个人自己的班级去结算。
            rows = _db.q.execute(
                "SELECT student, klass FROM class_task_progress WHERE task_id=?"
                " AND claimed=0", (tid,)).fetchall()
            for (stu, pklass) in rows:
                stu = _s(stu)
                who_k = _s(pklass) or _s(klass)
                if not stu:
                    continue
                r = _settle_locked(_db, t, who_k, stu, "endclass", now,
                                   _db.con)
                if r:
                    settled.append(dict(r, student=stu))
        _db.con.execute(
            "UPDATE class_task SET status='ended',ended_at=?,round_key=0"
            " WHERE " + _k_or_mixed(klass)[0] + " AND status='active'",
            (now,) + tuple(_k_or_mixed(klass)[1]))
        _db.con.commit()
    return {"ok": True, "ended": ids, "settled": settled}

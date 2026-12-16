# -*- coding: utf-8 -*-
"""5.6.0 新功能数据域：课堂任务 / 碎片商店 / 宠物羁绊。

硬原则：
  · 所有写操作都在 ``_db._lock`` 内完成并显式 commit，失败由 db.py 的写守卫回滚。
  · 发奖/扣款统一走 pet_ledger 的 ``(kind, ref_id)`` 唯一索引，重复请求不重复入账。
  · 教师配置只接受已知字段与合法取值，坏配置返回 ``{"ok":False,"error":"BAD_CONFIG"}``。
"""
import json
import logging
import re
import sqlite3
import time
import uuid

from src.pet_catalog import rarity_of

from .pets import _ensure_wallet, _ledger, pet_draw_free, pet_wallet

log = logging.getLogger("xk.features")

__all__ = (
    "task_create", "task_list", "task_progress", "task_claim", "task_report",
    "task_end_class",
    # ★ 5.8.7 任务结算（完成/截止/下课三处共用一套口径）
    "task_settle", "task_settle_due", "task_settle_take",
    "shop_list", "shop_set", "shop_buy", "shop_pending", "shop_use",
    "bond_list", "bond_set", "bond_effective",
    "seed_defaults",
)

_TEMPLATES = ("correct_n", "streak", "accuracy", "question")
_KINDS = ("draw_ticket", "stars", "egg", "pet")
_LIMIT_RE = re.compile(r"^(\d+)/(day|week|user)$")
_DAY = 86400
_WEEK = 7 * 86400


def _now():
    return int(time.time())


def _s(v):
    return str(v if v is not None else "").strip()


def _i(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return int(default)


def _loads(raw, fallback):
    try:
        obj = json.loads(raw or "{}")
        return obj if isinstance(obj, dict) else dict(fallback)
    except (TypeError, ValueError):
        return dict(fallback)


def _audience_ok(audience, student):
    """audience='all' 或 JSON 数组字符串；数组空 = 无人。"""
    if audience == "all":
        return True
    try:
        arr = json.loads(audience or "[]")
    except (TypeError, ValueError):
        return False
    return isinstance(arr, list) and student in [_s(x) for x in arr]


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
    """教师端任务列表，按创建时间倒序。"""
    where = "klass=?" + (" AND status='active'" if active_only else "")
    rows = _db.q.execute(
        "SELECT " + _TASK_COLS + " FROM class_task WHERE " + where +
        " ORDER BY created_at DESC, id DESC", (_s(klass),)).fetchall()
    return {"items": [_task_dict(r) for r in rows]}


def task_progress(_db, klass) -> dict:
    """本班所有学生的任务进度（含已完成/已领取标记）。"""
    rows = _db.q.execute(
        "SELECT p.task_id,p.klass,p.student,p.progress,p.claimed,p.achieved_at,"
        "t.status,t.template,t.target,t.name FROM class_task_progress p"
        " LEFT JOIN class_task t ON t.task_id=p.task_id"
        " WHERE p.klass=? ORDER BY p.task_id, p.student", (_s(klass),)).fetchall()
    return {"items": [{
        "taskId": _s(r[0]), "klass": _s(r[1]), "student": _s(r[2]),
        "name": _s(r[2]), "progress": _i(r[3]), "claimed": bool(_i(r[4])),
        "done": _i(r[5]) > 0, "achievedAt": _i(r[5]),
        "status": _s(r[6]) or "active", "template": _s(r[7]),
        "target": _i(r[8]), "taskName": _s(r[9]),
    } for r in rows]}


def _full_stats(_db, klass, student, since, qids=None, base_id=None, conn=None):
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
            " WHERE klass=? AND status='active'", (_s(klass),)).fetchall()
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
                                qids or None, base_id or None, conn=cx)
    done, total = _task_ratio(tpl, target, full, prog, ach)
    if ach and done < total:
        # 已达成的记录优先：达成那一刻就代表"本轮做完"。
        # 老库/人工铺底只有 achieved_at 没有 reports 明细，按比例算会发成 0 星。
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
                " WHERE klass=? AND status='active'", (klass,)).fetchall()
        for t in rows:
            if not t or _s(t[2]) != klass:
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
            "SELECT 1 FROM class_task WHERE klass=? AND status='active'"
            " AND COALESCE(deadline_ts,0)>0 AND deadline_ts<=? LIMIT 1",
            (klass, now)).fetchone()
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
            " WHERE klass=? AND status='active'", (_s(klass),)).fetchall()
        ids = [_s(t[1]) for t in tasks]
        for t in tasks:
            tid = _s(t[1])
            rows = _db.q.execute(
                "SELECT student FROM class_task_progress WHERE task_id=?"
                " AND klass=? AND claimed=0", (tid, _s(klass))).fetchall()
            for (stu,) in rows:
                stu = _s(stu)
                if not stu:
                    continue
                r = _settle_locked(_db, t, _s(klass), stu, "endclass", now,
                                   _db.con)
                if r:
                    settled.append(dict(r, student=stu))
        _db.con.execute(
            "UPDATE class_task SET status='ended',ended_at=?,round_key=0"
            " WHERE klass=? AND status='active'", (now, _s(klass)))
        _db.con.commit()
    return {"ok": True, "ended": ids, "settled": settled}


# ------------------------------------------------------------------ 碎片商店
_KIND_DESC = {
    "draw_ticket": "使用后当场抽一次盲盒（出蛋或补碎片）",
    "stars": "使用后立刻加星（积分）",
    "egg": "使用后立刻获得宠物蛋，去「抽奖」页开蛋",
    "pet": "使用后宠物直接进入图鉴",
}


def _shop_dict(r):
    payload = _loads(r[8], {})
    kind = _s(r[3])
    desc = _KIND_DESC.get(kind, "使用后按商品配置发放")
    if kind == "stars":
        desc = "使用后立刻 +%d 星（积分）" % max(0, _i(payload.get("points"), 1))
    elif kind == "egg":
        desc = "使用后立刻获得 %d 枚宠物蛋" % max(0, _i(payload.get("count"), 1))
    elif kind == "draw_ticket":
        desc = "使用后当场抽 %d 次盲盒（出蛋或补碎片）" % max(0, _i(payload.get("count"), 1))
    return {
        "id": _i(r[0]), "sku": _s(r[1]), "name": _s(r[2]), "kind": kind,
        "priceShards": _i(r[4]), "price_shards": _i(r[4]),
        "limitPer": _s(r[5]), "limit_per": _s(r[5]),
        "stock": _i(r[6]), "enabled": _i(r[7]) == 1,
        "payload": payload, "desc": desc,
    }


_SHOP_COLS = ("id,sku,name,kind,price_shards,limit_per,stock,enabled,payload")


def _purchase_counts(_db, klass, student, now=None):
    """算 remaining 用的两套计数：各 SKU 总销量 + 该学生在各窗口内的已购数。"""
    now = int(now or time.time())
    sold = {_s(r[0]): _i(r[1]) for r in _db.q.execute(
        "SELECT sku,COUNT(*) FROM shop_purchase GROUP BY sku").fetchall()}
    mine = {"day": {}, "week": {}, "user": {}}
    if student:
        for unit, since in (("day", now - _DAY), ("week", now - _WEEK),
                            ("user", 0)):
            sql = ("SELECT sku,COUNT(*) FROM shop_purchase"
                   " WHERE klass=? AND student=?")
            args = [_s(klass), student]
            if since:
                sql += " AND created_at>=?"
                args.append(since)
            for sku, n in _db.q.execute(sql + " GROUP BY sku", args).fetchall():
                mine[unit][_s(sku)] = _i(n)
    return sold, mine


def _remaining_of(item, sold, mine):
    """该学生还能兑几次：限购与库存取小；``None`` = 不限。"""
    left = None
    m = _LIMIT_RE.match(_s(item.get("limitPer")))
    if m:
        n, unit = _i(m.group(1)), m.group(2)
        used = (mine.get(unit) or {}).get(_s(item.get("sku")), 0)
        left = max(0, n - used)
    stock = _i(item.get("stock"))
    if stock >= 0:
        s_left = max(0, stock - _i(sold.get(_s(item.get("sku")))))
        left = s_left if left is None else min(left, s_left)
    return left


def shop_list(_db, enabled_only=True, klass="", student="") -> dict:
    """商品列表；带 ``klass/student`` 时每件附 ``remaining``（还能兑几次）。

    ★ 5.8.4 修复（S10）：以前后端不下发剩余次数，限购用完了按钮照样能点，
      点下去只得到一句"教师端暂时不可用：LIMIT"。现在剩余次数随列表下发，
      前端据此置灰，接口错误码也有对应中文。
    """
    where = "enabled=1" if enabled_only else "1=1"
    rows = _db.q.execute(
        "SELECT " + _SHOP_COLS + " FROM shop_item WHERE " + where +
        " ORDER BY id ASC").fetchall()
    items = [_shop_dict(r) for r in rows]
    if student:
        sold, mine = _purchase_counts(_db, klass, student)
        for it in items:
            it["remaining"] = _remaining_of(it, sold, mine)
    return {"items": items}


def shop_set(_db, items) -> dict:
    """教师端批量上架/更新；只接受已知字段。"""
    if not isinstance(items, list):
        return {"ok": False, "error": "BAD_CONFIG"}
    clean = []
    seen = set()
    for raw in items:
        if not isinstance(raw, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        sku = _s(raw.get("sku") or raw.get("SKU"))
        name = _s(raw.get("name"))
        kind = _s(raw.get("kind"))
        price = _i(raw.get("priceShards", raw.get("price_shards")), -1)
        limit_per = _s(raw.get("limitPer", raw.get("limit_per")) or "")
        payload = raw.get("payload") or {}
        if not isinstance(payload, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        if (not sku or not name or kind not in _KINDS or price < 0
                or sku in seen):
            return {"ok": False, "error": "BAD_CONFIG"}
        if limit_per and not _LIMIT_RE.match(limit_per) and limit_per != "1/user":
            return {"ok": False, "error": "BAD_CONFIG"}
        seen.add(sku)
        clean.append((sku, name, kind, price, limit_per,
                      _i(raw.get("stock"), -1),
                      1 if raw.get("enabled", 1) else 0,
                      payload))
    with _db._lock:
        # ★ 5.6.0 修复：整表保存语义 —— 先删掉不在本次列表里的旧商品。
        #   原来只 upsert（ON CONFLICT DO UPDATE），老师删掉一件再保存时
        #   旧行仍留在库里，界面上"删了却还在"。shop_purchase 是独立流水，不受影响。
        keep = [c[0] for c in clean]
        if keep:
            _db.con.execute(
                "DELETE FROM shop_item WHERE sku NOT IN (%s)"
                % ",".join("?" * len(keep)), keep)
        else:
            _db.con.execute("DELETE FROM shop_item")
        for sku, name, kind, price, limit_per, stock, enabled, payload in clean:
            _db.con.execute(
                "INSERT INTO shop_item(sku,name,kind,price_shards,limit_per,"
                "stock,enabled,payload) VALUES(?,?,?,?,?,?,?,?)"
                " ON CONFLICT(sku) DO UPDATE SET name=excluded.name,"
                " kind=excluded.kind, price_shards=excluded.price_shards,"
                " limit_per=excluded.limit_per, stock=excluded.stock,"
                " enabled=excluded.enabled, payload=excluded.payload",
                (sku, name, kind, price, limit_per, stock, enabled,
                 json.dumps(payload, ensure_ascii=False)))
        _db.con.commit()
    return {"ok": True, "count": len(clean), "items": shop_list(_db, False)["items"]}


def _granted_of(item, klass="", student=""):
    """按商品配置算出一次兑换"使用时应发什么"；pet 需查重，失败抛错由调用方处理。

    ★ 5.8.4：``draw_ticket`` 不再发 ``drawCount``（那是累计抽奖次数统计，没人消费），
      改为 ``draws=1`` —— 由 ``shop_use`` 当场兑现一次免费抽奖。
    """
    payload = item.get("payload") or {}
    kind = item.get("kind") or ""
    granted = {"points": 0, "shards": 0, "eggs": 0, "draws": 0, "petId": ""}
    if kind == "draw_ticket":
        granted["draws"] = max(0, _i(payload.get("count"), 1))
    elif kind == "stars":
        granted["points"] = max(0, _i(payload.get("points"), 1))
    elif kind == "egg":
        granted["eggs"] = max(0, _i(payload.get("count"), 1))
    elif kind == "pet":
        pid = _s(payload.get("petId") or payload.get("pet_id"))
        if not pid:
            return None, "BAD_CONFIG"
        granted["petId"] = pid
    else:
        return None, "BAD_CONFIG"
    return granted, ""


def _grant_to_wallet(_db, klass, student, granted, detail, ref):
    """把一份已算好的奖励真正落到钱包 + 宠物图鉴 + 流水。

    ★ 5.8.4：补 ``_ensure_wallet`` —— 原来只 UPDATE，钱包行不存在时影响 0 行，
      接口照样返回 ``ok``，奖励静默丢失（学生看到"已到账"但什么都没加）。
    """
    now = _now()
    _ensure_wallet(_db, klass, student)
    _db.con.execute(
        "UPDATE pet_wallet SET shards=shards+?,points=points+?,eggs=eggs+?,"
        "updated_at=? WHERE klass=? AND student=?",
        (granted.get("shards", 0), granted.get("points", 0),
         granted.get("eggs", 0), now, _s(klass), student))
    pid = granted.get("petId") or ""
    if pid:
        _db.con.execute(
            "INSERT INTO pet_owned(klass,student,pet_id,level,attr_int,"
            "attr_sta,attr_agi,source,obtained_at) VALUES(?,?,?,1,1,1,1,"
            "'shop',?)", (_s(klass), student, pid, now))
    _ledger(_db, klass, student, detail.get("kind", "shop_use"),
            dpts=granted.get("points", 0), dshards=granted.get("shards", 0),
            deggs=granted.get("eggs", 0), ref_id=ref,
            detail=detail, operator="system")


def shop_buy(_db, klass, student, sku, ref="") -> dict:
    """学生兑换：校验库存/限购/余额后**只扣碎片并生成待用兑换**，不直接发货。

    ★ 5.8.1：以前这里扣碎片的同时就把星/蛋发到账，学生只看到碎片变少、
       没看到东西进账，反馈像"吞了碎片"。现在拆成两步：兑换进「我的兑换」，
       学生自己点「使用」才到账（shop_use），因果链全程可见。
       限购/库存仍按 purchase 流水统计，兑换即占名额。
    """
    student, sku = _s(student), _s(sku)
    if not student or not sku:
        return {"ok": False, "error": "EMPTY"}
    now = _now()
    # ★ 5.8.4 修复（S9）：带 reqId 的兑换幂等，超时重试不会扣两次碎片
    ref = "shopbuy:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        if _db.q.execute("SELECT 1 FROM pet_ledger WHERE kind='shop_buy'"
                         " AND ref_id=?", (ref,)).fetchone():
            return {"ok": True, "duplicate": True, "sku": sku,
                    "message": "这笔兑换已经进「我的兑换」了，去点使用即可",
                    "wallet": pet_wallet(_db, klass, student)}
        row = _db.q.execute(
            "SELECT " + _SHOP_COLS + " FROM shop_item WHERE sku=?",
            (sku,)).fetchone()
        if not row or _i(row[7]) != 1:
            return {"ok": False, "error": "NOT_FOUND"}
        item = _shop_dict(row)
        stock = _i(row[6])
        sold = _i(_db.q.execute(
            "SELECT COUNT(*) FROM shop_purchase WHERE sku=?", (sku,)).fetchone()[0])
        if stock >= 0 and sold >= stock:
            return {"ok": False, "error": "NO_STOCK"}
        limit_per = _s(row[5])
        if limit_per:
            m = _LIMIT_RE.match(limit_per)
            if m:
                n = _i(m.group(1))
                unit = m.group(2)
                args = [sku, _s(klass), student]
                sql = ("SELECT COUNT(*) FROM shop_purchase WHERE sku=?"
                       " AND klass=? AND student=?")
                if unit != "user":
                    sql += " AND created_at>=?"
                    args.append(now - (_DAY if unit == "day" else _WEEK))
                used = _i(_db.q.execute(sql, args).fetchone()[0])
                if used >= n:
                    return {"ok": False, "error": "LIMIT"}
        price = _i(row[4])
        _ensure_wallet(_db, klass, student)
        bal = _db.q.execute(
            "SELECT shards FROM pet_wallet WHERE klass=? AND student=?",
            (_s(klass), student)).fetchone()
        if not bal or _i(bal[0]) < price:
            return {"ok": False, "error": "NOT_ENOUGH", "need": price}
        # 先确认这件商品"能用"（配置坏就别让学生白花碎片）
        granted, err = _granted_of(item)
        if err:
            return {"ok": False, "error": err}
        _db.con.execute(
            "UPDATE pet_wallet SET shards=shards-?,updated_at=? WHERE klass=? AND student=?",
            (price, now, _s(klass), student))
        _ledger(_db, klass, student, "shop_buy",
                dpts=0, dshards=-price, deggs=0,
                ref_id=ref,
                detail={"sku": sku, "kind": item.get("kind"), "price": price},
                operator="system")
        _db.con.execute(
            "INSERT INTO shop_purchase(sku,klass,student,created_at,used,paid)"
            " VALUES(?,?,?,?,0,?)", (sku, _s(klass), student, now, price))
        _db.con.commit()
    return {"ok": True, "sku": sku, "kind": item.get("kind"),
            "message": "兑换成功，到「我的兑换」点「使用」领取",
            "wallet": pet_wallet(_db, klass, student)}


def shop_pending(_db, klass, student, limit=30) -> dict:
    """该学生"已兑换未使用"的清单，学生端「我的兑换」区展示。"""
    student = _s(student)
    if not student:
        return {"items": []}
    rows = _db.q.execute(
        "SELECT p.id,p.sku,p.created_at,i.name,i.kind,i.payload"
        " FROM shop_purchase p LEFT JOIN shop_item i ON i.sku=p.sku"
        " WHERE p.klass=? AND p.student=? AND COALESCE(p.used,1)=0"
        " ORDER BY p.id DESC LIMIT ?",
        (_s(klass), student, max(1, min(100, int(limit or 30))))).fetchall()
    items = []
    for r in rows:
        item = {"sku": _s(r[1]), "name": _s(r[3]) or _s(r[1]),
                "kind": _s(r[4]), "payload": _loads(r[5], {})}
        granted, _ = _granted_of(item)
        items.append({
            "id": _i(r[0]), "sku": _s(r[1]), "name": item["name"],
            "kind": item["kind"], "payload": item["payload"],
            "granted": granted or {}, "ts": _i(r[2]),
        })
    return {"items": items}


def _refund_purchase(_db, klass, student, pid, sku, paid, reason) -> int:
    """把一件"发不出去"的兑换原价退成碎片并清券（调用方已持锁）。

    ★ 5.8.4 修复（S3/S4）：商品被老师删掉、或学生已经拥有指定宠物时，
      以前直接返回 BAD_CONFIG / ALREADY_OWNED —— 券永远卡在「我的兑换」，
      碎片也拿不回来。现在统一折算成碎片退回，并把券标记为已处理。
    """
    paid = max(0, _i(paid))
    now = _now()
    if paid:
        _ensure_wallet(_db, klass, student)
        _db.con.execute(
            "UPDATE pet_wallet SET shards=shards+?,updated_at=?"
            " WHERE klass=? AND student=?", (paid, now, _s(klass), student))
        _ledger(_db, klass, student, "shop_refund", dpts=0, dshards=paid,
                deggs=0, ref_id=("shoprefund:%s" % pid),
                detail={"sku": sku, "reason": reason, "refund": paid},
                operator="system")
    _db.con.execute("UPDATE shop_purchase SET used=1 WHERE id=?", (pid,))
    _db.con.commit()
    return paid


def shop_use(_db, klass, student, purchase_id) -> dict:
    """学生使用一件已兑换商品：发货 + 标记 used=1，重复点只发一次。"""
    student = _s(student)
    try:
        pid = int(purchase_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "BAD_ID"}
    if not student or not pid:
        return {"ok": False, "error": "EMPTY"}
    with _db._lock:
        row = _db.q.execute(
            "SELECT p.id,p.sku,p.used,i.name,i.kind,i.payload,p.paid"
            " FROM shop_purchase p LEFT JOIN shop_item i ON i.sku=p.sku"
            " WHERE p.id=? AND p.klass=? AND p.student=?",
            (pid, _s(klass), student)).fetchone()
        if not row:
            return {"ok": False, "error": "NOT_FOUND"}
        if _i(row[2]) == 1:
            return {"ok": True, "already": True, "message": "这件已经领取过了"}
        sku = _s(row[1])
        paid = _i(row[6])
        if not paid:
            # 5.8.4 之前的老兑换没有 paid 列，按当前标价兜底
            cur = _db.q.execute(
                "SELECT price_shards FROM shop_item WHERE sku=?", (sku,)).fetchone()
            paid = _i(cur[0]) if cur else 0
        item = {"sku": sku, "name": _s(row[3]),
                "kind": _s(row[4]), "payload": _loads(row[5], {})}
        granted, err = _granted_of(item, _s(klass), student)
        if err:
            # 商品被删/下架/配置残缺：券不可能再发得出去，原价退碎片
            back = _refund_purchase(_db, klass, student, pid, sku, paid,
                                    "sku_gone")
            return {"ok": False, "error": "SKU_GONE", "refunded": back,
                    "message": ("该商品已下架，已把 %d 碎片退回" % back) if back
                    else "该商品已下架，请联系老师补回碎片",
                    "wallet": pet_wallet(_db, klass, student)}
        if granted.get("petId") and _db.q.execute(
                "SELECT 1 FROM pet_owned WHERE klass=? AND student=? AND pet_id=?",
                (_s(klass), student, granted["petId"])).fetchone():
            back = _refund_purchase(_db, klass, student, pid, sku, paid,
                                    "already_owned")
            return {"ok": False, "error": "ALREADY_OWNED", "refunded": back,
                    "message": ("你已经有这只宠物了，已把 %d 碎片退回" % back) if back
                    else "你已经有这只宠物了",
                    "wallet": pet_wallet(_db, klass, student)}
        # ★ 5.8.4：盲盒兑换券当场兑现一次免费抽奖（不再发"抽奖次数"空字段）
        if item["kind"] == "draw_ticket":
            times = max(1, int(granted.get("draws") or 1))
            eggs = shards = 0
            last = {}
            for _n in range(times):
                last = pet_draw_free(_db, klass, student,
                                     "shopuse:%s" % uuid.uuid4().hex)
                if not last.get("ok"):
                    return {"ok": False,
                            "error": last.get("error") or "DRAW_FAILED"}
                eggs += 1 if last.get("egg") else 0
                shards += int(last.get("shards") or 0)
            _db.con.execute("UPDATE shop_purchase SET used=1 WHERE id=?", (pid,))
            _db.con.commit()
            bits = []
            if eggs:
                bits.append("抽到 %d 枚盲盒蛋，去「抽奖」页开蛋" % eggs)
            if shards:
                bits.append("补偿 %d 碎片" % shards)
            return {"ok": True, "draw": last,
                    "granted": {"draws": times},
                    "message": "、".join(bits) or "已兑现一次抽奖",
                    "wallet": pet_wallet(_db, klass, student)}
        _grant_to_wallet(
            _db, klass, student, granted,
            {"sku": item["sku"], "kind": "shop_use", "granted": granted},
            ("shopuse:" + uuid.uuid4().hex))
        _db.con.execute("UPDATE shop_purchase SET used=1 WHERE id=?", (pid,))
        _db.con.commit()
    return {"ok": True, "granted": granted,
            "message": "已到账",
            "wallet": pet_wallet(_db, klass, student)}


# ------------------------------------------------------------------ 宠物羁绊
_BOND_COLS = "id,bond_id,name,requirement,effect,enabled"


def _bond_dict(r):
    return {
        "id": _i(r[0]), "bondId": _s(r[1]), "name": _s(r[2]),
        "requirement": _loads(r[3], {}), "effect": _loads(r[4], {}),
        "enabled": _i(r[5]) == 1,
    }


def bond_list(_db, enabled_only=True) -> dict:
    where = "enabled=1" if enabled_only else "1=1"
    rows = _db.q.execute(
        "SELECT " + _BOND_COLS + " FROM bond_rule WHERE " + where +
        " ORDER BY id ASC").fetchall()
    return {"items": [_bond_dict(r) for r in rows]}


def bond_set(_db, rules) -> dict:
    """教师端批量配置羁绊；requirement/effect 均为 JSON 对象。"""
    if not isinstance(rules, list):
        return {"ok": False, "error": "BAD_CONFIG"}
    clean, seen = [], set()
    for raw in rules:
        if not isinstance(raw, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        bid = _s(raw.get("bondId") or raw.get("bond_id"))
        name = _s(raw.get("name"))
        req, eff = raw.get("requirement"), raw.get("effect")
        if not bid or not name or not isinstance(req, dict) or not isinstance(eff, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        if bid in seen:
            return {"ok": False, "error": "BAD_CONFIG"}
        seen.add(bid)
        clean.append((bid, name, json.dumps(req, ensure_ascii=False),
                      json.dumps(eff, ensure_ascii=False),
                      1 if raw.get("enabled", 1) else 0))
    with _db._lock:
        # ★ 5.6.0 修复：整表保存语义 —— 删掉不在本次列表里的旧羁绊
        keep = [c[0] for c in clean]
        if keep:
            _db.con.execute(
                "DELETE FROM bond_rule WHERE bond_id NOT IN (%s)"
                % ",".join("?" * len(keep)), keep)
        else:
            _db.con.execute("DELETE FROM bond_rule")
        for bid, name, req, eff, enabled in clean:
            _db.con.execute(
                "INSERT INTO bond_rule(bond_id,name,requirement,effect,enabled)"
                " VALUES(?,?,?,?,?) ON CONFLICT(bond_id) DO UPDATE SET"
                " name=excluded.name,requirement=excluded.requirement,"
                " effect=excluded.effect,enabled=excluded.enabled",
                (bid, name, req, eff, enabled))
        _db.con.commit()
    return {"ok": True, "count": len(clean), "items": bond_list(_db, False)["items"]}


def _requirement_met(req, pet_ids):
    pets = req.get("pets")
    if isinstance(pets, list):
        owned = set(pet_ids)
        return bool(pets) and all(_s(p) in owned for p in pets)
    rarity = _s(req.get("rarity"))
    if rarity:
        count = max(1, _i(req.get("count"), 1))
        have = sum(1 for p in pet_ids if _s(rarity_of(p)) == rarity)
        return have >= count
    return False


def bond_effective(_db, klass, student) -> dict:
    """已激活羁绊：效果求和放在顶层，active 列出命中的规则。

    返回 ``{"ok":true,"active":[{bondId,name,effect}],"shards":1,...}``，
    同时兼容"只取效果字典"与"看激活列表"两种调用方。
    """
    empty = {"ok": True, "active": []}
    student = _s(student)
    if not student:
        return empty
    pet_ids = [str(r[0]) for r in _db.q.execute(
        "SELECT pet_id FROM pet_owned WHERE klass=? AND student=?",
        (_s(klass), student)).fetchall()]
    if not pet_ids:
        return empty
    out, active = {}, []
    for r in _db.q.execute(
            "SELECT bond_id,name,requirement,effect FROM bond_rule"
            " WHERE enabled=1 ORDER BY id ASC").fetchall():
        try:
            req = json.loads(r[2] or "{}")
            eff = json.loads(r[3] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(req, dict) or not isinstance(eff, dict):
            continue
        if not _requirement_met(req, pet_ids):
            continue
        active.append({"bondId": _s(r[0]), "name": _s(r[1]), "effect": eff})
        for k, v in eff.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k] = out.get(k, 0) + v
    out.update({"ok": True, "active": active})
    return out


# ---------------------------------------------------------------- 默认配置
# ★ 5.6.0：教师端「商品管理 / 羁绊配置」首次打开是空的，老师不知道要填什么
#   （尤其羁绊还要手敲 animal_01 这种 id）。这里内置一套开箱即用的默认规则，
#   内核首次初始化时自动播种一次，老师可以直接用、也可以自由改。
#   播种用 flag 只做一次：老师故意清空后不会再自动长回来。
DEFAULT_SHOP = [
    # 16 碎片直兑盲盒是 5.5.3 已验证的经济锚点，不涨价（Q2 决策）
    {"sku": "draw_ticket_16", "name": "盲盒兑换券", "kind": "draw_ticket",
     "priceShards": 16, "limitPer": "3/day", "stock": -1,
     "enabled": True, "payload": {"count": 1}},
    {"sku": "stars_10", "name": "星尘礼包", "kind": "stars",
     "priceShards": 10, "limitPer": "2/day", "stock": -1,
     "enabled": True, "payload": {"points": 10}},
    {"sku": "egg_rare", "name": "稀有宠物蛋", "kind": "egg",
     "priceShards": 48, "limitPer": "1/week", "stock": 20,
     "enabled": True, "payload": {"count": 1}},
    # 指定宠物先停用（老师想放开再勾）：避免学生一上来就把图鉴买穿
    {"sku": "pet_pick", "name": "指定稀有宠物", "kind": "pet",
     "priceShards": 120, "limitPer": "1/user", "stock": 5,
     "enabled": False, "payload": {"petId": ""}},
]

DEFAULT_BONDS = [
    # 5 大类各一条 + 稀有度一条，用的都是容易凑齐的普通宠，
    # 效果只碰学生侧数值，同类相加有上限（碎片 ≤+3 / 蛋率 ≤+15% / 保底 ≥2）
    {"bondId": "bond_animal", "name": "同侪之谊",
     "requirement": {"pets": ["animal_02", "animal_03", "animal_04"]},
     "effect": {"shards": 1, "egg_rate": 0, "pity": 0}, "enabled": True},
    {"bondId": "bond_plant", "name": "萌芽小队",
     "requirement": {"pets": ["plant_02", "plant_03", "plant_07"]},
     "effect": {"shards": 0, "egg_rate": 0.05, "pity": 0}, "enabled": True},
    {"bondId": "bond_mecha", "name": "铁甲同盟",
     "requirement": {"pets": ["mecha_01", "mecha_02", "mecha_03"]},
     "effect": {"shards": 0, "egg_rate": 0, "pity": -1}, "enabled": True},
    {"bondId": "bond_stationery", "name": "同桌的你",
     "requirement": {"pets": ["stationery_01", "stationery_02"]},
     "effect": {"shards": 1, "egg_rate": 0, "pity": 0}, "enabled": True},
    {"bondId": "bond_shine", "name": "星辉收藏",
     "requirement": {"rarity": "shine", "count": 3},
     "effect": {"shards": 2, "egg_rate": 0, "pity": 0}, "enabled": True},
]


def seed_defaults(_db) -> dict:
    """首次初始化时播种默认商品与羁绊；只做一次（flag 守着）。

    老师故意把商品/羁绊清空后，不会因为重启又长回来 —— 尊重老师的选择。
    """
    try:
        if _db.get_flag("features_seeded"):
            return {"ok": True, "seeded": False}
    except Exception:  # noqa: BLE001
        pass
    r_shop = shop_set(_db, DEFAULT_SHOP)
    r_bond = bond_set(_db, DEFAULT_BONDS)
    ok = bool(r_shop.get("ok")) and bool(r_bond.get("ok"))
    if ok:
        try:
            _db.set_flag("features_seeded", "1")
        except Exception:  # noqa: BLE001
            pass
    log.info("默认商品/羁绊播种：shop=%s bond=%s", r_shop.get("ok"), r_bond.get("ok"))
    return {"ok": ok, "seeded": True,
            "shop": len(DEFAULT_SHOP), "bonds": len(DEFAULT_BONDS)}

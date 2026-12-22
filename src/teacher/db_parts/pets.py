# -*- coding: utf-8 -*-
"""宠物系统数据域（5.3.1）。

硬原则：
  · **星就是积分**，同一余额；每题全对由教师端判分后写入，服务端幂等。
  · 抽取 / 培养 / 升级概率全在这里与教师端配置里，学生端只拿到结果。
  · 所有变动写 pet_ledger，ref_id 唯一，重复请求不重复入账。
"""
import json
import logging
import random
import re
import sqlite3
import time
import uuid

from src import pet_rules as _pet_rules
from src.pet_catalog import BY_RARITY, CATALOG, name_of, rarity_of

log = logging.getLogger("xk.pet")

__all__ = (
    "pet_wallet", "pet_owned", "pet_ledger", "pet_config",
    "pet_set_config", "pet_config_log", "pet_award_points", "pet_draw",
    "pet_draw_free", "pet_open_egg",
    "pet_train", "pet_upgrade", "pet_equip", "pet_inherit",
    "pet_grant", "pet_access_state", "pet_overview", "pet_recent_celebrations",
    "pet_dashboard", "pet_student", "pet_highlights",
)

# ★ 5.8.8：经济数值统一来自 src/pet_rules.py（教师端只读，不再手改）。
#   这里保留原键名（老库、老前端、老回归都按这些键读），只是取值换成常量。
DEFAULTS = {
    **_pet_rules.defaults(),
    # 5.8.4 权限简化：经济参数以外只剩「宠物功能开/关」一个开关；
    # 老库里残留的 access_mode / access_windows / access_ops 一律忽略。
    "access_enabled": True,
    "access_updated_at": 0,
}


def _cfg(_db, key):
    try:
        row = _db.q.execute(
            "SELECT value FROM pet_config WHERE key=?", (key,)).fetchone()
        if row and row[0]:
            raw = json.loads(row[0])
            if isinstance(raw, dict) and isinstance(DEFAULTS.get(key), dict):
                merged = dict(DEFAULTS[key])
                merged.update(raw)
                return merged
            return raw
    except Exception:
        pass
    return DEFAULTS.get(key)


def pet_config(_db) -> dict:
    """返回全部配置（缺省值补齐），供教师端配置页与前端展示。"""
    out = {}
    for key, default in DEFAULTS.items():
        out[key] = _cfg(_db, key)
        if isinstance(default, dict):
            m = dict(default)
            if isinstance(out[key], dict):
                m.update(out[key])
            out[key] = m
    return out


def pet_access_state(_db, now=None) -> dict:
    """5.8.4：权限彻底简化为**一个开关**。

    老师只有一个决定："这个班现在能不能碰宠物"。开放时段、单项操作全部
    下线（老库里残留的那些字段一律不再读取）。学生端点右上角入口时，
    前端按 locked 弹"功能未解禁…"且不进页面；服务端 pet_op 也认同一个
    派生结果，绕过 UI 直连 19100 一样动不了钱包。

    返回字段保持旧形状的子集（enabled / locked / reason / updatedAt），
    mode/ops/windows/nextOpen* 不再产出 —— 老前端读到 undefined 时按
    "没有单项限制"处理，不会把学生误锁在外面。
    """
    cfg = pet_config(_db)
    enabled = bool(cfg.get("access_enabled", True))
    return {
        "enabled": enabled,
        "locked": not enabled,
        "reason": "" if enabled else "功能未解禁，请在老师指导下使用",
        "updatedAt": int(cfg.get("access_updated_at") or 0),
    }


_NUM_RANGES = {
    "points_per_question": (0, 100), "box_cost_stars": (1, 10000),
    "box_egg_rate": (0, 1), "box_shard_min": (0, 10000),
    "box_shard_max": (0, 10000), "box_shard_cost": (1, 100000),
    "pity_draws": (1, 1000), "train_cost_specific": (0, 10000),
    "train_cost_random": (0, 10000), "train_random_rate": (0, 1),
    "upgrade_cost_sure": (0, 10000), "upgrade_cost_chance": (0, 10000),
    "upgrade_chance_rate": (0, 1), "attr_base": (1, 100),
    "attr_cap_step": (1, 1000), "level_max": (1, 100),
    "celebrate_seconds": (1, 600),
}


def _valid_pet_config(values: dict):
    """返回 (清洗后的值, 错误字段)。宁可拒绝，也不让负成本刷星。"""
    clean = {}
    for key, val in values.items():
        if key not in DEFAULTS:
            continue
        if key in _NUM_RANGES:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return None, key
            lo, hi = _NUM_RANGES[key]
            if not (lo <= val <= hi):
                return None, key
            clean[key] = int(val) if isinstance(DEFAULTS[key], int) else float(val)
        elif key == "rarity_rates":
            if not isinstance(val, dict):
                return None, key
            got = {}
            for k in ("normal", "rare", "shine"):
                v = val.get(k, DEFAULTS[key][k])
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v <= 1):
                    return None, key
                got[k] = float(v)
            if sum(got.values()) > 1.0001:
                return None, key
            clean[key] = got
        elif key == "duplicate_shards":
            if not isinstance(val, dict):
                return None, key
            got = {}
            for k in ("normal", "rare", "shine"):
                v = val.get(k, DEFAULTS[key][k])
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v <= 10000):
                    return None, key
                got[k] = int(v)
            clean[key] = got
        elif key == "access_enabled":
            # 5.8.4：权限只剩这一个开关。旧客户端可能仍发 access_mode /
            # access_windows / access_ops —— 它们已不在 DEFAULTS，直接被忽略。
            if not isinstance(val, bool):
                return None, key
            clean[key] = val
        elif key == "access_updated_at":
            clean[key] = int(val or 0)
    if "box_shard_min" in clean and "box_shard_max" in clean \
            and clean["box_shard_min"] > clean["box_shard_max"]:
        return None, "box_shard_max"
    return clean, ""


def pet_set_config(_db, values: dict, operator="teacher") -> dict:
    """教师端改配置；只接受已知键与合法范围，值落 JSON。

    5.8.4：每次真实变更写一条 pet_config_log（旧值 → 新值），供规则抽屉的
    "变更记录"回溯。值没变就不记，避免 15 秒轮询/重复保存刷屏。
    """
    if not isinstance(values, dict):
        return {"ok": False, "error": "BAD_CONFIG", "field": ""}
    clean, bad = _valid_pet_config(values)
    if bad:
        return {"ok": False, "error": "BAD_CONFIG", "field": bad}
    now = int(time.time())
    if any(str(k).startswith("access_") and k != "access_updated_at" for k in clean):
        clean.setdefault("access_updated_at", now)
    with _db._lock:
        for key, val in clean.items():
            old = _cfg(_db, key)
            old_json = json.dumps(old, ensure_ascii=False)
            new_json = json.dumps(val, ensure_ascii=False)
            if old_json == new_json:
                continue
            _db.con.execute(
                "INSERT INTO pet_config(key,value,updated_at,operator) VALUES(?,?,?,?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value,"
                " updated_at=excluded.updated_at, operator=excluded.operator",
                (key, new_json, now, operator))
            _db.con.execute(
                "INSERT INTO pet_config_log(key,old_value,new_value,operator,created_at)"
                " VALUES(?,?,?,?,?)", (key, old_json, new_json, operator, now))
        _db.con.commit()
    return {"ok": True, "data": pet_config(_db)}


def pet_config_log(_db, limit=5) -> list:
    """规则变更记录（最近 N 条，倒序），只做展示，不参与任何判定。"""
    rows = _db.q.execute(
        "SELECT key,old_value,new_value,operator,created_at FROM pet_config_log"
        " ORDER BY id DESC LIMIT ?", (max(1, min(50, int(limit or 5))),)).fetchall()
    return [{
        "key": r[0], "oldValue": r[1], "newValue": r[2],
        "operator": r[3] or "", "ts": int(r[4] or 0),
    } for r in rows]


def _ensure_wallet(_db, klass, student):
    _db.con.execute(
        "INSERT OR IGNORE INTO pet_wallet(klass,student,points,shards,eggs,"
        "draw_count,pity_count,equipped_pet_id,updated_at) VALUES(?,?,0,0,0,0,0,'',?)",
        (klass or "", student or "", int(time.time())))


def pet_wallet(_db, klass, student) -> dict:
    """单个学生的钱包；不存在时返回零值，不写库。"""
    student = str(student or "").strip()
    if not student:
        return _zero_wallet()
    row = _db.q.execute(
        "SELECT points,shards,eggs,draw_count,pity_count,equipped_pet_id,updated_at"
        " FROM pet_wallet WHERE klass=? AND student=?", (klass or "", student)).fetchone()
    if not row:
        return _zero_wallet()
    return {
        "points": int(row[0] or 0), "shards": int(row[1] or 0),
        "eggs": int(row[2] or 0), "drawCount": int(row[3] or 0),
        "pityCount": int(row[4] or 0), "equippedPetId": row[5] or "",
        "updatedAt": int(row[6] or 0),
    }


def _zero_wallet() -> dict:
    return {"points": 0, "shards": 0, "eggs": 0, "drawCount": 0,
            "pityCount": 0, "equippedPetId": "", "updatedAt": 0}


def pet_owned(_db, klass, student) -> list:
    rows = _db.q.execute(
        "SELECT pet_id,level,attr_int,attr_sta,attr_agi,source,obtained_at"
        " FROM pet_owned WHERE klass=? AND student=? ORDER BY obtained_at DESC",
        (klass or "", student or "")).fetchall()
    cap_step = int(_cfg(_db, "attr_cap_step") or 5)
    out = []
    for r in rows:
        lv = int(r[1] or 1)
        cap = 10 + (lv - 1) * cap_step
        out.append({
            "petId": r[0], "name": name_of(r[0]), "rarity": rarity_of(r[0]),
            "level": lv, "attrInt": int(r[2] or 1), "attrSta": int(r[3] or 1),
            "attrAgi": int(r[4] or 1), "attrCap": cap,
            "source": r[5] or "", "obtainedAt": int(r[6] or 0),
        })
    return out


def pet_ledger(_db, klass=None, student=None, limit=100, since=0) -> list:
    w, args = [], []
    if klass:
        w.append("klass=?"); args.append(klass)
    if student:
        w.append("student=?"); args.append(student)
    # ★ 5.8.0：课中只看本堂开始之后的流水，与学生名单的 classroom_scope 同口径
    if since:
        w.append("created_at>=?"); args.append(int(since))
    where = (" WHERE " + " AND ".join(w)) if w else ""
    # ★ 5.8.4 A5：上限提到 200（60 人班一屏能看全），仍封顶防止一次拉爆。
    args.append(max(1, min(200, int(limit or 100))))
    rows = _db.q.execute(
        "SELECT id,klass,student,kind,delta_points,delta_shards,delta_eggs,"
        "ref_id,detail,operator,created_at FROM pet_ledger%s"
        " ORDER BY id DESC LIMIT ?" % where, args).fetchall()
    out = []
    for r in rows:
        # ★ 5.8.4 A1：detail 从 JSON 字符串解析成对象返回，前端才能读到
        # egg / petId 显示"抽到蛋 / 孵出什么"；detailText 保留原文兼容旧前端。
        raw = r[8] or ""
        try:
            detail = json.loads(raw) if raw else {}
            if not isinstance(detail, dict):
                detail = {}
        except (TypeError, ValueError):
            detail = {}
        out.append({
            "id": r[0], "klass": r[1], "student": r[2], "kind": r[3],
            "points": r[4], "shards": r[5], "eggs": r[6], "refId": r[7],
            "detail": detail, "detailText": str(raw),
            "operator": r[9], "ts": int(r[10] or 0),
        })
    return out


def _ledger(_db, klass, student, kind, dpts=0, dshards=0, deggs=0,
            ref_id=None, detail=None, operator="system"):
    _db.con.execute(
        "INSERT INTO pet_ledger(klass,student,kind,delta_points,delta_shards,"
        "delta_eggs,ref_id,detail,operator,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (klass or "", student or "", kind, dpts, dshards, deggs, ref_id,
         json.dumps(detail or {}, ensure_ascii=False), operator, int(time.time())))


def pet_award_points(_db, klass, student, amount, ref_id, detail=None) -> int:
    """每题全对 +1 星/积分；ref_id 唯一保证补发不重复给。返回实际入账数。"""
    student = str(student or "").strip()
    amount = int(amount or 0)
    ref_id = str(ref_id or "").strip()
    if not student or amount <= 0 or not ref_id:
        return 0
    with _db._lock:
        _ensure_wallet(_db, klass, student)
        try:
            _ledger(_db, klass, student, "points_in", dpts=amount,
                    ref_id=("points:" + ref_id), detail=detail)
        except sqlite3.IntegrityError:
            return 0
        _db.con.execute(
            "UPDATE pet_wallet SET points=points+?,updated_at=? WHERE klass=? AND student=?",
            (amount, int(time.time()), klass or "", student))
        _db.con.commit()
    return amount


def _replay(_db, kind, ref):
    """幂等回放：同一个 ref 已经入过账，就把上次的结果原样取回来。

    ★ 7.0.5：Student→教师机走 TCP，教师机写库持一把锁时 6 秒也可能不够，
      回包一丢学生就会再点一次。draw / buy 早就有 reqId，train / upgrade /
      open_egg / inherit / grant 原来用随机 uuid 当 ref_id，等于没有幂等键 ——
      重试一次就多扣一次星、多开一颗蛋。现在这些操作都把 reqId 带进来，
      命中已有流水就返回 ``duplicate``（detail 里存着上次的成功/失败与属性），
      前端照旧渲染"这一次的结果"，学生看到的是同一次操作。
    """
    try:
        row = _db.q.execute(
            "SELECT detail FROM pet_ledger WHERE kind=? AND ref_id=?",
            (kind, ref)).fetchone()
    except Exception:                    # noqa: BLE001  回放只是补救，不能挡主流程
        return None
    if not row:
        return None
    try:
        out = json.loads(row[0] or "{}")
    except Exception:                    # noqa: BLE001
        out = {}
    if not isinstance(out, dict):
        out = {}
    out["ok"] = True
    # 注意键名：别用 duplicate —— open_egg 的 detail 里 duplicate 表示
    # "抽到已有的宠物、转成碎片"，跟"重复请求"是两件事，覆盖会让前端误报。
    out["replay"] = True
    return out


def _roll_rarity(rates: dict) -> str:
    r = random.random()
    acc = 0.0
    for key in ("shine", "rare", "normal"):
        acc += float(rates.get(key, 0) or 0)
        if r < acc:
            return key
    return "normal"


def _celebrate(_db, klass, student, pet_id, event, text, seat_no=0):
    now = int(time.time())
    cur = _db.con.execute(
        "INSERT INTO pet_celebrate(klass,student,seat_no,pet_id,pet_name,rarity,"
        "event,text,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (klass or "", student or "", int(seat_no or 0), pet_id, name_of(pet_id),
         rarity_of(pet_id), event, text, now))
    return {"id": cur.lastrowid, "klass": klass or "", "student": student,
            "seatNo": int(seat_no or 0), "petId": pet_id,
            "petName": name_of(pet_id), "rarity": rarity_of(pet_id),
            "event": event, "text": text, "createdAt": now,
            "duration": int(_cfg(_db, "celebrate_seconds") or 10)}


def _draw_once(_db, klass, student, cost=0, field="", pay_label="stars", ref=""):
    """结算一次抽奖（调用方已持有写锁、已校验余额）。

    ``cost/field`` 只决定扣什么：``points`` 扣星、``shards`` 扣碎片；
    传空字符串 = 不扣费（5.8.4 兑换券兑现）。出蛋率 / 保底 / 碎片补偿
    三种来源共用同一段逻辑，避免"买券抽的"和"花星抽的"概率不一致。
    """
    cfg = pet_config(_db)
    _ensure_wallet(_db, klass, student)
    # ★ 5.8.4 修复（S8）：羁绊效果以前只在展示层统计，抽奖结算从不叠加 ——
    #   实测挂 egg_rate 羁绊、蛋率设 0，3 抽仍只出保底那一颗。
    #   现在真正参与结算，并按默认规则夹上限（碎片 ≤+3 / 蛋率 ≤+15%）。
    bond = {}
    try:
        from .features import bond_effective as _bond_eff
        bond = _bond_eff(_db, klass, student) or {}
    except Exception:  # noqa: BLE001  羁绊只是加成，绝不能拖垮抽奖
        bond = {}
    shard_bonus = max(0, min(3, int(bond.get("shards") or 0)))
    egg_bonus = max(0.0, min(0.15, float(bond.get("egg_rate") or 0)))
    pity_adj = int(bond.get("pity") or 0)
    row = _db.con.execute(
        "SELECT points,shards,eggs,draw_count,pity_count FROM pet_wallet"
        " WHERE klass=? AND student=?", (klass or "", student)).fetchone()
    pity = int(row[4] or 0) + 1
    limit = max(2, int(cfg["pity_draws"] or 10) + pity_adj)
    forced = pity >= limit
    rate = min(1.0, max(0.0, float(cfg["box_egg_rate"]) + egg_bonus))
    egg = forced or random.random() < rate
    shards = 0
    if egg:
        pity = 0
    else:
        lo = max(0, int(cfg["box_shard_min"]))
        hi = max(lo, int(cfg["box_shard_max"]))
        shards = random.randint(lo, hi) + shard_bonus
    _ledger(_db, klass, student, "draw",
            dpts=(-cost if field == "points" else 0),
            dshards=((shards - cost) if field == "shards" else shards),
            deggs=(1 if egg else 0), ref_id=ref,
            detail={"pay": pay_label, "egg": egg, "forced": forced,
                    "shards": shards, "cost": cost,
                    "bond": {"shards": shard_bonus, "eggRate": egg_bonus,
                             "pity": pity_adj} if bond.get("active") else {}})
    if field == "points":
        _db.con.execute(
            "UPDATE pet_wallet SET points=points-?,shards=shards+?,"
            "eggs=eggs+?,draw_count=draw_count+1,pity_count=?,updated_at=?"
            " WHERE klass=? AND student=?",
            (cost, shards, 1 if egg else 0, pity,
             int(time.time()), klass or "", student))
    elif field == "shards":
        _db.con.execute(
            "UPDATE pet_wallet SET shards=shards-?+?,eggs=eggs+?,"
            "draw_count=draw_count+1,pity_count=?,updated_at=?"
            " WHERE klass=? AND student=?",
            (cost, shards, 1 if egg else 0, pity,
             int(time.time()), klass or "", student))
    else:
        # 免扣费（兑换券）：只补碎片、发蛋、推进保底
        _db.con.execute(
            "UPDATE pet_wallet SET shards=shards+?,eggs=eggs+?,"
            "draw_count=draw_count+1,pity_count=?,updated_at=?"
            " WHERE klass=? AND student=?",
            (shards, 1 if egg else 0, pity,
             int(time.time()), klass or "", student))
    return {"egg": egg, "forced": forced, "shards": shards, "pityCount": pity}


def pet_draw(_db, klass, student, pay="stars", ref="") -> dict:
    """盲盒抽奖：4 星或 16 碎片一次；每 2 抽保底必蛋。

    ``pay`` 只接受 ``stars`` / ``shards``（其它值以前会被当成扣碎片，实测传错
    支付方式会静默扣碎片，现直接拒）；``ref`` 是学生端一次点击的请求号，
    同一请求重发只会扣一次 —— 教师机锁竞争下 2 秒超时重试很常见。
    """
    student = str(student or "").strip()
    if not student:
        return {"ok": False, "error": "EMPTY"}
    if pay not in ("stars", "shards"):
        return {"ok": False, "error": "BAD_PAY"}
    cfg = pet_config(_db)
    is_stars = pay == "stars"
    cost = int(cfg["box_cost_stars"]) if is_stars else int(cfg["box_shard_cost"])
    field = "points" if is_stars else "shards"
    ref = "draw:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        if _db.q.execute("SELECT 1 FROM pet_ledger"
                         " WHERE kind='draw' AND ref_id=?", (ref,)).fetchone():
            return {"ok": True, "duplicate": True, "cost": 0,
                    "wallet": pet_wallet(_db, klass, student)}
        _ensure_wallet(_db, klass, student)
        row = _db.con.execute(
            "SELECT points,shards,eggs,draw_count,pity_count FROM pet_wallet"
            " WHERE klass=? AND student=?", (klass or "", student)).fetchone()
        if not row or int(row[0] if is_stars else row[1]) < cost:
            return {"ok": False, "error": "NOT_ENOUGH", "need": cost}
        out = _draw_once(_db, klass, student, cost, field,
                         "stars" if is_stars else "shards", ref)
        _db.con.commit()
    out.update({"ok": True, "wallet": pet_wallet(_db, klass, student)})
    return out


def pet_draw_free(_db, klass, student, ref="") -> dict:
    """兑换券兑现：不扣星 / 碎片抽一次，概率与保底同 ``pet_draw``。

    ★ 5.8.4 修复：兑换券以前发的是 ``draw_count``（累计抽奖次数统计），
      没有任何地方消费 → 学生花 16 碎片买到"什么都没发生"。
      现在券在「我的兑换」点使用即当场兑现一次抽奖，因果立刻可见。
    """
    student = str(student or "").strip()
    if not student:
        return {"ok": False, "error": "EMPTY"}
    ref = ref or ("drawfree:%s:%s" % (uuid.uuid4().hex, student))
    with _db._lock:
        out = _draw_once(_db, klass, student, 0, "", "ticket", ref)
        _db.con.commit()
    out.update({"ok": True, "wallet": pet_wallet(_db, klass, student)})
    return out


def pet_open_egg(_db, klass, student, seat_no=0, ref="") -> dict:
    """开蛋：必出宠物；稀有度 roll 后档内均匀。重复转碎片。

    ★ 7.0.5：``ref`` 幂等（以前每次随机 uuid，6 秒超时重试会再开一颗蛋）。
    """
    student = str(student or "").strip()
    if not student:
        return {"ok": False, "error": "EMPTY"}
    ref = "egg:%s:%s" % (ref or uuid.uuid4().hex, student)
    cfg = pet_config(_db)
    with _db._lock:
        again = _replay(_db, "open_egg", ref)
        if again:
            pet_id = str(again.get("petId") or "")
            again["name"] = name_of(pet_id) if pet_id else ""
            again["celebrate"] = None      # 祝贺只弹一次
            again["wallet"] = pet_wallet(_db, klass, student)
            return again
        _ensure_wallet(_db, klass, student)
        row = _db.con.execute(
            "SELECT eggs FROM pet_wallet WHERE klass=? AND student=?",
            (klass or "", student)).fetchone()
        if not row or int(row[0] or 0) < 1:
            return {"ok": False, "error": "NO_EGG"}
        rarity = _roll_rarity(cfg["rarity_rates"])
        pool = BY_RARITY.get(rarity) or BY_RARITY["normal"]
        pet_id = random.choice(pool)
        dup = _db.con.execute(
            "SELECT 1 FROM pet_owned WHERE klass=? AND student=? AND pet_id=?",
            (klass or "", student, pet_id)).fetchone()
        dup_shards = 0
        if dup:
            dup_shards = int(cfg["duplicate_shards"].get(rarity, 8))
            _db.con.execute(
                "UPDATE pet_wallet SET eggs=eggs-1,shards=shards+?,updated_at=?"
                " WHERE klass=? AND student=?",
                (dup_shards, int(time.time()), klass or "", student))
        else:
            _db.con.execute(
                "INSERT INTO pet_owned(klass,student,pet_id,level,attr_int,attr_sta,"
                "attr_agi,source,obtained_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (klass or "", student, pet_id, 1, 1, 1, 1, "draw", int(time.time())))
            _db.con.execute(
                "UPDATE pet_wallet SET eggs=eggs-1,updated_at=? WHERE klass=? AND student=?",
                (int(time.time()), klass or "", student))
        _ledger(_db, klass, student, "open_egg", dshards=dup_shards, deggs=-1,
                ref_id=ref, detail={"petId": pet_id, "rarity": rarity,
                                    "duplicate": bool(dup)})
        celeb = None
        if not dup:
            celeb = _celebrate(_db, klass, student, pet_id, "draw",
                               "抽到了%s%s！" % (rarity_text(rarity), name_of(pet_id)),
                               seat_no)
        _db.con.commit()
    return {"ok": True, "petId": pet_id, "name": name_of(pet_id),
            "rarity": rarity, "duplicate": bool(dup), "shards": dup_shards,
            "celebrate": celeb, "wallet": pet_wallet(_db, klass, student)}


def rarity_text(r: str) -> str:
    return {"normal": "普通", "rare": "稀有", "shine": "闪光"}.get(r, r or "")


def _pet_row(_db, klass, student, pet_id):
    return _db.con.execute(
        "SELECT level,attr_int,attr_sta,attr_agi FROM pet_owned"
        " WHERE klass=? AND student=? AND pet_id=?",
        (klass or "", student, pet_id)).fetchone()


def pet_train(_db, klass, student, pet_id, mode="specific", attr="attr_int",
              ref="") -> dict:
    """培养：指定 2★ 必成 / 随机 1★·20%。

    ★ 7.0.5：``ref`` 是学生端一次点击的请求号，重试不会重复扣星。
    """
    student = str(student or "").strip()
    pet_id = str(pet_id or "").strip()
    cfg = pet_config(_db)
    cost = int(cfg["train_cost_specific"] if mode == "specific" else cfg["train_cost_random"])
    ref = "train:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        again = _replay(_db, "train", ref)
        if again:
            again["pet"] = _pet_info(_db, klass, student, pet_id)
            again["wallet"] = pet_wallet(_db, klass, student)
            return again
        row = _pet_row(_db, klass, student, pet_id)
        if not row:
            return {"ok": False, "error": "NO_PET"}
        lv, aint, asta, agi = [int(x or 1) for x in row]
        cap = 10 + (lv - 1) * int(cfg["attr_cap_step"])
        vals = {"attr_int": aint, "attr_sta": asta, "attr_agi": agi}
        if mode == "specific":
            if attr not in vals:
                return {"ok": False, "error": "BAD_ATTR"}
            if vals[attr] >= cap:
                return {"ok": False, "error": "ATTR_FULL"}
            success, target = True, attr
        else:
            free = [k for k, v in vals.items() if v < cap]
            if not free:
                return {"ok": False, "error": "ATTR_FULL"}
            success = random.random() < float(cfg["train_random_rate"])
            target = random.choice(free) if success else ""
        w = _db.con.execute(
            "SELECT points FROM pet_wallet WHERE klass=? AND student=?",
            (klass or "", student)).fetchone()
        if not w or int(w[0] or 0) < cost:
            return {"ok": False, "error": "NOT_ENOUGH", "need": cost}
        _db.con.execute(
            "UPDATE pet_wallet SET points=points-?,updated_at=? WHERE klass=? AND student=?",
            (cost, int(time.time()), klass or "", student))
        if success:
            _db.con.execute(
                "UPDATE pet_owned SET %s=%s+1 WHERE klass=? AND student=? AND pet_id=?"
                % (target, target), (klass or "", student, pet_id))
        else:
            target = ""
        _ledger(_db, klass, student, "train", dpts=-cost, ref_id=ref,
                detail={"petId": pet_id, "mode": mode, "success": success,
                        "attr": target, "rate": cfg["train_random_rate"]})
        _db.con.commit()
    return {"ok": True, "success": success, "attr": target,
            "pet": _pet_info(_db, klass, student, pet_id),
            "wallet": pet_wallet(_db, klass, student)}


def _pet_info(_db, klass, student, pet_id):
    row = _pet_row(_db, klass, student, pet_id)
    if not row:
        return {}
    cap_step = int(_cfg(_db, "attr_cap_step") or 5)
    lv = int(row[0] or 1)
    return {"petId": pet_id, "name": name_of(pet_id), "rarity": rarity_of(pet_id),
            "level": lv, "attrInt": int(row[1] or 1), "attrSta": int(row[2] or 1),
            "attrAgi": int(row[3] or 1), "attrCap": 10 + (lv - 1) * cap_step}


def pet_upgrade(_db, klass, student, pet_id, mode="sure", seat_no=0, ref="") -> dict:
    """升级：三属性满值开放；10 必成 / 5 概率 30%。

    ★ 7.0.5：``ref`` 同上，超时重试只会回放上一次的结果，不重复扣星。
    """
    student = str(student or "").strip()
    pet_id = str(pet_id or "").strip()
    cfg = pet_config(_db)
    cost = int(cfg["upgrade_cost_sure"] if mode == "sure" else cfg["upgrade_cost_chance"])
    ref = "upgrade:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        again = _replay(_db, "upgrade", ref)
        if again:
            again["pet"] = _pet_info(_db, klass, student, pet_id)
            again["wallet"] = pet_wallet(_db, klass, student)
            again["celebrate"] = None      # 祝贺只弹一次，回放不再弹
            return again
        row = _pet_row(_db, klass, student, pet_id)
        if not row:
            return {"ok": False, "error": "NO_PET"}
        lv, aint, asta, agi = [int(x or 1) for x in row]
        cap = 10 + (lv - 1) * int(cfg["attr_cap_step"])
        if min(aint, asta, agi) < cap:
            return {"ok": False, "error": "NOT_FULL"}
        if lv >= int(cfg["level_max"]):
            return {"ok": False, "error": "MAX_LEVEL"}
        success = True if mode == "sure" else random.random() < float(cfg["upgrade_chance_rate"])
        w = _db.con.execute(
            "SELECT points FROM pet_wallet WHERE klass=? AND student=?",
            (klass or "", student)).fetchone()
        if not w or int(w[0] or 0) < cost:
            return {"ok": False, "error": "NOT_ENOUGH", "need": cost}
        _db.con.execute(
            "UPDATE pet_wallet SET points=points-?,updated_at=? WHERE klass=? AND student=?",
            (cost, int(time.time()), klass or "", student))
        if success:
            _db.con.execute(
                "UPDATE pet_owned SET level=level+1 WHERE klass=? AND student=? AND pet_id=?",
                (klass or "", student, pet_id))
        _ledger(_db, klass, student, "upgrade", dpts=-cost, ref_id=ref,
                detail={"petId": pet_id, "mode": mode, "success": success,
                        "rate": cfg["upgrade_chance_rate"]})
        celeb = None
        if success:
            celeb = _celebrate(_db, klass, student, pet_id, "upgrade",
                               "%s升到 Lv.%d！" % (name_of(pet_id), lv + 1), seat_no)
        _db.con.commit()
    return {"ok": True, "success": success, "celebrate": celeb,
            "pet": _pet_info(_db, klass, student, pet_id),
            "wallet": pet_wallet(_db, klass, student)}


def pet_equip(_db, klass, student, pet_id) -> dict:
    student = str(student or "").strip()
    pet_id = str(pet_id or "").strip()
    with _db._lock:
        _ensure_wallet(_db, klass, student)
        if pet_id and not _pet_row(_db, klass, student, pet_id):
            return {"ok": False, "error": "NO_PET"}
        _db.con.execute(
            "UPDATE pet_wallet SET equipped_pet_id=?,updated_at=? WHERE klass=? AND student=?",
            (pet_id, int(time.time()), klass or "", student))
        _db.con.commit()
    return {"ok": True, "wallet": pet_wallet(_db, klass, student)}


# ★ 5.8.4 修复（S13）：删除死接口 pet_exchange。
#   它把 duplicate_shards（重复宠物折算价，闪光 32）当"购买价"用，和商店
#   （pet_pick 120 碎片）定价互相打架；而学生端从 5.8.1 起只走"商店兑换 →
#   我的兑换 → 使用"，没有任何路由/界面调用它。留着只会让人以为还有两条定价。


# ---------------------------------------------------------------------------
# 培养继承（5.3.2）
#
# 学生可能先培养 A，后来抽到更喜欢的 B。继承把 A 的三属性按 80% 搬到 B，
# 避免已投入的培养白费；源 A 属性回退 1/1/1、等级保留，防一份投入养两只。
# 不扣星、不触发全班祝贺，只写 pet_ledger(kind="inherit") 留痕。
# ---------------------------------------------------------------------------
def pet_inherit(_db, klass, student, from_pet_id, to_pet_id, ref="") -> dict:
    """培养继承：源属性归 1、目标按 80% 取高。

    ★ 7.0.5：``ref`` 幂等。重复继承本来就会被 ``NO_PROGRESS`` 挡住（源已归 1），
      但那条兜底依赖"源属性真的归 1"；有幂等键后语义直白，也不再白写一条流水。
    """
    student = str(student or "").strip()
    src = str(from_pet_id or "").strip()
    dst = str(to_pet_id or "").strip()
    if not src or not dst:
        return {"ok": False, "error": "EMPTY"}
    if src == dst:
        return {"ok": False, "error": "SAME_PET"}
    cfg = pet_config(_db)
    step = int(cfg["attr_cap_step"])
    ref = "inherit:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        again = _replay(_db, "inherit", ref)
        if again:
            again["pet"] = _pet_info(_db, klass, student, dst)
            again["wallet"] = pet_wallet(_db, klass, student)
            return again
        a = _pet_row(_db, klass, student, src)
        b = _pet_row(_db, klass, student, dst)
        if not a or not b:
            return {"ok": False, "error": "NO_PET"}
        lv_a, sa_int, sa_sta, sa_agi = [int(x or 1) for x in a]
        lv_b, sb_int, sb_sta, sb_agi = [int(x or 1) for x in b]
        src_attrs = {"attr_int": sa_int, "attr_sta": sa_sta, "attr_agi": sa_agi}
        dst_attrs = {"attr_int": sb_int, "attr_sta": sb_sta, "attr_agi": sb_agi}
        if all(v <= 1 for v in src_attrs.values()):
            return {"ok": False, "error": "NO_PROGRESS"}
        cap_b = 10 + (lv_b - 1) * step
        inherited = {k: max(1, int(v * 0.8)) for k, v in src_attrs.items()}
        final = {k: min(cap_b, max(dst_attrs[k], inherited[k]))
                 for k in ("attr_int", "attr_sta", "attr_agi")}
        _db.con.execute(
            "UPDATE pet_owned SET attr_int=1,attr_sta=1,attr_agi=1"
            " WHERE klass=? AND student=? AND pet_id=?",
            (klass or "", student, src))
        _db.con.execute(
            "UPDATE pet_owned SET attr_int=?,attr_sta=?,attr_agi=?"
            " WHERE klass=? AND student=? AND pet_id=?",
            (final["attr_int"], final["attr_sta"], final["attr_agi"],
             klass or "", student, dst))
        _ledger(
            _db, klass, student, "inherit", ref_id=ref,
            detail={"from": src, "to": dst, "rate": 0.8,
                    "fromAttrs": src_attrs, "inherited": inherited,
                    "toAttrs": final, "fromLevel": lv_a, "toLevel": lv_b},
            operator="student")
        _db.con.commit()
    return {"ok": True, "from": src, "to": dst, "rate": 0.8,
            "fromAttrs": {k: 1 for k in src_attrs},
            "inherited": inherited, "toAttrs": final,
            "pet": _pet_info(_db, klass, student, dst),
            "wallet": pet_wallet(_db, klass, student)}


def pet_grant(_db, klass, student, kind, amount=0, pet_id="", operator="teacher",
              reason="", ref="") -> dict:
    """教师补偿：积分 / 碎片 / 蛋 / 指定宠物。

    ★ 7.0.5：``ref`` 是教师端点「发放」那一次的批次号。以前每次随机 uuid，
      重复提交（网络重发、绕过前端防抖）会重复入账。
    """
    student = str(student or "").strip()
    if not student:
        return {"ok": False, "error": "EMPTY"}
    kind = str(kind or "")
    try:
        amount = int(amount or 0)
    except (TypeError, ValueError):
        return {"ok": False, "error": "BAD_AMOUNT"}
    if amount < 0 or amount > 100000:
        return {"ok": False, "error": "BAD_AMOUNT"}
    ref = "grant:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        again = _replay(_db, "grant", ref)
        if again:
            again["wallet"] = pet_wallet(_db, klass, student)
            return again
        _ensure_wallet(_db, klass, student)
        dpts = dshards = deggs = 0
        if kind == "points":
            dpts = amount
        elif kind == "shards":
            dshards = amount
        elif kind == "eggs":
            deggs = amount
        elif kind == "pet":
            if not pet_id or _pet_row(_db, klass, student, pet_id):
                return {"ok": False, "error": "BAD_PET"}
            _db.con.execute(
                "INSERT INTO pet_owned(klass,student,pet_id,level,attr_int,attr_sta,"
                "attr_agi,source,obtained_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (klass or "", student, pet_id, 1, 1, 1, 1, "grant", int(time.time())))
        else:
            return {"ok": False, "error": "BAD_KIND"}
        _db.con.execute(
            "UPDATE pet_wallet SET points=points+?,shards=shards+?,eggs=eggs+?,"
            "updated_at=? WHERE klass=? AND student=?",
            (dpts, dshards, deggs, int(time.time()), klass or "", student))
        _ledger(_db, klass, student, "grant", dpts=dpts, dshards=dshards,
                deggs=deggs, ref_id=ref,
                detail={"kind": kind, "petId": pet_id,
                        "reason": str(reason or "").strip()},
                operator=operator)
        _db.con.commit()
    return {"ok": True, "wallet": pet_wallet(_db, klass, student)}


def pet_overview(_db, klass=None, limit=50) -> dict:
    """教师端班级榜：以**名单**为主表 LEFT JOIN 钱包。

    5.8.4 A6：0 星学生（从没参与过宠物）也必须出现 —— 他们是老师最该
    关注和提醒的一类，旧版 `FROM pet_wallet` 直接把这些人漏掉了。
    5.8.4 A5：limit 上限 200，默认也给到 200，60 人班不再静默截人。
    ★ 6.2.6：上限提到 1000。混班练习 / 本堂全体不锁班级时人源是全校名单
    （实测 10 个班 523 人），200 的上限会把后 323 人静默截掉，屏幕上还写
    「200 人」像全员都在。1000 足够覆盖一个年级，前端用按班筛选 + 限高滚动消化。
    """
    w, args = [], []
    if klass:
        w.append("who.klass=?"); args.append(klass)
    where = (" WHERE " + " AND ".join(w)) if w else ""
    args.append(max(1, min(1000, int(limit or 1000))))
    # 人源 = 名单 ∪ 钱包：名单保证 0 星学生在列，钱包保证"没导入名单但有成绩"
    # 的老班级也不至于整页空白。UNION 天然去重（klass+student+seat 相同才合并，
    # 因此钱包那条 seat 留空，名单里有座位的优先）。
    rows = _db.q.execute(
        "SELECT who.klass,who.student,MAX(who.seat),"
        " COALESCE(w.points,0),COALESCE(w.shards,0),COALESCE(w.eggs,0),"
        " COALESCE(w.equipped_pet_id,''),COUNT(o.id),COALESCE(MAX(o.level),0)"
        " FROM ("
        "   SELECT klass,student,COALESCE(seat,'') AS seat FROM roster"
        "   UNION"
        "   SELECT klass,student,'' AS seat FROM pet_wallet"
        " ) who"
        " LEFT JOIN pet_wallet w ON w.klass=who.klass AND w.student=who.student"
        " LEFT JOIN pet_owned o ON o.klass=who.klass AND o.student=who.student"
        + where + " GROUP BY who.klass,who.student"
        " ORDER BY COALESCE(w.points,0) DESC, who.student ASC LIMIT ?",
        args).fetchall()
    return {"items": [{
        "klass": r[0], "student": r[1], "seat": r[2] or "",
        "points": int(r[3] or 0), "shards": int(r[4] or 0), "eggs": int(r[5] or 0),
        "equippedPetId": r[6] or "", "pets": int(r[7] or 0),
        "maxLevel": int(r[8] or 0),
    } for r in rows]}


def pet_recent_celebrations(_db, klass=None, since=0) -> list:
    """学生端轮询取最近祝贺；since 是客户端上次看到的最大 id。"""
    w, args = ["id>?"], [int(since or 0)]
    if klass:
        w.append("klass=?"); args.append(klass)
    args.append(20)
    rows = _db.q.execute(
        "SELECT id,klass,student,seat_no,pet_id,pet_name,rarity,event,text,created_at"
        " FROM pet_celebrate WHERE " + " AND ".join(w) +
        " ORDER BY id ASC LIMIT ?", args).fetchall()
    return [{
        "id": int(r[0]), "klass": r[1], "student": r[2], "seatNo": int(r[3] or 0),
        "petId": r[4], "petName": r[5] or "", "rarity": r[6] or "",
        "event": r[7] or "", "text": r[8] or "", "ts": int(r[9] or 0),
        "duration": int(_cfg(_db, "celebrate_seconds") or 10),
    } for r in rows]


# ---------------------------------------------------------------------------
# 5.8.4 教师端宠物页：真聚合接口
# ---------------------------------------------------------------------------
def pet_dashboard(_db, klass=None, since=0, limit=1000) -> dict:
    """一次返回指标带 + 学生队列 + 课堂高光，替换旧的"5 请求拼一页"。

    ★ 所有指标按当前作用域（本堂 since / 全部）计算，副行带分母，
      避免把累计数读成"这堂课"。全库 COUNT 走 SQL 聚合，不 N+1。
    """
    klass = str(klass or "").strip()
    since = int(since or 0)
    scope = []
    scope_args = []
    if klass:
        scope.append("klass=?"); scope_args.append(klass)
    if since:
        scope.append("created_at>=?"); scope_args.append(since)
    sw = (" WHERE " + " AND ".join(scope)) if scope else ""
    sw_points = (" WHERE " + " AND ".join(scope + ["delta_points>0"])) if scope \
        else " WHERE delta_points>0"

    # ① 本堂答题所得星 + 获得人数 + 人均
    #    ★ 5.8.4 修复（S5）：获得人数以前用 SUM(delta_points>0) 数的是流水条数，
    #      3 个人的班能显示"5/3 人获得"；发出星还混进了补发和商店兑换。
    #      现在只认"答题所得"（kind=points_in 且 detail 带 qid），人数按人去重。
    ans = scope + ["kind='points_in'", "detail LIKE '%\"qid\":%'"]
    sw_ans = " WHERE " + " AND ".join(ans)
    r = _db.q.execute(
        "SELECT COALESCE(SUM(delta_points),0),COUNT(DISTINCT student)"
        " FROM pet_ledger" + sw_ans, scope_args).fetchone()
    points_out = int(r[0] or 0) if r else 0
    receivers = int(r[1] or 0) if r and len(r) > 1 else 0
    # 非答题入账（补发 / 商店兑换 / 任务奖励）单独统计，副行可解释
    r2 = _db.q.execute(
        "SELECT COALESCE(SUM(delta_points),0) FROM pet_ledger" + sw_points +
        " AND NOT (kind='points_in' AND detail LIKE '%\"qid\":%')",
        scope_args).fetchone()
    points_other = int(r2[0] or 0) if r2 else 0
    # ② 班级图鉴：distinct + 稀有度分布 + 本周新增（按宠物首次获得时间）
    week = int(time.time()) - 7 * 86400
    k_args = ([klass] if klass else [])
    k_sql = "SELECT COUNT(DISTINCT pet_id) FROM pet_owned"
    if klass:
        k_sql += " WHERE klass=?"
    cat_total = int(_db.q.execute(k_sql, k_args).fetchone()[0] or 0)
    rare_rows = _db.q.execute(
        "SELECT pet_id,MAX(obtained_at) FROM pet_owned"
        + (" WHERE klass=?" if klass else "") + " GROUP BY pet_id",
        k_args).fetchall()
    rare_n = shine_n = new_n = 0
    for pid, obtained in rare_rows:
        try:
            rarity = rarity_of(pid)
        except Exception:
            rarity = "normal"
        if rarity == "rare":
            rare_n += 1
        elif rarity == "shine":
            shine_n += 1
        if int(obtained or 0) >= week:
            new_n += 1
    # ③ 待处理：未孵化的蛋 + 兑换后未使用
    egg_row = _db.q.execute(
        "SELECT COALESCE(SUM(eggs),0),SUM(CASE WHEN eggs>0 THEN 1 ELSE 0 END)"
        " FROM pet_wallet" + (" WHERE klass=?" if klass else ""), k_args).fetchone()
    eggs = int(egg_row[0] or 0) if egg_row else 0
    egg_people = int(egg_row[1] or 0) if egg_row else 0
    try:
        pending = len(_db.q.execute(
            "SELECT id FROM shop_purchase WHERE used=0"
            + (" AND klass=?" if klass else ""), k_args).fetchall())
    except Exception:
        pending = 0

    overview = pet_overview(_db, klass, limit)["items"]
    # ★ 5.8.4 修复（S6/S7）：本堂口径统一 ——
    #   · 未参与 = 本堂没有任何流水（旧口径混了"当前星数 0"，与后端不一致）；
    #   · 本堂作用域下队列按"本堂获得星"排序（旧版复用累计 points 排序，
    #     本堂刚加的星排在最后，老师读起来像没生效）。
    # ★ 6.2.6：本堂流水按 (klass, student) 归组 —— 混班时两个班同名学生
    #   不能被算成同一个人（旧版只按 student 分组，同名的会一起标成已参与）。
    session_pts, got_ids = {}, set()
    if klass or since:
        q = ("SELECT klass,student,COALESCE(SUM(delta_points),0),COUNT(*)"
             " FROM pet_ledger WHERE 1=1")
        qa = []
        if klass:
            q += " AND klass=?"; qa.append(klass)
        if since:
            q += " AND created_at>=?"; qa.append(since)
        q += " GROUP BY klass,student"
        for k0, sname, pts, n in _db.q.execute(q, qa).fetchall():
            key = (str(k0 or ""), str(sname))
            session_pts[key] = int(pts or 0)
            if int(n or 0):
                got_ids.add(key)
    for it in overview:
        key = (str(it.get("klass") or ""), str(it.get("student") or ""))
        it["sessionPoints"] = session_pts.get(key, 0)
        # ★ 6.2.6：逐行标出「本堂有没有活动」。以前前端「未参与」筛选按累计
        #   points==0 算，KPI「还没参与」按本堂无流水算 —— 课中两者对不上
        #   （KPI 524 人、点进去只筛出 166 人）。只有本堂口径才带这个字段。
        if since:
            it["sessionActive"] = key in got_ids
    if since:
        overview.sort(key=lambda x: (-x["sessionPoints"], x["student"]))
        idle = [x for x in overview
                if (str(x.get("klass") or ""), str(x.get("student") or "")) not in got_ids]
    else:
        idle = []

    highlights = pet_highlights(_db, klass, since=since, limit=3)
    cfg = pet_config(_db)
    return {
        "metrics": {
            "pointsOut": points_out, "pointsOther": points_other,
            "receivers": receivers,
            "perCapita": round(points_out / receivers, 1) if receivers else 0,
            "rosterTotal": len(overview),
            "idle": len(idle),
            "catalog": cat_total, "rare": rare_n, "shine": shine_n, "newThisWeek": new_n,
            "eggs": eggs, "eggPeople": egg_people, "pending": pending,
        },
        "rows": overview,
        "highlights": highlights,
        "config": cfg,
        "updatedAt": int(time.time()),
        "catalogVersion": len(CATALOG),   # 图鉴条数（原来写 len(cfg)=恒定 17 个配置键）
    }


def pet_student(_db, klass, student, since=0, limit=20) -> dict:
    """教师端点某学生：钱包 + 距盲盒 + 宠物墙 + 羁绊 + 分组流水。

    用 (klass, student) 双键定位，避免两个班同名学生串号（A7）。
    """
    klass = str(klass or "").strip()
    student = str(student or "").strip()
    if not student:
        return {"wallet": _zero_wallet(), "owned": [], "bonds": [],
                "ledger": [], "student": "", "klass": klass}
    wallet = pet_wallet(_db, klass, student)
    owned = pet_owned(_db, klass, student)
    # 羁绊：复用教师端同一套 bond_effective，口径与学生端一致
    try:
        bonds = _db.bond_effective(klass, student)
    except Exception:
        bonds = {}
    ledger = pet_ledger(_db, klass, student, limit, since=since)
    return {
        "student": student, "klass": klass,
        "wallet": wallet, "owned": owned, "bonds": bonds,
        "ledger": ledger,
    }


def pet_highlights(_db, klass=None, since=0, limit=3) -> list:
    """课堂高光：把 pet_celebrate 里已记录的事件（开蛋出稀有宠 / 升级 / 培育成功）露出来。

    ★ 5.8.4 修正：原注释写"羁绊"，但羁绊激活从来不写 pet_celebrate（它是
      抽奖加成，不是事件），前端也没有对应文案 —— 改成实际记录的三类。
    """
    w, args = [], []
    if klass:
        w.append("klass=?"); args.append(klass)
    if since:
        w.append("created_at>=?"); args.append(int(since))
    where = (" WHERE " + " AND ".join(w)) if w else ""
    args.append(max(1, min(10, int(limit or 3))))
    rows = _db.q.execute(
        "SELECT id,student,pet_id,pet_name,rarity,event,text,created_at"
        " FROM pet_celebrate" + where + " ORDER BY id DESC LIMIT ?", args).fetchall()
    return [{
        "id": int(r[0]), "student": r[1] or "",
        "petId": r[2] or "", "petName": r[3] or "",
        "rarity": r[4] or "", "event": r[5] or "", "text": r[6] or "",
        "ts": int(r[7] or 0),
    } for r in rows]

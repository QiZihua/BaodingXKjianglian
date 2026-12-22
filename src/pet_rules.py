# -*- coding: utf-8 -*-
"""5.8.8 宠物经济「内置规则」单一真源（5.8.9 修正碎片↔星折算）。

背景：5.8.7 之前，经济参数、商品、羁绊都能在教师端点开改，各班数值不一样，
出了问题也没法复现（"我这班抽一次怎么是 8 星"）。5.8.8 起全部写死在这里，
教师端只做展示；`pet_set_config` 仍保留给内部/回归测试用，但 HTTP 层已拒绝
教师修改经济字段（见 core/routers/pets.py 的 LOCKED）。

口径（2026-12-16 与老师逐条确认）：
  · A 方案：单题星 + 课堂任务星叠加，一节 10 题上限 20★。
  · 单抽 10★，出蛋 60%，保底 5 抽；碎片 2 = 1★ 的折算价值（只用于星礼包）。
    5.8.8 曾按 18 碎片 = 1★ 定价，与「16 碎片 = 1 抽 = 10★」相差约 11 倍，
    实测被学生当成陷阱商品；5.8.9 改为 2，10★ = 20 碎片，略贵于 16 碎片换 1 抽，
    既不套利，又只作「差几颗星凑一抽」的补差用途。
  · 培养：指定 2★ / 随机 1★·20%；升级 12★ / 6★·30%；等级上限 10。

改数字只改这个文件，再升 `PET_RULES_VERSION`，启动时会把新值同步进老库。
"""
PET_RULES_VERSION = "5.8.9"

# ---------------- 加星 ----------------
POINTS_PER_QUESTION = 1      # 单题星：满分 + 用时 ≤ src/timer.py 的 EGG_LIMIT 秒
# 注：彩蛋门槛只在 src/timer.py 的 EGG_LIMIT 一处定义（7.0.5 删掉了这里
#     同名但从未被读取的 EGG_LIMIT_SECONDS，教师端改用 import，避免两处漂移）。
TASK_STARS_PER_QUESTION = 1  # 下发任务默认总星 = 题数 × 这个数

# ---------------- 抽奖 ----------------
DRAW_COST_STARS = 10
DRAW_EGG_RATE = 0.60
DRAW_PITY = 5
RARITY_RATES = {"normal": 0.55, "rare": 0.33, "shine": 0.12}
DUPLICATE_SHARDS = {"normal": 8, "rare": 16, "shine": 32}
NO_EGG_SHARDS = (4, 8)       # 没出蛋的补偿碎片区间
# ★ 7.0.5：原 FIRST_DRAW_FREE 常量已删 —— 它从未被任何代码读取，教师端配置抽屉
#   却照着它写了「新号首抽免费」，等于对老师承诺了一个不存在的功能。
#   要真做首抽免费，得在 pet_draw 里按 draw_count==0 置 cost=0 并同步改经济账。

# ---------------- 培养 ----------------
TRAIN_COST_SPECIFIC = 2
TRAIN_COST_RANDOM = 1
TRAIN_RANDOM_RATE = 0.20
UPGRADE_COST_SURE = 12
UPGRADE_COST_CHANCE = 6
UPGRADE_CHANCE_RATE = 0.30
ATTR_BASE = 1
ATTR_CAP_STEP = 5
LEVEL_MAX = 10
CELEBRATE_SECONDS = 10

# ---------------- 碎片 ↔ 星 ----------------
SHARD_PER_STAR = 2           # 2 碎片 = 1★（星礼包定价口径，5.8.9 由 18 下调）
SHARD_PER_DRAW = 16          # 盲盒券：16 碎片 = 1 抽（主出口，10★ 等价仍是最优）

# ---------------- 商品（整表内置，教师端只读） ----------------
SHOP = [
    {"sku": "draw_ticket_16", "name": "盲盒兑换券", "kind": "draw_ticket",
     "priceShards": SHARD_PER_DRAW, "limitPer": "3/day", "stock": -1,
     "enabled": True, "payload": {"count": 1}},
    {"sku": "stars_1", "name": "星尘礼包", "kind": "stars",
     "priceShards": SHARD_PER_STAR, "limitPer": "5/day", "stock": -1,
     "enabled": True, "payload": {"points": 1}},
    {"sku": "egg_rare", "name": "稀有宠物蛋", "kind": "egg",
     "priceShards": 48, "limitPer": "1/week", "stock": 20,
     "enabled": True, "payload": {"count": 1}},
    {"sku": "pet_pick", "name": "指定稀有宠物", "kind": "pet",
     "priceShards": 120, "limitPer": "1/user", "stock": 5,
     "enabled": False, "payload": {"petId": ""}},
]

# ---------------- 羁绊（整表内置，教师端只读） ----------------
BONDS = [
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


def defaults() -> dict:
    """喂给 pets.DEFAULTS 的字典（键名照旧，避免老库/老前端读不到）。"""
    return {
        "points_per_question": POINTS_PER_QUESTION,
        "box_cost_stars": DRAW_COST_STARS,
        "box_egg_rate": DRAW_EGG_RATE,
        "box_shard_min": NO_EGG_SHARDS[0],
        "box_shard_max": NO_EGG_SHARDS[1],
        "box_shard_cost": SHARD_PER_DRAW,
        "pity_draws": DRAW_PITY,
        "rarity_rates": dict(RARITY_RATES),
        "duplicate_shards": dict(DUPLICATE_SHARDS),
        "train_cost_specific": TRAIN_COST_SPECIFIC,
        "train_cost_random": TRAIN_COST_RANDOM,
        "train_random_rate": TRAIN_RANDOM_RATE,
        "upgrade_cost_sure": UPGRADE_COST_SURE,
        "upgrade_cost_chance": UPGRADE_COST_CHANCE,
        "upgrade_chance_rate": UPGRADE_CHANCE_RATE,
        "attr_base": ATTR_BASE,
        "attr_cap_step": ATTR_CAP_STEP,
        "level_max": LEVEL_MAX,
        "celebrate_seconds": CELEBRATE_SECONDS,
    }


def expected_pets_per_draw() -> float:
    """展示用：算上保底后每一抽的真实出蛋率（rate=0.6 / pity=5 时约 0.606）。

    第 k 抽成功概率 = 前 k-1 抽全空 × 本抽命中；第 pity 抽必中。
    """
    rate, pity = DRAW_EGG_RATE, DRAW_PITY
    exp_draws = 0.0
    miss = 1.0
    for k in range(1, pity + 1):
        hit = miss * (1.0 if k == pity else rate)
        exp_draws += k * hit
        miss *= (1 - rate)
    return round(1.0 / exp_draws, 3) if exp_draws else rate


def apply_builtin(db) -> dict:
    """把内置值同步进老库（一次性，按 PET_RULES_VERSION 打 flag）。

    只覆盖"定义"：商品价格/限购、羁绊条件与效果、经济参数。
    运行态数据（钱包、库存流水、限购计数）一律不动。

    ★ 7.0：``src/rules_pkg.py`` 随规则包热更一起删掉了 —— 本文件里的常量
      重新成为**唯一真源**，直接执行内置值，不再有"规则包优先"这一层。
    """
    from .teacher.db_parts import features as F
    from .teacher.db_parts import pets as P

    try:
        if db.get_flag("pet_rules_version") == PET_RULES_VERSION:
            return {"ok": True, "applied": False}
    except Exception:  # noqa: BLE001
        pass
    vals = dict(defaults())
    vals.setdefault("access_enabled", P.DEFAULTS.get("access_enabled", True))
    try:
        db.pet_set_config(vals, "builtin")
    except Exception:  # noqa: BLE001
        pass
    try:
        F.shop_set(db, SHOP)
    except Exception:  # noqa: BLE001
        pass
    try:
        F.bond_set(db, BONDS)
    except Exception:  # noqa: BLE001
        pass
    try:
        db.set_flag("pet_rules_version", PET_RULES_VERSION)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "applied": True, "version": PET_RULES_VERSION}


def _apply_builtin_legacy(db) -> dict:
    """5.8.8 的原始实现（仅作参照，已不再被调用）。"""
    from .teacher.db_parts import features as F
    from .teacher.db_parts import pets as P

    try:
        if db.get_flag("pet_rules_version") == PET_RULES_VERSION:
            return {"ok": True, "applied": False}
    except Exception:  # noqa: BLE001
        pass
    vals = dict(defaults())
    vals.setdefault("access_enabled", P.DEFAULTS.get("access_enabled", True))
    try:
        db.pet_set_config(vals, "builtin")
    except Exception:  # noqa: BLE001
        pass
    try:
        F.shop_set(db, SHOP)
    except Exception:  # noqa: BLE001
        pass
    try:
        F.bond_set(db, BONDS)
    except Exception:  # noqa: BLE001
        pass
    try:
        db.set_flag("pet_rules_version", PET_RULES_VERSION)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "applied": True, "version": PET_RULES_VERSION}
# -*- coding: utf-8 -*-
"""5.8.8 宠物经济内置化回归。

守四件事：
1. 新库起来后，`pet_config / 商品 / 羁绊` 与 `src/pet_rules.py` 的常量逐项一致；
2. 老库里被老师改过的数值（如单抽 4★）在版本升级时被内置值覆盖回 10★；
3. 商品表是整表内置：旧的 `stars_10` 之类会被清掉，不会与新表叠加；
4. 接口层写入口已锁（PUT /teacher/pet/config、PUT /teacher/shop、PUT /teacher/bonds
   都返回 LOCKED），老师点保存也不会再把数值改歪。
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.routers import pets as pets_router  # noqa: E402
from core.routers import teacher as teacher_router  # noqa: E402
from src import pet_rules  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def _body(resp):
    return json.loads(bytes(resp.body).decode("utf-8"))


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-588-rules-"))
    db = TeacherDB(str(root / "teacher.db"))
    teacher_router._DB = db
    pets_router._DB = db

    # ---------- 1. 内置值逐项落地 ----------
    cfg = db.pet_config()
    for k, v in pet_rules.defaults().items():
        must(cfg.get(k) == v, "参数 %s 未按内置值落地：%r != %r" % (k, cfg.get(k), v))
    must(cfg["box_cost_stars"] == 10 and cfg["pity_draws"] == 5, cfg)
    must(cfg["rarity_rates"] == pet_rules.RARITY_RATES, cfg["rarity_rates"])

    # 商品：只剩内置四条，旧 stars_10 必须消失
    shop = {x["sku"]: x for x in db.shop_list(False)["items"]}
    must(set(shop) == {s["sku"] for s in pet_rules.SHOP},
         "商品表不是整表内置：%r" % sorted(shop))
    must(shop["draw_ticket_16"]["priceShards"] == 16, shop["draw_ticket_16"])
    must(shop["stars_1"]["priceShards"] == pet_rules.SHARD_PER_STAR, shop["stars_1"])
    must(not shop["pet_pick"]["enabled"], "指定宠物商品应默认停用")

    # 羁绊：五条内置，效果与常量一致
    bonds = {b["name"]: b for b in db.bond_list(False)["items"]}
    must(set(bonds) == {b["name"] for b in pet_rules.BONDS}, sorted(bonds))
    must(bonds["铁甲同盟"]["effect"]["pity"] == -1, bonds["铁甲同盟"])

    # 展示用出蛋率是个合理数（含保底约 0.61）
    rate = pet_rules.expected_pets_per_draw()
    must(0.55 <= rate <= 0.70, "出蛋率展示值异常：%r" % rate)

    # ---------- 2. 老库脏数据被覆盖 ----------
    db.pet_set_config({"box_cost_stars": 4, "pity_draws": 3}, "teacher")
    must(db.pet_config()["box_cost_stars"] == 4, "预置脏数据失败")
    db.set_flag("pet_rules_version", "")          # 模拟从 5.8.7 升上来
    r = pet_rules.apply_builtin(db)
    must(r.get("applied"), "版本号变了却没重新同步：%r" % r)
    must(db.pet_config()["box_cost_stars"] == 10, "升级后仍是老师改过的 4★")
    must(db.pet_config()["pity_draws"] == 5, "升级后保底未复位")
    # 幂等：同版本再跑一次不重复写
    must(not pet_rules.apply_builtin(db).get("applied"), "同版本重复同步")

    # ---------- 3. 接口层写入口锁死 ----------
    resp = pets_router.teacher_pet_config_put({"box_cost_stars": 4})
    body = _body(resp)
    must(resp.status_code == 400 and body["error"]["code"] == "LOCKED", body)
    must(db.pet_config()["box_cost_stars"] == 10, "LOCKED 之后数值仍被改动")

    resp = teacher_router.teacher_shop_set(
        {"items": [{"sku": "x", "name": "白给", "kind": "stars",
                    "priceShards": 1, "payload": {"points": 99}}]})
    body = _body(resp)
    must(resp.status_code == 400 and body["error"]["code"] == "LOCKED", body)
    must("x" not in {i["sku"] for i in db.shop_list(False)["items"]},
         "商品写入口没锁住")

    resp = teacher_router.teacher_bonds_set({"rules": []})
    body = _body(resp)
    must(resp.status_code == 400 and body["error"]["code"] == "LOCKED", body)
    must(len(db.bond_list(False)["items"]) == len(pet_rules.BONDS), "羁绊被清空")

    # ---------- 4. 读取接口仍然正常（只读展示要用） ----------
    must(teacher_router.teacher_shop().get("ok"), "商品读取坏了")
    must(teacher_router.teacher_bonds().get("ok"), "羁绊读取坏了")
    must(pets_router.teacher_pet_config().get("ok"), "参数读取坏了")

    # ---------- 5. 5.8.9：碎片 ↔ 星折算不再自杀 ----------
    # 5.8.8 是 18 碎片 = 1★，而 16 碎片能直接买 1 抽（10★），差 11 倍；
    # 5.8.9 改 2 碎片 = 1★，并且守住"碎片换星再抽"永远比"直接买券"贵，
    # 否则学生会把碎片绕一圈换星，商店的盲盒券就废了。
    must(pet_rules.SHARD_PER_STAR == 2, pet_rules.SHARD_PER_STAR)
    must(pet_rules.SHOP[1]["sku"] == "stars_1"
         and pet_rules.SHOP[1]["priceShards"] == 2, pet_rules.SHOP[1])
    stars_via_shards = pet_rules.DRAW_COST_STARS * pet_rules.SHARD_PER_STAR
    must(stars_via_shards >= pet_rules.SHARD_PER_DRAW,
         "碎片换星再抽比买券便宜，出现套利：%d < %d"
         % (stars_via_shards, pet_rules.SHARD_PER_DRAW))
    must(pet_rules.SHARD_PER_DRAW == 16, pet_rules.SHARD_PER_DRAW)
    must(sum(1 for s in pet_rules.SHOP if s["enabled"]) == 3, "启用商品数变了")
    must([s for s in pet_rules.SHOP if s["sku"] == "pet_pick"][0]["priceShards"] == 120,
         "指定稀有宠物价格被改")
    # 老库若还留着 5.8.8 的 18，也要被版本号重刷掉
    db.set_flag("pet_rules_version", "5.8.8")
    must(pet_rules.apply_builtin(db).get("applied"), "版本号前进没触发重刷")
    shop_now = {x["sku"]: x for x in db.shop_list(False)["items"]}
    must(shop_now["stars_1"]["priceShards"] == 2, shop_now["stars_1"])

    print("OK 588: 经济参数/商品/羁绊内置，写入口已锁，老库可自动复位")


if __name__ == "__main__":
    main()

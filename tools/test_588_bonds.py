# -*- coding: utf-8 -*-
"""5.8.8 羁绊功能实证（不是"配置能存"而是"凑齐后真的改变结算"）。

5.8.4 曾出现过：羁绊只在展示层统计，抽奖结算从不叠加 —— 挂了蛋率羁绊、
把蛋率设成 0，抽 3 次仍然只出保底那一颗。所以这里不测"能不能保存"，
只测四件事：
1. 5 条内置羁绊要求里的 pet_id 都在 60 只图鉴中（否则永远激活不了）；
2. 凑齐所需宠物 → 命中；少一只 → 不命中（不多给）；
3. 蛋率加成真的进了抽奖：蛋率 0 时无羁绊 0 蛋、有羁绊必出蛋；
4. 保底 −1 真的提前一抽，碎片 +1 真的多发一片，且不越上限。
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import pet_rules  # noqa: E402
from src.pet_catalog import CATALOG  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402

K = "测试班"
IDS = {c["id"] for c in CATALOG}


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def give(db, who, pets):
    """走教师补偿接口塞宠物（绕过抽奖随机性，等价于老师补发）。"""
    for pid in pets:
        r = db.pet_grant(K, who, "pet", 0, pid, "test")
        must(r.get("ok"), "补发 %s 给 %s 失败：%r" % (pid, who, r))


def main():
    # ---------- 1. 需求里的宠物必须都存在 ----------
    for bond in pet_rules.BONDS:
        for pid in (bond["requirement"].get("pets") or []):
            must(pid in IDS, "羁绊「%s」引用了图鉴里没有的宠物：%s" % (bond["name"], pid))
        rar = bond["requirement"].get("rarity")
        if rar:
            have = sum(1 for c in CATALOG if c["rarity"] == rar)
            must(have >= int(bond["requirement"].get("count") or 1),
                 "羁绊「%s」需要的 %s 只有 %d 只" % (bond["name"], rar, have))

    root = Path(tempfile.mkdtemp(prefix="xk-588-bond-"))
    db = TeacherDB(str(root / "teacher.db"))

    # ---------- 2. 凑齐才激活 ----------
    must(db.bond_effective(K, "甲")["active"] == [], "没有宠物却激活了羁绊")

    give(db, "甲", ["animal_02", "animal_03"])
    must(db.bond_effective(K, "甲")["active"] == [], "只给 2 只就激活了同侪之谊")
    give(db, "甲", ["animal_04"])
    eff = db.bond_effective(K, "甲")
    must("同侪之谊" in [b["name"] for b in eff["active"]],
         "凑齐 3 只没激活同侪之谊：%r" % eff)
    must(eff.get("shards") == 1, "同侪之谊碎片加成没汇总到顶层：%r" % eff)

    shine = [c["id"] for c in CATALOG if c["rarity"] == "shine"][:3]
    give(db, "乙", shine[:2])
    must("星辉收藏" not in [b["name"] for b in db.bond_effective(K, "乙")["active"]],
         "只有 2 只闪光就激活了星辉收藏")
    give(db, "乙", shine[2:3])
    must("星辉收藏" in [b["name"] for b in db.bond_effective(K, "乙")["active"]],
         "3 只闪光没激活星辉收藏")

    # 停用后立刻失效（老师关掉就不该再加成），改回来再验一次
    db.bond_set([dict(b, enabled=False) for b in pet_rules.BONDS])
    must(db.bond_effective(K, "甲")["active"] == [], "羁绊全停用后仍然激活")
    db.bond_set(list(pet_rules.BONDS))
    must(db.bond_effective(K, "甲")["active"], "羁绊重新启用后没恢复")

    # ---------- 3. 蛋率加成真的进抽奖 ----------
    # 蛋率设 0、保底设到 999：没有随机出蛋、也没有保底兜底，只剩羁绊能给蛋
    give(db, "丙", ["plant_02", "plant_03", "plant_07"])       # 萌芽小队 +5%
    # 单抽价最低 1★（内核不允许 0），测试里用 1★ 把随机出蛋和保底都关掉
    # ★ 7.1.0：pity_draws 从 99 提到 999。抽数提到 120 之后，保底 99 会在第 99 抽
    #   必给一颗蛋，把"无羁绊 0 蛋"的对照直接打破（实测出了 1 颗）——保底不是羁绊，
    #   不能让它混进这条断言里。
    r = db.pet_set_config({"box_egg_rate": 0.0, "pity_draws": 999,
                           "box_cost_stars": 1}, "test")
    must(r.get("ok"), "测试预置失败：%r" % r)
    db.pet_grant(K, "丙", "points", 400, "", "test")
    # ★ 7.1.0：抽数从 30 提到 120。5% 蛋率下 30 抽全不出蛋的概率是 0.95^30 ≈ 21% ——
    #   这不是产品缺陷，是样本太小：门禁会以 ~1/5 的概率红一次（7.1.0 实测撞到过）。
    #   120 抽下全不出的概率 ≈ 0.2%，断言「羁绊生效必出蛋」才站得住。
    #   没有放宽断言，只是把样本量补到能支撑这条断言。
    N_DRAW = 120
    eggs_bond = sum(1 for _ in range(N_DRAW) if db.pet_draw(K, "丙", "stars")["egg"])
    must(eggs_bond > 0,
         "挂了 5%% 蛋率羁绊、蛋率设 0，%d 抽仍一颗都不出（羁绊没进结算）" % N_DRAW)

    db.pet_grant(K, "丁", "points", 400, "", "test")            # 丁 无羁绊
    eggs_none = sum(1 for _ in range(N_DRAW) if db.pet_draw(K, "丁", "stars")["egg"])
    must(eggs_none == 0, "没有羁绊却出了 %d 颗蛋（加成串人）" % eggs_none)

    # ---------- 4. 保底 −1 与碎片 +1 ----------
    give(db, "戊", ["mecha_01", "mecha_02", "mecha_03"])        # 铁甲同盟 保底 −1
    db.pet_set_config({"box_egg_rate": 0.0, "pity_draws": pet_rules.DRAW_PITY,
                       "box_cost_stars": 1}, "test")
    db.pet_grant(K, "戊", "points", 400, "", "test")
    seq = [db.pet_draw(K, "戊", "stars") for _ in range(pet_rules.DRAW_PITY)]
    must(not seq[0]["egg"], "第 1 抽就保底了，口径不对")
    must(seq[pet_rules.DRAW_PITY - 2]["egg"],
         "铁甲同盟没把保底提前到第 %d 抽：%r"
         % (pet_rules.DRAW_PITY - 1, [x["egg"] for x in seq]))

    give(db, "己", ["stationery_01", "stationery_02"])          # 同桌的你 碎片 +1
    # 单抽价最低 1★（内核不允许 0），测试里用 1★ 把随机出蛋和保底都关掉
    r = db.pet_set_config({"box_egg_rate": 0.0, "pity_draws": 99,
                           "box_cost_stars": 1}, "test")
    must(r.get("ok"), "测试预置失败：%r" % r)
    db.pet_grant(K, "己", "points", 400, "", "test")
    gains = [db.pet_draw(K, "己", "stars")["shards"] for _ in range(12)]
    must(min(gains) >= pet_rules.NO_EGG_SHARDS[0] + 1,
         "同桌的你碎片 +1 没生效：%r" % gains)
    must(max(gains) <= pet_rules.NO_EGG_SHARDS[1] + 3,
         "碎片加成没有夹上限：%r" % gains)

    # ---------- 5. 学生端能读到（面板要展示） ----------
    ov = db.pet_student(K, "甲")
    bonds = ov.get("bonds") or {}
    must(isinstance(bonds, dict) and bonds.get("active"),
         "教师端 pet_student 没带出已激活羁绊：%r" % bonds)

    # 学生端轮询带货的羁绊清单：必须带 ownedCount/requiredCount/pets 格子，
    # 否则「任意 3 只闪光」这类稀有度羁绊在面板上永远显示 0/3（明明已生效）
    from src.teacher.server import TeacherServer

    class _Stub:
        pass

    stub = _Stub()
    stub.db = db
    data = TeacherServer._feature_state_for(stub, K, "乙")
    shine_row = next((b for b in data["bonds"] if b["bondId"] == "bond_shine"), None)
    must(shine_row is not None, "学生端羁绊清单里没有星辉收藏：%r" % data["bonds"])
    must(shine_row["active"] is True, "星辉收藏已生效但 active 是 False：%r" % shine_row)
    must(shine_row["requiredCount"] == 3 and shine_row["ownedCount"] == 3,
         "稀有度羁绊的收集进度不对：%r" % shine_row)
    must(len(shine_row["pets"]) == 3 and all(x["owned"] for x in shine_row["pets"]),
         "稀有度羁绊的格子没按已拥有填满：%r" % shine_row["pets"])

    animal_row = next((b for b in data["bonds"] if b["bondId"] == "bond_animal"), None)
    must(animal_row and animal_row["requiredCount"] == 3, "指定宠物羁绊格子数不对")

    print("OK bonds: 5 条内置羁绊均可激活，蛋率/保底/碎片三项加成真正进入结算，"
          "学生端收集进度与激活态一致")


if __name__ == "__main__":
    main()
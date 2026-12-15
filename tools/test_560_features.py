# -*- coding: utf-8 -*-
"""5.6.0 回归：课堂任务 / 碎片商店 / 宠物羁绊数据层。"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402


def main():
    d = TeacherDB(Path(tempfile.mkdtemp()) / "features.db")

    # ---------- A. 课堂任务：建任务 → 交卷达成 → 幂等领取发奖 ----------
    r = d.task_create("26", "correct_n", "做对两题", 2, 3, 5, 1,
                      "all", "task-correct")
    assert r["ok"] and r["taskId"] == "task-correct"
    assert d.task_create("26", "correct_n", "重复", 1, task_id="task-correct")["error"] == "DUPLICATE"
    assert any(x["taskId"] == "task-correct" for x in d.task_list("26", True)["items"])

    for qid in (101, 102):
        assert d.add({"klass": "26", "student": "甲", "qid": qid,
                      "score": 10, "total": 10, "rid": "f-%d" % qid},
                     "172.16.15.3") is True
        d.task_report("26", "甲", qid, True, 1, 100)
    prog = [x for x in d.task_progress("26")["items"]
            if x["taskId"] == "task-correct" and x["student"] == "甲"]
    assert prog and prog[0]["done"] and prog[0]["progress"] >= 2

    before = d.pet_wallet("26", "甲")
    c1 = d.task_claim("26", "甲", "task-correct")
    assert c1["ok"] and not c1.get("duplicate")
    after = d.pet_wallet("26", "甲")
    assert (after["points"] - before["points"], after["shards"] - before["shards"],
            after["eggs"] - before["eggs"]) == (3, 5, 1)
    c2 = d.task_claim("26", "甲", "task-correct")
    assert c2["ok"] and c2.get("duplicate")
    assert d.pet_wallet("26", "甲") == after

    # 连续全对 / 指定题 / 未达成拒绝
    d.task_create("26", "streak", "连对三题", 3, 1, 0, 0, '["乙"]', "task-streak")
    # streak 参数恒为 0，判定完全由 reports 内部连续全对计数驱动
    d.task_report("26", "乙", 201, True, 0, 100)
    assert d.task_claim("26", "乙", "task-streak")["error"] == "NOT_ACHIEVED"
    for qid in (201, 202, 203):
        assert d.add({"klass": "26", "student": "乙", "qid": qid,
                      "score": 10, "total": 10, "rid": "f-%d" % qid},
                     "172.16.15.3") is True
        d.task_report("26", "乙", qid, True, 0, 100)
    assert d.task_claim("26", "乙", "task-streak")["ok"]
    d.task_create("26", "question", "攻克难题", 999, 2, 0, 0, "all", "task-q")
    d.task_report("26", "甲", 998, False, 0, 50)
    assert d.task_claim("26", "甲", "task-q")["error"] == "NOT_ACHIEVED"
    d.task_report("26", "甲", 999, True, 1, 100)
    assert d.task_claim("26", "甲", "task-q")["ok"]
    assert len(d.task_end_class("26")["ended"]) == 3
    assert d.task_list("26", True)["items"] == []
    assert len(d.task_list("26", False)["items"]) == 3

    # ---------- B. 碎片商店：余额不足 → 购买 → 使用 → 限购 ----------
    # ★ 5.8.0 起商店改成「先买进背包、点使用才发货」：
    #   shop_buy 只扣碎片并记一条 used=0 的兑换单，发货在 shop_use。
    s = d.shop_set([{"sku": "draw-1", "name": "抽卡券", "kind": "draw_ticket",
                     "priceShards": 5, "limitPer": "1/day", "stock": 3,
                     "payload": {"count": 2}}])
    assert s["ok"] and s["count"] == 1
    assert d.shop_list()["items"][0]["sku"] == "draw-1"
    # ★ 5.8.4：task_end_class 现在会自动结算未领奖励，乙可能已经拿到碎片；
    #   先把钱包归零，让"余额不足"这条用例保持干净可判。
    d.con.execute("UPDATE pet_wallet SET points=0,shards=0,eggs=0"
                  " WHERE klass='26' AND student='乙'")
    d.con.commit()
    assert d.shop_buy("26", "乙", "draw-1")["error"] == "NOT_ENOUGH"
    d.pet_grant("26", "乙", "shards", 20, "", "test")
    b = d.shop_buy("26", "乙", "draw-1")
    assert b["ok"], "购买应成功：%r" % (b,)
    assert d.pet_wallet("26", "乙")["shards"] == 15, "应扣 5 碎片"
    assert d.pet_wallet("26", "乙")["drawCount"] == 0, "未使用前不应发货"
    # 待使用列表里能拿到兑换单
    pend = d.shop_pending("26", "乙")
    items = pend.get("items") or []
    assert len(items) == 1, "应有一条待使用兑换单：%r" % (items,)
    u = d.shop_use("26", "乙", items[0]["id"])
    assert u["ok"], "使用应成功：%r" % (u,)
    assert d.pet_wallet("26", "乙")["drawCount"] == 2, "使用后才发 2 张券"
    # 重复使用只发一次
    again = d.shop_use("26", "乙", items[0]["id"])
    assert again.get("ok") and d.pet_wallet("26", "乙")["drawCount"] == 2
    assert d.shop_buy("26", "乙", "draw-1")["error"] == "LIMIT"
    led = d.pet_ledger("26", "乙", limit=100)
    assert sum(1 for x in led if x["kind"] == "shop_buy") == 1

    d.shop_set([{"sku": "egg-1", "name": "蛋", "kind": "egg",
                 "price_shards": 1, "stock": 1}])
    assert d.shop_buy("26", "乙", "egg-1")["ok"]
    assert d.shop_buy("26", "丙", "egg-1")["error"] == "NO_STOCK"

    # ---------- C. 羁绊：拥有指定宠物后生效 ----------
    rules = [{"bondId": "b-pets", "name": "宠物羁绊",
              "requirement": {"pets": ["animal_01"]},
              "effect": {"shards": 1, "egg_rate": 0.05, "pity": -1}},
             {"bondId": "b-rare", "name": "稀有羁绊",
              "requirement": {"rarity": "rare", "count": 1},
              "effect": {"shards": 2}}]
    assert d.bond_set(rules)["ok"]
    assert len(d.bond_list()["items"]) == 2
    assert d.bond_effective("26", "丙")["active"] == []
    d.pet_grant("26", "丙", "pet", 0, pet_id="animal_01")
    eff = d.bond_effective("26", "丙")
    assert (eff["shards"], eff["egg_rate"], eff["pity"]) == (3, 0.05, -1), eff
    assert {x["bondId"] for x in eff["active"]} == {"b-pets", "b-rare"}

    # 5.6.0 回归：同一秒内连续购买不得撞唯一约束（早期版本
    # UNIQUE(sku,klass,student,created_at) 会让第 2 次购买抛 IntegrityError）
    d.shop_set([{"sku": "lim1", "name": "限购测试", "kind": "stars",
                 "priceShards": 10, "limitPer": "3/day", "stock": -1, "enabled": 1}])
    d.pet_grant("26", "丁", "shards", 200)
    oks = []
    for _ in range(5):
        try:
            oks.append(bool(d.shop_buy("26", "丁", "lim1").get("ok")))
        except Exception as exc:  # noqa: BLE001
            raise AssertionError("连续购买抛异常（唯一约束未移除）: %r" % (exc,))
    assert oks == [True, True, True, False, False], \
        "限购 3/day 应前 3 次成功、后 2 次 LIMIT，实测 %r" % oks

    print("test_560_features OK")


if __name__ == "__main__":
    main()


def test_seed_and_replace():
    """5.6.0 默认播种 + 整表替换语义。

    1. 新库自动有 4 商品 / 5 羁绊（开箱即用）
    2. 老师删到只剩 1 件，保存后库里就只剩 1 件（不是 upsert 残留）
    3. 清空重开库不会把默认配置又长回来（flag 守着）
    4. 删空（空列表）等于全部清空
    """
    import os
    import tempfile
    from src.teacher.db import TeacherDB

    p = os.path.join(tempfile.mkdtemp(prefix="xk-seed-"), "t.db")
    d = TeacherDB(p)
    assert len(d.shop_list(False)["items"]) == 4, "首装应有 4 件默认商品"
    assert len(d.bond_list(False)["items"]) == 5, "首装应有 5 条默认羁绊"
    assert d.get_flag("features_seeded") == "1"

    # 整表替换：只留 1 件 → 其余必须被删除
    d.shop_set([{"sku": "only", "name": "唯一商品", "kind": "stars",
                 "priceShards": 5, "limitPer": "", "stock": -1}])
    skus = [x["sku"] for x in d.shop_list(False)["items"]]
    assert skus == ["only"], "整表替换失败，残留旧商品：%r" % skus

    # 空列表 → 全部清空
    d.shop_set([])
    assert d.shop_list(False)["items"] == [], "空列表应清空全部"
    d.bond_set([])
    assert d.bond_list(False)["items"] == [], "空列表应清空全部羁绊"

    # 清空后重开库：flag 已在，不再播种
    d2 = TeacherDB(p)
    assert d2.shop_list(False)["items"] == [], "清空后重开又自动播种了"
    assert d2.bond_list(False)["items"] == [], "清空后重开又自动播种了"

    print("OK seed/replace: 首装默认 4+5 / 整表替换 / 清空不复活")


if __name__ == "__main__":
    main()
    test_seed_and_replace()


def test_assign_bound_task():
    """5.7.0 方案 B：任务绑定下发批次。

    判定只统计"这批下发的题 + 下发之后交的卷"：
    1. 交非下发的题不计进度
    2. 交下发内的题才计
    3. 达到目标才标记完成
    4. 换一批下发后，旧任务不再吃新批次的成绩
    """
    import os
    import tempfile
    from src.teacher.db import TeacherDB

    d = TeacherDB(os.path.join(tempfile.mkdtemp(prefix="xk-bind-"), "t.db"))
    K, S = "绑定班", "甲"
    d.assign_set([301001, 301002, 301003], K, 600)
    b = d.assign_get()
    d.task_create(K, "correct_n", "答对2题", 2,
                  reward_points=3, reward_shards=5, assign_ts=b["ts"])

    def feed(qid, ts):
        d.add({"type": "report", "klass": K, "student": S, "host": "pc1",
               "qid": qid, "subject": "word", "score": 10, "total": 10,
               "ts": ts, "demo": 0}, "127.0.0.1")
        d.task_report(K, S, qid, True, 0, 100)

    def prog():
        it = [x for x in d.task_progress(K)["items"] if x["student"] == S]
        return (it[0]["progress"], it[0]["done"]) if it else (0, False)

    feed(999999, int(b["ts"]) + 1)
    assert prog() == (0, False), "非下发题不该计入进度：%r" % (prog(),)
    feed(301001, int(b["ts"]) + 2)
    assert prog() == (1, False), "交 1 道下发题应进度 1：%r" % (prog(),)
    feed(301002, int(b["ts"]) + 3)
    assert prog() == (2, True), "交满 2 道下发题应达成：%r" % (prog(),)

    # 换一批：旧任务吃掉的是旧批次成绩，已达成不撤销，但新批次不再计入旧任务
    d.assign_set([301010, 301011], K, 600)
    feed(301010, int(b["ts"]) + 4)
    it = [x for x in d.task_progress(K)["items"] if x["student"] == S]
    assert it[0]["progress"] == 2 and it[0]["done"], \
        "换批次后旧任务进度被新批次污染：%r" % (it[0],)

    print("OK assign-bound task: 非下发题不计 / 下发题计入 / 换批次不串")


if __name__ == "__main__":
    main()
    test_seed_and_replace()
    test_assign_bound_task()

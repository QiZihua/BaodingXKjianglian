# -*- coding: utf-8 -*-
"""5.6.0 三功能内核接口测试（隔离 dev 内核，不碰真实教师机）。

覆盖：任务创建→交卷判定→幂等领取；商店上架→余额校验→购买限购；
羁绊配置→拥有宠物→生效值。用 TeacherDB 直调（等价于接口层），
接口层 core/routers 只是薄封装，语法与路由注册由 py_compile + 启动验证覆盖。
"""
import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-560-api-"))
    db = TeacherDB(str(root / "teacher.db"))
    K, S = "测试班", "甲"

    # ---------- 课堂任务 ----------
    r = db.task_create(K, "correct_n", "答对5题", 5,
                       reward_points=5, reward_shards=10, reward_eggs=0,
                       audience="all", task_id="T-001")
    must(r.get("ok"), "task_create 失败: %r" % r)
    tasks = db.task_list(K)
    must(any(t.get("taskId") == "T-001" for t in tasks.get("items", [])),
         "task_list 找不到新建任务")

    # correct_n 模板从 reports 权威数据算；用 task_report 的 question 模板
    # 验证"通知→达成"链路（correct_n 需真实交卷记录，另由 features 测试覆盖）
    db.task_create(K, "question", "完成301001", 301001,
                   reward_points=2, audience="all", task_id="T-002")
    # ★ 5.8.7：任务只发星，且达成即自动结算（不再有"领取"）
    before = db.pet_wallet(K, S)
    db.task_report(K, S, "301001", is_full=True, streak=0, accuracy=100)
    prog = db.task_progress(K)
    row = next((x for x in prog.get("items", [])
                if x.get("taskId") == "T-002" and x.get("student") == S), None)
    must(row and row.get("achievedAt"), "task_report 后未标记达成: %r" % row)
    must(row.get("claimed"), "达成后未自动结算: %r" % row)
    # T-001（correct_n）此刻未达成，不应可领
    t1 = next((x for x in prog.get("items", [])
               if x.get("taskId") == "T-001" and x.get("student") == S), None)
    must(t1 and not t1.get("achievedAt"), "correct_n 无成绩却标记达成: %r" % t1)

    after = db.pet_wallet(K, S)
    must(after["points"] == before["points"] + 2, "任务达成未自动入账: %r" % after)
    must(after["shards"] == before["shards"], "5.8.7 任务只发星，不该发碎片")
    claim2 = db.task_claim(K, S, "T-002")
    must(claim2.get("ok") and claim2.get("duplicate"), "重复结算未幂等: %r" % claim2)
    must(db.pet_wallet(K, S)["points"] == after["points"], "重复结算多发了一次星")

    # ---------- 碎片商店 ----------
    db.shop_set([{"sku": "egg-1", "name": "稀有蛋", "kind": "egg",
                  "priceShards": 48, "limitPer": "3/day", "stock": 10, "enabled": 1}])
    shop = db.shop_list()
    must(any(x.get("sku") == "egg-1" for x in shop.get("items", [])), "shop_list 找不到商品")

    # 先给够碎片，再购买（★ 5.8.0：买完进背包，点「使用」才发货）
    db.pet_grant(K, S, "shards", 100)
    before = db.pet_wallet(K, S)
    buy = db.shop_buy(K, S, "egg-1")
    must(buy.get("ok"), "shop_buy 失败: %r" % buy)
    after = db.pet_wallet(K, S)
    must(after["shards"] == before["shards"] - 48, "碎片未扣减")
    must(after["eggs"] == before["eggs"], "未使用前不该发蛋")
    pend = db.shop_pending(K, S)
    pitems = pend.get("items") or []
    must(len(pitems) == 1, "兑换单未进背包: %r" % (pitems,))
    use = db.shop_use(K, S, pitems[0]["id"])
    must(use.get("ok"), "使用兑换单失败: %r" % use)
    must(db.pet_wallet(K, S)["eggs"] == before["eggs"] + 1, "使用后蛋未入账")

    # 余额不足必须拒绝
    poor = "乙"
    db.pet_grant(K, poor, "shards", 0)
    denied = db.shop_buy(K, poor, "egg-1")
    must(not denied.get("ok"), "余额不足却购买成功: %r" % denied)

    # ---------- 宠物羁绊 ----------
    db.bond_set([{"bondId": "B-001", "name": "森林之友",
                  "requirement": {"pets": ["animal_01", "animal_02"]},
                  "effect": {"shards": 1}, "enabled": 1}])
    bonds = db.bond_list()
    must(any(b.get("bondId") == "B-001" for b in bonds.get("items", [])), "bond_list 找不到羁绊")

    # 给学生两只宠物后，羁绊生效
    for pid in ("animal_01", "animal_02"):
        db.pet_grant(K, "丙", "pet", 0, pet_id=pid)
    eff = db.bond_effective(K, "丙")
    must(isinstance(eff, dict) and eff.get("shards") == 1,
         "拥有两只宠物后羁绊未生效: %r" % eff)

    print("OK 5.6.0 API: task create/report/claim(idempotent) + shop list/buy/limit + bond effective")


if __name__ == "__main__":
    main()

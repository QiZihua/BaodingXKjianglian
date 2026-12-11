# -*- coding: utf-8 -*-
"""5.6.0 学生端 TCP op 分发回归：feature_state / claim_task / buy。

学生端链路是 HTTP 路由 → reporter.pet_op（TCP）→ TeacherServer._on_pet_op，
本测试直接调 _on_pet_op 验证分发与幂等，不起网络（等价于协议层）。
"""
import asyncio
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["XK_MODE"] = "teacher"

from src import config  # noqa: E402

config.set_mode("teacher")

from src.teacher.db import TeacherDB  # noqa: E402
from src.teacher.server import TeacherServer  # noqa: E402


def main():
    db = TeacherDB(os.path.join(tempfile.mkdtemp(prefix="xk-560-op-"), "t.db"))
    K, S = "测试班", "甲"
    db.task_create(K, "question", "完成301001", 301001,
                   reward_points=2, reward_shards=3, audience="all", task_id="T1")
    db.shop_set([{"sku": "ticket", "name": "盲盒券", "kind": "draw_ticket",
                  "priceShards": 16, "limitPer": "3/day", "stock": -1, "enabled": 1}])
    db.bond_set([{"bondId": "B1", "name": "森林之友",
                  "requirement": {"pets": ["animal_01", "animal_02"]},
                  "effect": {"shards": 1}, "enabled": 1}])
    db.pet_grant(K, S, "shards", 100)

    srv = TeacherServer("", db_obj=db)

    def op(msg):
        return asyncio.run(srv._on_pet_op({"type": "pet_op", **msg}, "127.0.0.1"))

    # 1. feature_state 三块只读数据
    res = op({"klass": K, "student": S, "action": "feature_state"}).get("result", {})
    assert res.get("ok"), "feature_state 失败: %r" % res
    assert len(res.get("tasks", [])) == 1, "任务应 1 条"
    assert len(res.get("shop", [])) == 1, "商品应 1 条"
    assert len(res.get("bonds", [])) == 1, "羁绊应 1 条"
    assert res["tasks"][0]["target"] == 301001, "题号被截断: %r" % res["tasks"][0]

    # 2. 未达成不可领
    bad = op({"klass": K, "student": S, "action": "claim_task", "taskId": "T1"}).get("result", {})
    assert not bad.get("ok"), "未达成却领取成功: %r" % bad

    # 3. 交卷达成 → 领取发奖
    db.task_report(K, S, "301001", is_full=True, streak=0, accuracy=100)
    before = db.pet_wallet(K, S)
    r1 = op({"klass": K, "student": S, "action": "claim_task", "taskId": "T1"}).get("result", {})
    assert r1.get("ok"), "领取失败: %r" % r1
    after = db.pet_wallet(K, S)
    assert after["points"] == before["points"] + 2, "星未入账"
    assert after["shards"] == before["shards"] + 3, "碎片未入账"

    # 4. 幂等：重复领取不重复发
    r2 = op({"klass": K, "student": S, "action": "claim_task", "taskId": "T1"}).get("result", {})
    assert r2.get("ok") and r2.get("duplicate"), "重复领取未幂等: %r" % r2
    assert db.pet_wallet(K, S)["shards"] == after["shards"], "重复领取重复发了奖"

    # 5. 商店购买：先扣碎片进背包，点「使用」才发货（5.8.1 起）
    pre = db.pet_wallet(K, S)
    b = op({"klass": K, "student": S, "action": "buy", "sku": "ticket"}).get("result", {})
    assert b.get("ok"), "购买失败: %r" % b
    post = db.pet_wallet(K, S)
    assert post["shards"] == pre["shards"] - 16, "碎片未按 16 扣减"
    assert post["drawCount"] == pre["drawCount"], "未使用前不该发货"
    pend = db.shop_pending(K, S).get("items") or []
    assert pend, "兑换单未进背包"
    u = op({"klass": K, "student": S, "action": "shop_use",
            "purchaseId": pend[0]["id"]}).get("result", {})
    assert u.get("ok"), "使用失败: %r" % u
    assert db.pet_wallet(K, S)["drawCount"] == pre["drawCount"] + 1, "盲盒券未发货"

    # 6. 余额不足拒绝
    db.pet_grant(K, "乙", "shards", 0)
    poor = op({"klass": K, "student": "乙", "action": "buy", "sku": "ticket"}).get("result", {})
    assert not poor.get("ok"), "余额不足却购买成功: %r" % poor

    # 7. 羁绊激活态
    for pid in ("animal_01", "animal_02"):
        db.pet_grant(K, "丙", "pet", 0, pet_id=pid)
    bonds = op({"klass": K, "student": "丙", "action": "feature_state"}).get("result", {}).get("bonds", [])
    assert bonds and bonds[0].get("active") is True, "拥有两只宠物后羁绊未激活: %r" % bonds

    # 8. 未知 action 仍拒绝（不误放行）
    unk = op({"klass": K, "student": S, "action": "hack"}).get("result", {})
    assert not unk.get("ok") and unk.get("error") == "BAD_ACTION", "未知 action 未拒绝: %r" % unk

    print("OK 5.6.0 op dispatch: feature_state / claim_task(幂等) / buy(扣费+余额校验) / bond")


if __name__ == "__main__":
    main()

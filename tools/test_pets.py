# -*- coding: utf-8 -*-
"""5.3.10 宠物系统回归：入账 / 盲盒 / 培养 / 80% 继承 / 操作权限 / TCP。"""
import asyncio
import json
import sys
from unittest.mock import patch
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402
from src.teacher.server import TeacherServer  # noqa: E402


def main():
    d = TeacherDB(Path(tempfile.mkdtemp()) / "pets.db")
    d.pet_set_config({"box_egg_rate": 0.0, "pity_draws": 3,
                      "train_random_rate": 1.0, "upgrade_chance_rate": 1.0})

    # 每题全对 +1 星/积分，同 ref 不重复
    assert d.pet_award_points("26", "甲", 1, "r1") == 1
    assert d.pet_award_points("26", "甲", 1, "r1") == 0
    assert d.pet_wallet("26", "甲")["points"] == 1

    # 报告链路：全对自动入账，重复 rid 不重复
    msg = {"klass": "26", "student": "乙", "qid": 1, "score": 10,
           "total": 10, "rid": "report-1"}
    assert d.add(msg, "172.16.15.3") is True
    assert d.add(msg, "172.16.15.3") is False
    assert d.pet_wallet("26", "乙")["points"] == 1

    # 盲盒：0% 蛋 + 3 抽保底
    d.pet_grant("26", "丙", "points", 30, "", "test")
    for i in range(2):
        r = d.pet_draw("26", "丙")
        assert r["ok"] and not r["egg"]
    r = d.pet_draw("26", "丙")
    assert r["ok"] and r["egg"] and r["forced"]
    assert d.pet_wallet("26", "丙")["eggs"] == 1

    # 开蛋必出宠物，稀有度合法
    r = d.pet_open_egg("26", "丙", 3)
    assert r["ok"] and r["petId"]
    assert r["rarity"] in ("normal", "rare", "shine")
    assert r["celebrate"] and r["celebrate"]["duration"] == 10
    pid = r["petId"]

    # 培养：指定必成 / 随机必成（测试配置 100%）
    d.pet_grant("26", "丙", "points", 200, "", "test")
    before = d.pet_owned("26", "丙")[0]["attrInt"]
    t = d.pet_train("26", "丙", pid, "specific", "attr_int")
    assert t["ok"] and t["success"]
    assert d.pet_owned("26", "丙")[0]["attrInt"] == before + 1

    # 三属性满值后升级
    for _ in range(20):
        d.pet_train("26", "丙", pid, "specific", "attr_int")
        d.pet_train("26", "丙", pid, "specific", "attr_sta")
        d.pet_train("26", "丙", pid, "specific", "attr_agi")
    owned = d.pet_owned("26", "丙")[0]
    assert owned["level"] == 1
    u = d.pet_upgrade("26", "丙", pid, "sure", 3)
    assert u["ok"] and u["success"] and u["celebrate"]
    assert d.pet_owned("26", "丙")[0]["level"] == 2

    # 5.3.2 培养继承：80% 向下取整、源回退 1/1/1、等级不继承、不触发祝贺
    d.pet_grant("26", "丁", "pet", 0, "animal_08", "test")
    d.pet_grant("26", "丁", "pet", 0, "animal_02", "test")
    d.pet_grant("26", "丁", "points", 100, "", "test")
    for attr, n in (("attr_int", 7), ("attr_sta", 5), ("attr_agi", 3)):
        for _ in range(n):
            assert d.pet_train("26", "丁", "animal_08", "specific", attr)["ok"]
    celeb_before = len(d.pet_recent_celebrations("26", 0))
    inh = d.pet_inherit("26", "丁", "animal_08", "animal_02")
    assert inh["ok"] and inh["inherited"] == {"attr_int": 6, "attr_sta": 4, "attr_agi": 3}
    after = {p["petId"]: p for p in d.pet_owned("26", "丁")}
    assert (after["animal_08"]["attrInt"], after["animal_08"]["attrSta"], after["animal_08"]["attrAgi"]) == (1, 1, 1)
    assert (after["animal_02"]["attrInt"], after["animal_02"]["attrSta"], after["animal_02"]["attrAgi"]) == (6, 4, 3)
    assert after["animal_08"]["level"] == 1 and after["animal_02"]["level"] == 1
    assert len(d.pet_recent_celebrations("26", 0)) == celeb_before
    assert any(x["kind"] == "inherit" for x in d.pet_ledger("26", "丁", 100))
    assert d.pet_inherit("26", "丁", "animal_08", "animal_08")["error"] == "SAME_PET"
    assert d.pet_inherit("26", "丁", "animal_08", "animal_02")["error"] == "NO_PROGRESS"

    # 教师补偿原因写进 detail，不改表结构
    d.pet_grant("26", "丁", "points", 1, "", "teacher", "课堂表现补发")
    def detail_of(x):
        v = x.get("detail") or {}
        return json.loads(v) if isinstance(v, str) else v
    reason_rows = [x for x in d.pet_ledger("26", "丁", 100) if detail_of(x).get("reason")]
    assert reason_rows and detail_of(reason_rows[0])["reason"] == "课堂表现补发"

    # 5.8.4 权限只剩一个开关：时段 / 单项操作配置全部忽略，服务端强制
    d.pet_set_config({
        "access_enabled": True,
        # 旧客户端可能仍发这三项 —— 必须被静默忽略，不再产生窗口/单项锁定
        "access_mode": "windows",
        "access_windows": [{"start": "08:00", "end": "08:45"}],
        "access_ops": {"draw": False},
    })
    st = d.pet_access_state()
    assert not st["locked"] and "nextOpenText" not in st and "ops" not in st
    srv = TeacherServer("", db_obj=d)
    d.pet_grant("26", "甲", "pet", 0, pid, "test")
    # 开关开：所有操作放行（旧的单项 draw=False 不再生效）
    allowed = asyncio.run(srv._on_pet_op(
        {"type": "pet_op", "klass": "26", "student": "甲", "action": "equip",
         "petId": pid}, "172.16.15.3"))
    assert allowed["result"]["ok"]
    # 开关关：任何操作都被服务端拦下，reason 是统一文案
    d.pet_set_config({"access_enabled": False})
    denied = asyncio.run(srv._on_pet_op(
        {"type": "pet_op", "klass": "26", "student": "甲", "action": "draw",
         "pay": "stars"}, "172.16.15.3"))
    assert denied["result"]["error"] == "LOCKED"
    assert denied["result"]["reason"] == "功能未解禁，请在老师指导下使用"
    d.pet_set_config({"access_enabled": True})

    # TCP 小信令路径
    srv = TeacherServer("", db_obj=d)
    d.pet_grant("26", "甲", "pet", 0, pid, "test")
    ack = asyncio.run(srv._on_pet_op(
        {"type": "pet_op", "klass": "26", "student": "甲", "action": "equip",
         "petId": pid}, "172.16.15.3"))
    assert ack["type"] == "pet_ack" and ack["result"]["ok"]
    assert d.pet_wallet("26", "甲")["equippedPetId"] == pid

    # 班级榜 / 流水 / 祝贺
    assert d.pet_overview("26")["items"]
    assert d.pet_ledger("26", "丙")
    assert d.pet_recent_celebrations("26", 0)
    # 5.3.10 修复：权限被服务端拒绝时，API 必须把人话 reason 返回给学生端
    from core.routers import pets as pet_router
    import src.reporter as reporter_mod
    with patch.object(reporter_mod, "pet_op",
                      return_value={"ok": False, "error": "LOCKED",
                                    "reason": "功能未解禁，请在老师指导下使用"}):
        resp = pet_router._op("draw")
    body = json.loads(resp.body)
    assert body["error"]["code"] == "LOCKED"
    assert body["error"]["message"] == "功能未解禁，请在老师指导下使用"

    # 5.8.4 真聚合：名单里的 0 星学生也在队列；detail 解析为对象；
    # 变更记录落库；dashboard 指标按作用域聚合。
    d.con.execute("INSERT INTO roster(klass,student,seat,updated_at)"
                  " VALUES('26','戊','05',strftime('%s','now'))")
    d.con.commit()
    overview = d.pet_overview("26")["items"]
    assert any(x["student"] == "戊" and x["points"] == 0 for x in overview)
    dash = d.pet_dashboard("26", 0)
    assert dash["metrics"]["rosterTotal"] >= 5
    assert isinstance(dash["rows"], list) and isinstance(dash["highlights"], list)
    led = d.pet_ledger("26", "丁", 20)
    assert led and isinstance(led[0]["detail"], dict) and "detailText" in led[0]
    logs = d.pet_config_log(5)
    assert any(x["key"] == "access_enabled" for x in logs)

    # ★ 5.8.4：碎片兑换的道具必须"点使用就真到账"
    #   旧版盲盒兑换券发的是 draw_count（累计抽奖次数统计），没人消费 →
    #   学生花 16 碎片买到"什么都没发生"。现在点使用当场兑现一次抽奖。
    d.shop_set([
        {"sku": "t", "name": "盲盒兑换券", "kind": "draw_ticket",
         "priceShards": 10, "limitPer": "", "stock": -1,
         "enabled": True, "payload": {"count": 1}},
        {"sku": "s", "name": "星尘礼包", "kind": "stars",
         "priceShards": 10, "limitPer": "", "stock": -1,
         "enabled": True, "payload": {"points": 10}},
        {"sku": "e", "name": "宠物蛋", "kind": "egg",
         "priceShards": 10, "limitPer": "", "stock": -1,
         "enabled": True, "payload": {"count": 1}},
    ])
    d.pet_set_config({"box_egg_rate": 0.0, "pity_draws": 3})
    d.pet_grant("26", "戊", "shards", 100, "", "test")
    assert d.shop_buy("26", "戊", "t")["ok"]
    pend = [x for x in d.shop_pending("26", "戊")["items"] if x["sku"] == "t"]
    assert pend and pend[0]["granted"]["draws"] == 1, pend
    before = d.pet_wallet("26", "戊")
    used = d.shop_use("26", "戊", pend[0]["id"])
    after = d.pet_wallet("26", "戊")
    assert used["ok"] and used["draw"]["egg"] is False
    assert 4 <= after["shards"] - before["shards"] <= 8   # 只有补偿碎片，没有二次扣费
    assert not [x for x in d.shop_pending("26", "戊")["items"] if x["sku"] == "t"]
    assert d.shop_use("26", "戊", pend[0]["id"])["already"] is True
    ticket_led = [x for x in d.pet_ledger("26", "戊", 20) if x["kind"] == "draw"]
    assert ticket_led and ticket_led[0]["detail"].get("pay") == "ticket"
    # 星 / 蛋 两类照常到账
    assert d.shop_buy("26", "戊", "s")["ok"]
    sid = [x for x in d.shop_pending("26", "戊")["items"] if x["sku"] == "s"][0]["id"]
    p0 = d.pet_wallet("26", "戊")["points"]
    assert d.shop_use("26", "戊", sid)["ok"]
    assert d.pet_wallet("26", "戊")["points"] == p0 + 10
    assert d.shop_buy("26", "戊", "e")["ok"]
    eid = [x for x in d.shop_pending("26", "戊")["items"] if x["sku"] == "e"][0]["id"]
    g0 = d.pet_wallet("26", "戊")["eggs"]
    assert d.shop_use("26", "戊", eid)["ok"]
    assert d.pet_wallet("26", "戊")["eggs"] == g0 + 1
    # 钱包行被清掉（换班/数据整理）时也不能"提示已到账但没加东西"
    d.pet_grant("26", "己", "shards", 20, "", "test")
    assert d.shop_buy("26", "己", "e")["ok"]
    eid2 = d.shop_pending("26", "己")["items"][0]["id"]
    d.con.execute("DELETE FROM pet_wallet WHERE klass='26' AND student='己'")
    d.con.commit()
    assert d.shop_use("26", "己", eid2)["ok"]
    assert d.pet_wallet("26", "己")["eggs"] == 1

    print("OK pets: award/draw/pity/egg/train/upgrade/tcp/access/dashboard/shop-use")


if __name__ == "__main__":
    main()

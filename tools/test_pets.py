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

    # 报告链路：全对 + 用时在彩蛋门槛内 → 自动入账，重复 rid 不重复
    # ★ 5.8.7：单题星收紧为"彩蛋制"（满分且 ≤120 秒才给星），所以这里必须带 seconds
    msg = {"klass": "26", "student": "乙", "qid": 1, "score": 10,
           "total": 10, "seconds": 30, "rid": "report-1"}
    assert d.add(msg, "172.16.15.3") is True
    assert d.add(msg, "172.16.15.3") is False
    assert d.pet_wallet("26", "乙")["points"] == 1
    # 满分但超时 / 根本没有用时 → 不出彩蛋，也不加星
    m_slow = {"klass": "26", "student": "乙", "qid": 2, "score": 10,
              "total": 10, "seconds": 200, "rid": "report-slow"}
    assert d.add(m_slow, "172.16.15.3") is True
    assert "_award" not in m_slow, m_slow
    m_nosec = {"klass": "26", "student": "乙", "qid": 3, "score": 10,
               "total": 10, "rid": "report-nosec"}
    assert d.add(m_nosec, "172.16.15.3") is True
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

    # ★ 5.8.4 修复（S1~S10）：学生反映的"宠物/积分/道具"二次缺陷回归
    # —— 每个断言对应一条实测 bug，旧代码必然挂在这里。
    KL = "28"
    d.roster_add(KL, "张三丰", "12")
    d.roster_add(KL, "李四", "13")
    d.roster_add(KL, "王五", "14")
    d.session_start(KL)
    # S1：客户端自报"张三"、12 号机名单是"张三丰" → 认人必须落到名单名，
    #     且回写给 task_report（否则星到账、任务进度写丢、领奖 NOT_ACHIEVED）
    msg2 = {"klass": KL, "student": "张三", "qid": 7, "score": 10,
            "total": 10, "seconds": 40, "rid": "s1-report"}
    assert d.add(msg2, "192.168.5.12") is True
    assert msg2["_c_student"] == "张三丰", msg2
    assert d.pet_wallet(KL, "张三丰")["points"] == 1
    assert d.pet_wallet(KL, "张三")["points"] == 0
    # S1 的另一半：任务进度必须记在规范名下，否则"星到账、任务永远未达成"
    # ★ 5.8.7：任务达成会当场自动结算（不再等领取），为了让下面 S5/S6 的
    #   流水口径仍是"人工发放"，这里的任务只验进度、不给星。
    d.task_create(KL, "correct_n", "全对 1 题", 1, 0)
    d.task_report(KL, msg2["_c_student"], msg2["qid"], True, 0, 100)
    prog = {p["student"]: p for p in d.task_progress(KL)["items"]}
    assert prog.get("张三丰", {}).get("progress", 0) >= 1, prog
    assert "张三" not in prog, prog
    # S5：获得人数按"人"去重，不按流水条数；非答题入账单独统计
    d.pet_award_points(KL, "张三丰", 1, "s5-a", {"qid": 11})
    d.pet_award_points(KL, "李四", 1, "s5-b", {"qid": 12})
    d.pet_grant(KL, "李四", "points", 5, "", "test")
    dash = d.pet_dashboard(KL, 0)
    assert dash["metrics"]["receivers"] == 2, dash["metrics"]
    assert dash["metrics"]["pointsOut"] == 3, dash["metrics"]
    assert dash["metrics"]["pointsOther"] == 5, dash["metrics"]
    # S6/S7：本堂口径 —— 队列按本堂获得星排序，未参与=本堂零流水
    since = int(d.session()["started_at"]) - 1
    dash = d.pet_dashboard(KL, since)
    assert dash["rows"][0]["student"] == "李四", [x["student"] for x in dash["rows"]]
    assert dash["rows"][0]["sessionPoints"] > dash["rows"][1]["sessionPoints"]
    assert dash["metrics"]["idle"] == 1, dash["metrics"]      # 只有王五没流水
    # S8：羁绊效果真正参与抽奖结算（旧版只在展示层算，抽奖从不叠加）
    d.pet_grant(KL, "王五", "pet", 0, "animal_02", "test")
    d.bond_set([{"bondId": "b_test", "name": "测试羁绊",
                 "requirement": {"pets": ["animal_02"]},
                 "effect": {"shards": 3}, "enabled": True}])
    d.pet_set_config({"box_egg_rate": 0.0, "box_shard_min": 4,
                      "box_shard_max": 4, "pity_draws": 99})
    d.pet_grant(KL, "王五", "points", 40, "", "test")
    dr = d.pet_draw(KL, "王五")
    assert dr["ok"] and not dr["egg"] and dr["shards"] == 7, dr   # 4 + 羁绊 3
    # S10：剩余次数随列表下发（限购用完后按钮能置灰），商品带人话说明
    d.pet_grant(KL, "王五", "shards", 30, "", "test")
    d.shop_set([{"sku": "r1", "name": "日限一次", "kind": "stars",
                 "priceShards": 1, "limitPer": "1/day", "stock": -1,
                 "enabled": True, "payload": {"points": 1}}])
    items = {x["sku"]: x for x in d.shop_list(True, KL, "王五")["items"]}
    assert items["r1"]["remaining"] == 1, items
    assert items["r1"]["desc"], items
    assert d.shop_buy(KL, "王五", "r1")["ok"]
    items = {x["sku"]: x for x in d.shop_list(True, KL, "王五")["items"]}
    assert items["r1"]["remaining"] == 0, items
    assert d.shop_buy(KL, "王五", "r1")["error"] == "LIMIT"
    # S9：同一次点击重发（超时重试）不再重复扣费
    d.pet_grant(KL, "王五", "points", 20, "", "test")
    p0 = d.pet_wallet(KL, "王五")["points"]
    a1 = d.pet_draw(KL, "王五", "stars", "req-1")
    a2 = d.pet_draw(KL, "王五", "stars", "req-1")
    assert a1["ok"] and not a1.get("duplicate")
    assert a2.get("duplicate") and a2["cost"] == 0
    # 5.8.8：单抽价改由内置常量决定（默认 10★），断言不再写死 4
    assert d.pet_wallet(KL, "王五")["points"] == p0 - d.pet_config()["box_cost_stars"]
    # S16：支付方式非法直接拒，不能"悄悄按碎片扣"
    assert d.pet_draw(KL, "王五", "gift")["error"] == "BAD_PAY"
    # S9（兑换）：同一 reqId 只扣一次碎片、只生成一张券
    d.shop_set([{"sku": "b9", "name": "星尘", "kind": "stars",
                 "priceShards": 2, "limitPer": "", "stock": -1,
                 "enabled": True, "payload": {"points": 1}}])
    sh2 = d.pet_wallet(KL, "王五")["shards"]
    b1 = d.shop_buy(KL, "王五", "b9", "buy-1")
    b2 = d.shop_buy(KL, "王五", "b9", "buy-1")
    assert b1["ok"] and b2.get("duplicate"), (b1, b2)
    assert d.pet_wallet(KL, "王五")["shards"] == sh2 - 2
    assert len([x for x in d.shop_pending(KL, "王五")["items"]
                if x["sku"] == "b9"]) == 1
    # S17：catalogVersion 是图鉴条数，不再是"配置键个数"
    from src.pet_catalog import CATALOG as _CAT
    assert d.pet_dashboard(KL, 0)["catalogVersion"] == len(_CAT)
    # S3：商品被老师删掉 → 券不再变废纸，按实付原价退碎片并清券
    d.shop_set([{"sku": "gone", "name": "旧券", "kind": "draw_ticket",
                 "priceShards": 12, "limitPer": "", "stock": -1,
                 "enabled": True, "payload": {"count": 1}}])
    assert d.shop_buy(KL, "王五", "gone")["ok"]
    pid_gone = d.shop_pending(KL, "王五")["items"][0]["id"]
    d.con.execute("DELETE FROM shop_item WHERE sku='gone'")
    d.con.commit()
    sh0 = d.pet_wallet(KL, "王五")["shards"]
    r_gone = d.shop_use(KL, "王五", pid_gone)
    assert r_gone["error"] == "SKU_GONE" and r_gone["refunded"] == 12, r_gone
    assert d.pet_wallet(KL, "王五")["shards"] == sh0 + 12
    # S4：已经拥有该宠物 → 不卡死，同样原价退碎片
    d.shop_set([{"sku": "pick", "name": "指定宠物", "kind": "pet",
                 "priceShards": 20, "limitPer": "", "stock": -1,
                 "enabled": True, "payload": {"petId": "animal_02"}}])
    assert d.shop_buy(KL, "王五", "pick")["ok"]
    pid_pick = d.shop_pending(KL, "王五")["items"][0]["id"]
    sh1 = d.pet_wallet(KL, "王五")["shards"]
    r_own = d.shop_use(KL, "王五", pid_pick)
    assert r_own["error"] == "ALREADY_OWNED" and r_own["refunded"] == 20, r_own
    assert d.pet_wallet(KL, "王五")["shards"] == sh1 + 20
    assert not [x for x in d.shop_pending(KL, "王五")["items"]
                if x["sku"] in ("gone", "pick")]

    # S14（5.8.7 改写）：达成即自动结算，下课只兜底"没结算的"，
    #   所以这里下课不应再发一次；重复下课也不重复。
    #   结算金额与比例口径见 tools/test_587_settle.py。
    w_before = d.pet_wallet(KL, "张三丰")["points"]
    end1 = d.task_end_class(KL)
    assert end1["ended"] and end1["settled"] == [], end1
    assert d.pet_wallet(KL, "张三丰")["points"] == w_before
    assert not d.task_end_class(KL)["ended"]

    # ---------------- ★ 7.0.5：扣费/发货类操作的幂等 ----------------
    # 起因：外部审查指出 train / upgrade / open_egg / inherit / grant 用
    #   uuid4() 当 ref_id，(kind,ref_id) 唯一索引形同虚设 —— 教师机写库持锁时
    #   reporter 给的 6 秒超时一过，学生再点一次就多扣一次星、多开一颗蛋。
    # 口径：同一个 reqId 第二次调用返回 replay=True，钱包与图鉴都不动。
    d.pet_award_points(KL, "幂等生", 100, "seed-idem")
    w0 = d.pet_wallet(KL, "幂等生")
    assert w0["points"] == 100, w0

    # 培养（指定必成）：同 reqId 只扣一次，第二次回放"上次成功 + 哪条属性"
    d.pet_grant(KL, "幂等生", "pet", 1, "animal_02", "teacher", "", "seed-pet")
    t1 = d.pet_train(KL, "幂等生", "animal_02", "specific", "attr_int", "train-req-1")
    assert t1.get("ok") and not t1.get("replay"), t1
    p_after_train = d.pet_wallet(KL, "幂等生")["points"]
    t2 = d.pet_train(KL, "幂等生", "animal_02", "specific", "attr_int", "train-req-1")
    assert t2.get("replay") and t2.get("success") == t1.get("success"), (t1, t2)
    assert t2.get("attr") == t1.get("attr"), (t1, t2)
    assert d.pet_wallet(KL, "幂等生")["points"] == p_after_train

    # 开蛋：同 reqId 不会开出第二颗，且回放带的是同一只宠物
    d.pet_grant(KL, "幂等生", "eggs", 2, "", "teacher", "", "seed-eggs")
    e1 = d.pet_open_egg(KL, "幂等生", 0, "egg-req-1")
    assert e1.get("ok") and e1.get("petId"), e1
    e2 = d.pet_open_egg(KL, "幂等生", 0, "egg-req-1")
    assert e2.get("replay") and e2.get("petId") == e1["petId"], (e1, e2)
    assert d.pet_wallet(KL, "幂等生")["eggs"] == 1, d.pet_wallet(KL, "幂等生")

    # 教师补偿：同一批次只入账一次（礼包发放走的就是这条）
    g1 = d.pet_grant(KL, "幂等生", "points", 5, "", "teacher", "", "batch-705")
    g2 = d.pet_grant(KL, "幂等生", "points", 5, "", "teacher", "", "batch-705")
    assert g1.get("ok") and g2.get("replay"), (g1, g2)
    assert d.pet_wallet(KL, "幂等生")["points"] == p_after_train + 5

    # ★ 7.0.5：彩蛋门槛只有一处真源 —— teacher/db.py 直接取 timer.EGG_LIMIT
    from src import timer as _timer
    from src.teacher import db as _tdb
    assert _tdb._EGG_LIMIT == _timer.EGG_LIMIT, (_tdb._EGG_LIMIT, _timer.EGG_LIMIT)

    # ★ 7.0.5：老客户端（摘要不含 seconds/used_hint）通过但拿不到彩蛋星
    m_legacy = {"klass": KL, "student": "老客户端", "qid": 9, "score": 10,
                "total": 10, "seconds": 10, "rid": "report-legacy",
                "_sig_legacy": True}
    assert d.add(m_legacy, "172.16.15.3") is True
    assert "_award" not in m_legacy, m_legacy
    assert d.pet_wallet(KL, "老客户端")["points"] == 0

    print("OK pets: award/draw/pity/egg/train/upgrade/tcp/access/dashboard/"
          "shop-use/fix-5.8.4/idem-7.0.5")


if __name__ == "__main__":
    main()

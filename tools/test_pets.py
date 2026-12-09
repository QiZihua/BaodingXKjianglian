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

    # 5.3.10 操作权限：总开关 / 时段 / 单项操作，服务端强制
    d.pet_set_config({
        "access_enabled": True, "access_mode": "windows",
        "access_windows": [{"start": "08:00", "end": "08:45"},
                           {"start": "10:00", "end": "10:45"}],
        "access_ops": {"draw": False, "hatch": True, "train": True,
                       "evolve": True, "inherit": True, "equip": True},
    })
    import time as _time
    now9 = _time.mktime(_time.localtime()[:3] + (9, 0, 0, 0, 0, -1))
    st9 = d.pet_access_state(now9)
    assert st9["locked"] and st9["nextOpenText"] == "10:00–10:45"
    now10 = _time.mktime(_time.localtime()[:3] + (10, 10, 0, 0, 0, -1))
    st10 = d.pet_access_state(now10)
    assert not st10["locked"]
    d.pet_set_config({"access_enabled": True, "access_mode": "always"})
    srv = TeacherServer("", db_obj=d)
    d.pet_grant("26", "甲", "pet", 0, pid, "test")
    denied = asyncio.run(srv._on_pet_op(
        {"type": "pet_op", "klass": "26", "student": "甲", "action": "draw",
         "pay": "stars"}, "172.16.15.3"))
    assert denied["result"]["error"] == "LOCKED"
    allowed = asyncio.run(srv._on_pet_op(
        {"type": "pet_op", "klass": "26", "student": "甲", "action": "equip",
         "petId": pid}, "172.16.15.3"))
    assert allowed["result"]["ok"]
    d.pet_set_config({"access_ops": {"draw": True, "hatch": True, "train": True,
                                    "evolve": True, "inherit": True, "equip": True}})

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
                                    "reason": "老师已暂停宠物操作"}):
        resp = pet_router._op("draw")
    body = json.loads(resp.body)
    assert body["error"]["code"] == "LOCKED"
    assert body["error"]["message"] == "老师已暂停宠物操作"

    print("OK pets: award/draw/pity/egg/train/upgrade/tcp/access")


if __name__ == "__main__":
    main()

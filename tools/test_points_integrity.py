# -*- coding: utf-8 -*-
"""5.3.8 积分完整性回归：每题星、重复交卷、非法配置/补偿、碎片直兑宠物。"""
import asyncio
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402
from src.teacher.server import TeacherServer  # noqa: E402


def _report(qid=10301):
    return {"type": "report", "klass": "31", "student": "甲", "host": "pc01",
            "qid": qid, "subject": "word", "score": 3, "total": 3,
            "seconds": 12, "failed_ops": [], "failed_items": [],
            "ts": 1000, "qtitle": "测试题", "demo": 0}


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-points-integrity-"))
    db = TeacherDB(str(root / "teacher.db"))

    # 第一次 / 第二次没做对：不得分
    miss = _report(); miss["score"] = 0
    assert db.add(miss, "127.0.0.1")
    assert db.add(miss, "127.0.0.1")
    assert db.pet_wallet("31", "甲")["points"] == 0

    # 教师规则真实生效：每题全对星从 1 改为 2
    assert db.pet_set_config({"points_per_question": 2})["ok"]
    clock = [1000]
    with patch("src.teacher.db.time.time", side_effect=lambda: clock[0]):
        assert db.add(_report(), "127.0.0.1")
        clock[0] = 1002
        assert db.add(_report(), "127.0.0.1")
    # 同一题重复交卷只给一次星，且按配置给 2
    assert db.pet_wallet("31", "甲")["points"] == 2
    ledger = db.pet_ledger("31", "甲")
    assert len([x for x in ledger if x["kind"] == "points_in"]) == 1

    # 重新下发同一题算新一轮，可再得 2
    db.assign_set([10301], "31")
    with patch("src.teacher.db.time.time", side_effect=lambda: 2000):
        assert db.add(_report(), "127.0.0.1")
    assert db.pet_wallet("31", "甲")["points"] == 4

    # 负成本 / 超范围概率 / 负补偿必须被拒绝
    assert db.pet_set_config({"box_cost_stars": -1})["error"] == "BAD_CONFIG"
    assert db.pet_set_config({"box_egg_rate": 1.5})["error"] == "BAD_CONFIG"
    assert db.pet_set_config({"train_cost_random": -5})["error"] == "BAD_CONFIG"
    assert db.pet_grant("31", "甲", "points", -5)["error"] == "BAD_AMOUNT"

    # 抽奖产出的碎片必须回写钱包（星支付与碎片支付两条路径）
    db.pet_set_config({"box_egg_rate": 0, "pity_draws": 100})
    db.pet_grant("31", "甲", "points", 20)
    r = db.pet_draw("31", "甲", "stars")
    assert r["ok"] and not r["egg"] and r["shards"] >= 1
    assert db.pet_wallet("31", "甲")["shards"] == r["shards"]
    db.pet_grant("31", "甲", "shards", 70)
    before = db.pet_wallet("31", "甲")["shards"]
    shard_cost = int(db.pet_config()["box_shard_cost"])  # 不写死，随经济参数调整
    r2 = db.pet_draw("31", "甲", "shards")
    assert r2["ok"] and not r2["egg"]
    assert db.pet_wallet("31", "甲")["shards"] == before - shard_cost + r2["shards"]

    # 学生端不再提供「碎片直接兑换指定宠物」通道
    srv = TeacherServer("", db_obj=db)
    denied = asyncio.run(srv._on_pet_op(
        {"type": "pet_op", "klass": "31", "student": "甲",
         "action": "exchange", "target": "animal_02"}, "127.0.0.1"))
    assert denied["result"]["error"] == "BAD_ACTION"

    print("OK points integrity: per-question/retry/round/config/grant/exchange")


if __name__ == "__main__":
    main()

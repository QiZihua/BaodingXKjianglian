# -*- coding: utf-8 -*-
"""5.3.11 回归：服务端名单认人；下课归档不清宠物积分与宠物。"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LOCALAPPDATA", tempfile.mkdtemp(prefix="xk-identity-"))

from src.teacher.db import TeacherDB  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-identity-persist-"))
    db = TeacherDB(str(root / "teacher.db"))
    db.session_start("31", "第1节", "")
    db.roster_add("31", "张三", "05")

    # 客户端自报李四，但 5 号机名单是张三 → 服务端以名单为准
    k, who = db.canonical_student("31", "李四", "192.168.1.5")
    assert (k, who) == ("31", "张三")
    msg = {"klass": "31", "student": "李四", "host": "pc05", "qid": 610001,
           "subject": "win", "score": 10, "total": 10, "seconds": 1,
           "failed_ops": [], "failed_items": [], "ts": 1000, "demo": 0}
    assert db.add(msg, "192.168.1.5")
    assert db.q.execute(
        "SELECT 1 FROM reports WHERE student='张三' AND qid=610001").fetchone()

    # 宠物积分与宠物跨下课归档 / 重新上课长期保留
    assert db.pet_grant("31", "张三", "points", 7)["ok"]
    assert db.pet_grant("31", "张三", "pet", 0, "animal_02")["ok"]
    before = db.pet_wallet("31", "张三")["points"]
    db.session_end()
    db.session_start("31", "第2节", "")
    w = db.pet_wallet("31", "张三")
    assert w["points"] == before and before >= 7
    assert any(p["petId"] == "animal_02" for p in db.pet_owned("31", "张三"))
    print("OK identity: roster-first / pet points and pets persist across sessions")


if __name__ == "__main__":
    main()

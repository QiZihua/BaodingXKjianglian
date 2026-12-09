# -*- coding: utf-8 -*-
"""上课弹窗开课前检查的后端回归：只读、口径与前端预览一致。"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.responses import JSONResponse  # noqa: E402

from core.routers import teacher as router  # noqa: E402
from core.schemas import SessionActionBody  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-preflight-"))
    db = TeacherDB(str(root / "teacher.db"))
    router._DB = db

    db.roster_add("26", "张三", "1")
    db.roster_add("26", "李四", "")
    db.con.execute(
        "INSERT INTO seen(klass, student, host, ip, last_seen) VALUES(?,?,?,?,?)",
        ("26", "张三", "pc01", "192.168.1.1", int(time.time())),
    )
    db.con.execute(
        "INSERT INTO seen(klass, student, host, ip, last_seen) VALUES(?,?,?,?,?)",
        ("27", "王五", "pc02", "192.168.1.2", int(time.time())),
    )
    db.con.execute(
        "INSERT INTO reports(klass, student, qid, score, total, ts) VALUES(?,?,?,?,?,?)",
        ("26", "张三", 1, 1, 1, int(time.time())),
    )
    db.con.commit()
    db.assign_set([1], "26")
    db.set_group_mode(True)

    r = router.session_preflight("２６", "1-53")
    assert r["ok"], r
    data = r["data"]
    assert data["klass"] == "26", data
    assert data["seats"] == {"count": 53, "max": 53}, data["seats"]
    assert data["roster"]["count"] == 2, data["roster"]
    assert data["roster"]["withSeat"] == 1, data["roster"]
    assert data["roster"]["strict"] is True, data["roster"]
    c = data["conflicts"]
    assert c["assign"] and c["groupMode"] and not c["groupRace"], c
    assert c["seen"] == 1 and c["reports"] == 1, c
    assert c["seenAll"] == 2 and c["reportsAll"] == 1, c
    assert c["any"] is True, c
    assert any("下发中的题" in m for m in c["messages"]), c["messages"]

    # 真开课必须有 force；否则服务端 409，且不能动任何课堂状态
    blocked = router.session_action(SessionActionBody(action="start", klass="26"))
    assert isinstance(blocked, JSONResponse) and blocked.status_code == 409, blocked
    assert blocked.body and b"SESSION_CONFLICT" in blocked.body, blocked.body
    assert db.session() == {}, db.session()
    assert db.assign_get() and db.assign_get()["ids"] == [1]

    # 超范围按 99 截断；非法片段不参与解析，但也不影响已解析的部分
    r2 = router.session_preflight("26", "1-100,xxx")
    assert r2["data"]["seats"] == {"count": 99, "max": 99}, r2["data"]["seats"]

    # 只读：检查本身不能动课堂状态
    assert db.session() == {}, db.session()
    assert db.assign_get() and db.assign_get()["ids"] == [1], db.assign_get()
    assert db.group_mode() is True

    # 显式 force=true 才允许清掉残留开新课
    ok = router.session_action(SessionActionBody(action="start", klass="26", force=True))
    assert ok["ok"] and ok["data"]["on"] and not ok["data"].get("already"), ok
    assert db.session().get("klass") == "26", db.session()
    print("SESSION PREFLIGHT OK")


if __name__ == "__main__":
    main()

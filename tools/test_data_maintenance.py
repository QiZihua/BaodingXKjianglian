# -*- coding: utf-8 -*-
"""5.3.5 数据源维护回归：体检 / 隔离 / 恢复 / 永久删除 / 保护规则。"""
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-data-maint-"))
    db = TeacherDB(str(root / "teacher.db"))
    old = int(time.time()) - 30 * 86400
    now = int(time.time())

    # 旧空课堂 + 旧空归档：可清理
    db.con.execute(
        "INSERT INTO lessons(klass,label,started_at,ended_at,created_at)"
        " VALUES('','',?,?,?)", (old, old, old))
    db.con.execute(
        "INSERT INTO archives(ts,label,reports,seen,calls,data)"
        " VALUES(?,'',0,0,0,'{}')", (old,))
    # 近 7 天空课堂：受保护
    db.con.execute(
        "INSERT INTO lessons(klass,label,started_at,ended_at,created_at)"
        " VALUES('','',?,?,?)", (now, now, now))
    db.con.commit()

    scan = db.data_scan()
    by_type = {x["type"]: x["count"] for x in scan["findings"]}
    assert by_type["lesson_zero"] >= 2 and by_type["archive_empty"] == 1

    row = db.data_rows("lesson_zero")["items"][-1]  # 旧记录（按 id 倒序，最后一条最早）
    import core.events as events_mod
    with patch.object(events_mod, "emit", wraps=events_mod.emit) as emitted:
        q = db.data_quarantine(
            [{"type": "lesson_zero", "refId": row["id"]}], "测试清理")
    assert q["ok"] and len(q["moved"]) == 1
    assert any(c.args[0].get("type") == "teacher_changed"
               and c.args[0].get("kind") == "data_maintenance"
               for c in emitted.call_args_list)
    assert Path(q["backup"]["path"]).exists()

    recent = db.data_rows("lesson_zero")["items"][0]
    refused = db.data_quarantine(
        [{"type": "lesson_zero", "refId": recent["id"]}], "测试保护")
    assert refused["ok"] and refused["refused"]
    assert "近 7 天" in refused["refused"][0]["reason"]

    item = db.data_quarantine_list()["items"][0]
    assert item["table"] == "lessons"
    assert db.data_restore([item["id"]])["restored"] == [item["id"]]
    assert db.data_scan()["findings"][0]["count"] >= 2

    restored = db.data_quarantine_list("restored")["items"][0]
    assert db.data_purge([restored["id"]])["error"] == "NEED_CONFIRM"
    assert db.data_purge([restored["id"]], "PURGE")["ok"]
    assert not db.data_quarantine_list("restored")["items"]
    assert any(x["action"] == "purge" for x in db.data_log()["items"])
    print("OK data maintenance: scan/quarantine/protect/restore/purge/log")


if __name__ == "__main__":
    main()

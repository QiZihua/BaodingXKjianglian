# -*- coding: utf-8 -*-
"""TeacherDB 分域转调回归：旧 db.xxx() 调用方式必须全部可用。"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-db-facade-"))
    d = TeacherDB(str(root / "teacher.db"))
    try:
        missing = [name for name in TeacherDB._METHOD_MAP
                   if not callable(getattr(d, name, None))]
        assert not missing, "不可调用的域方法：%s" % missing
        assert TeacherDB.seat_no("192.168.1.7") == 7
        assert TeacherDB.parse_seats("1-100") == list(range(1, 100))
        assert d.roster_add("26", "张三", "1", "manual") == "added"
        info = d.session_start("26", "第1节", "1-10")
        assert info["klass"] == "26" and info["started_at"] > 0
        assert d.attempt_new("a1", 101, "26", "张三", "v1") is True
        assert d.set_flag("x", "1") is None and d.get_flag("x") == "1"
    finally:
        d.close()
    print("DB FACADE OK (%d domain methods)" % len(TeacherDB._METHOD_MAP))


if __name__ == "__main__":
    main()

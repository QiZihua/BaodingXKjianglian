# -*- coding: utf-8 -*-
"""P2-2 座位口径回归：名单座位优先，IP 末段后两位只兜底。"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.schemas import ProfileBody  # noqa: E402
from src import reporter  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-seat-source-"))
    d = TeacherDB(str(root / "teacher.db"))
    old_offline = os.environ.get("XK_OFFLINE")
    old_lookup = reporter.roster_lookup
    try:
        assert d.roster_add("26", "张三", "7", "manual") == "added"
        assert d.roster_add("26", "李四", "", "manual") == "added"

        # 排过座的人：即使来源 IP 是 22 号，也认名单里的 7 号
        assert d.seat_of_student("26", "张三", "192.168.1.22") == (7, "roster")
        # 没排座的人：沿用旧口径，IP 末段后两位兜底
        assert d.seat_of_student("26", "李四", "192.168.1.22") == (22, "ip")
        # 老数据没有名单时用 IP
        assert d.seat_of_student("99", "王五", "192.168.1.31") == (31, "ip")

        # 在座名单显示：也必须是名单座位优先
        d.con.execute(
            "INSERT INTO seen(klass,student,host,ip,last_seen) VALUES(?,?,?,?,?)",
            ("26", "张三", "pc22", "192.168.1.22", int(time.time())))
        d.con.execute(
            "INSERT INTO seen(klass,student,host,ip,last_seen) VALUES(?,?,?,?,?)",
            ("26", "李四", "pc22b", "192.168.1.33", int(time.time())))
        d.con.commit()
        seats = {r["student"]: r["seat"] for r in d.roster("26", 1)}
        assert seats["张三"] == 7, seats
        assert seats["李四"] == 33, seats

        # 未签到机位：按名单座位销账，不能把 22 号误判成已签到
        d.set_seats("1-40")
        unsigned = d.unsigned_seats("26", 1)
        assert 7 not in unsigned and 33 not in unsigned, unsigned
        assert 22 in unsigned, unsigned

        # 学生端登记回包：seatNo / seatSource 透传到登记弹窗
        os.environ.pop("XK_OFFLINE", None)
        reporter.roster_lookup = lambda k, n: {
            "status": "ok", "strict": True, "current": "26",
            "seatNo": 7, "seatSource": "roster",
        }
        from core.routers.profile import check_profile
        res = check_profile(ProfileBody(klass="26", student="张三"))
        assert res["data"]["allowed"] is True
        assert res["data"]["seatNo"] == 7
        assert res["data"]["seatSource"] == "roster"

        # 老教师端没有这两个字段时，学生端照常放行
        reporter.roster_lookup = lambda k, n: {"status": "ok", "strict": True}
        res = check_profile(ProfileBody(klass="26", student="张三"))
        assert res["data"].get("seatNo") is None
        assert res["data"].get("seatSource") == ""
    finally:
        reporter.roster_lookup = old_lookup
        if old_offline is None:
            os.environ.pop("XK_OFFLINE", None)
        else:
            os.environ["XK_OFFLINE"] = old_offline
        d.close()
    print("SEAT SOURCE OK (roster first, IP fallback)")


if __name__ == "__main__":
    main()

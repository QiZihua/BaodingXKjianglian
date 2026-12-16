# -*- coding: utf-8 -*-
"""5.8.6 回归：轮询认人 —— 「记」和「查」必须是同一个身份。

背景：上报把成绩和星记在「上课班级 + 名单姓名」下（db.add → canonical_student），
轮询原来按学生自报的班级名/姓名原样去查。两边只差一个字（``99`` 与 ``99班``、
姓名末尾多个空格）整条链路就断：学生端 0 星、图鉴空、碎片兑换的道具
"用了没奖励"，而老师那边一切正常 —— 机房实测（172.16.15.3）就是这条。
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LOCALAPPDATA", tempfile.mkdtemp(prefix="xk-pollid-"))

from src.teacher.db import TeacherDB          # noqa: E402
from src.teacher.server import TeacherServer  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-pollid-"))
    db = TeacherDB(str(root / "teacher.db"))
    db.session_start("99", "第1节", "")
    db.roster_add("99", "张三", "05")
    db.roster_add("99", "赵一", "01")
    assert db.pet_grant("99", "张三", "points", 4)["ok"]

    # 1) 学生把姓名写错（末尾多空格 / 写成小李）→ 按机号认回名单里的张三
    k, who, how = db.poll_identity("99", "小李 ", "172.16.15.5")
    assert (k, who) == ("99", "张三") and how == "roster", (k, who, how)

    # 2) 班级名多一个字（99班），本班无账、上课班级同一机号是张三 → 认到 99
    k, who, how = db.poll_identity("99班", "张三", "172.16.15.5")
    assert (k, who) == ("99", "张三") and how == "seat", (k, who, how)

    # 3) 机号在名单里对不上任何人 → 保持原值，不瞎认
    k, who, how = db.poll_identity("99", "李四", "172.16.15.77")
    assert (k, who, how) == ("99", "李四", "as-is"), (k, who, how)

    srv = TeacherServer(str(root / "teacher.db"), db_obj=db)

    # 4) 接口层：学生端报 "99班"，poll 必须读到 99 班那只钱包的 4 颗星
    rep = asyncio.run(srv._poll_reply(
        {"type": "poll", "klass": "99班", "student": "张三", "pet_after": 0},
        "172.16.15.5"))
    w = (rep.get("pet") or {}).get("wallet") or {}
    assert w.get("points") == 4, w

    # 5) 教师机本机（回环）不认人：IP 末段是 1，硬认会被当成 1 号机赵一
    rep = asyncio.run(srv._poll_reply(
        {"type": "poll", "klass": "99", "student": "老师本机", "pet_after": 0},
        "127.0.0.1"))
    w = (rep.get("pet") or {}).get("wallet") or {}
    assert int(w.get("points") or 0) == 0, w

    print("OK poll_identity: 姓名/班级名不一致也读得到自己的星；回环不误认")


if __name__ == "__main__":
    main()
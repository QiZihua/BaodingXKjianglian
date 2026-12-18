# -*- coding: utf-8 -*-
"""6.2.5 回归：课中（单班）学生页卡片不能为空。

背景：6.2.2 起课中 ``_filter`` 默认给 ``day="session"``，``TeacherDB.students``
原先把任何非空 day 都交给 ``_students_of_day`` —— 那条路名单取自 reports（交过
卷的人），所以整班只登录签到、还没交卷时学生页一张卡都没有（但轮询认人正常，
学生照样能收下发）。"session" 不是日历日期，名单应回到 seen（本班 + 上课后活动）。

覆盖点：
  ① 上课 34 班，学生只 touch（seen）不交卷 → /students 仍有全部人，且 online=True。
  ② 同班某人交卷 → 卡片带本堂成绩（count=1），没交卷的人 count=0 仍在。
  ③ 别的班（31）上课前的 seen/reports 不混进本堂。
  ④ 课中老师切班看历史（klass=31, day="all"）→ 出来的是 31 班学生，不是 34 班。
  ⑤ 按具体日期查（day="YYYY-MM-DD"）仍走 reports 口径（老行为不变）。
  ⑥ 下课（session 清空）→ 不再按上课时间/班级锁，所有人回来。

跑法：``.venv\\Scripts\\python.exe tools\\test_625_students_session.py``
"""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import state as kstate  # noqa: E402
from core.routers import teacher as router  # noqa: E402
from core.routers.teacher_parts import overview as ov  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402


def _items(resp):
    assert resp.get("ok"), resp
    return resp["data"]["items"]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="xk-625-"))
    db = TeacherDB(str(tmp / "teacher.db"))
    router._DB = db
    kstate.STATE.mode = "teacher"

    now = int(time.time())
    # 上课前的历史：31 班两个学生（有 seen 也有 reports）
    for name, host, ip in [("李一", "PC11", "10.0.0.11"), ("李二", "PC12", "10.0.0.12")]:
        db.con.execute(
            "INSERT OR REPLACE INTO seen(klass,student,host,ip,last_seen) VALUES(?,?,?,?,?)",
            ("31", name, host, ip, now - 3600))
    db.add({"klass": "31", "student": "李一", "host": "PC11", "qid": 301001,
            "subject": "word", "score": 1, "total": 1, "seconds": 5,
            "ts": now - 3600}, "10.0.0.11")
    db.con.execute("UPDATE seen SET last_seen=? WHERE klass='31'", (now - 3600,))
    db.con.commit()

    # 开始上课：34 班
    since = now
    db.set_flag("session", json.dumps(
        {"klass": "34", "label": "第1节", "started_at": since}, ensure_ascii=False))

    # 34 班三人只轮询签到（touch），没人交卷
    for name, host, ip in [("王一", "PC31", "10.0.0.31"), ("王二", "PC32", "10.0.0.32"),
                           ("王三", "PC33", "10.0.0.33")]:
        db.touch({"klass": "34", "student": name, "host": host}, ip)

    # ---------------- ① 只签到没交卷 → 卡片都在 ----------------
    r = ov.students(klass=None, day=None, within=None, demo=False)
    items = _items(r)
    assert {x["student"] for x in items} == {"王一", "王二", "王三"}, items
    assert all(x["online"] for x in items), items
    assert all(x["count"] == 0 for x in items), items

    # ---------------- ② 王一交卷 → 带本堂成绩；另两人仍在 ----------------
    time.sleep(1.1)
    db.add({"klass": "34", "student": "王一", "host": "PC31", "qid": 301001,
            "subject": "word", "score": 1, "total": 1, "seconds": 5,
            "ts": int(time.time())}, "10.0.0.31")
    items = _items(ov.students(klass=None, day=None, within=None, demo=False))
    by = {x["student"]: x for x in items}
    assert set(by) == {"王一", "王二", "王三"}, by
    assert by["王一"]["count"] == 1 and by["王一"]["lastQid"] == 301001, by["王一"]
    assert by["王二"]["count"] == 0 and by["王三"]["count"] == 0, by

    # ---------------- ③ 31 班旧记录不混进本堂 ----------------
    assert all(x["klass"] == "34" for x in items), items

    # ---------------- ④ 课中切班看历史（klass=31, day=all）----------------
    items31 = _items(ov.students(klass="31", day="all", within=None, demo=False))
    assert {x["student"] for x in items31} == {"李一", "李二"}, items31
    assert all(x["klass"] == "31" for x in items31), items31

    # ---------------- ⑤ 具体日期查仍走 reports 口径 ----------------
    today = time.strftime("%Y-%m-%d", time.localtime())
    items_day = _items(ov.students(klass="34", day=today, within=None, demo=False))
    assert [x["student"] for x in items_day] == ["王一"], items_day

    # ---------------- ⑥ 下课 → 不再按上课时间/班级锁 ----------------
    db.set_flag("session", "{}")
    items_all = _items(ov.students(klass=None, day=None, within=None, demo=False))
    assert {x["student"] for x in items_all} == {"王一", "王二", "王三", "李一", "李二"}, items_all

    print("OK 625 students session cards (seen-only + report + switch class + date + archive)")


if __name__ == "__main__":
    main()

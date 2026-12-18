# -*- coding: utf-8 -*-
"""6.2.2 回归：混班练习 + 未上课下发门禁 + 课中可切班 + 历史数据并源。

覆盖点：
  ① 未上课下发被拦（NO_SESSION）；单班授课不填班级被拦（NO_KLASS）；非法 mode。
  ② 混班练习开课：session.mixed=True、klass 为空；session_state 报 mode=mixed。
  ③ 混班开课后下发不再拦，klass 为空（全体可见）。
  ④ _filter：课中显式 day="all"/某天 → 照办不套本堂；day="session"/不传 → 本堂；
     下课之后不传 → 不锁。
  ⑤ 混班任务：空班级按当前课堂补成 '*'（跨班任务）；按班查列表也带出；
     进度行记学生真实班级（task_progress("26") 有、("27") 没有）。
  ⑥ 数据并源：下课归档进 lesson_reports 后，错题清单 / 按题排行仍能查到
     （reports ∪ lesson_reports），且加 day="session" 时仍只取上课以来的。

跑法：``.venv\\Scripts\\python.exe tools\\test_622_mixed_class.py``
"""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.responses import JSONResponse  # noqa: E402

from core import state as kstate  # noqa: E402
from core.routers import assign as assign_router  # noqa: E402
from core.routers import pets as pets_router  # noqa: E402
from core.routers import teacher as router  # noqa: E402
from core.routers.teacher_parts import session as session_part  # noqa: E402
from core.schemas import AssignSetBody, SessionActionBody  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402

FAIL = json.dumps([{"op": "setIndent", "label": "段落缩进", "sub": 1,
                    "sub_text": "首行缩进2字符"}], ensure_ascii=False)


def _status(r):
    return getattr(r, "status_code", None) if isinstance(r, JSONResponse) else None


def main():
    tmp = Path(tempfile.mkdtemp(prefix="xk-622-"))
    db = TeacherDB(str(tmp / "teacher.db"))
    router._DB = db
    kstate.STATE.mode = "teacher"
    session_part._classroom_dir = lambda: tmp       # 下课归档落到临时目录

    # ---------------- ① 门禁 ----------------
    r = router.assign_set({"ids": [6101]})
    assert _status(r) == 400 and b"NO_SESSION" in r.body, r.body
    r = assign_router.assign_set(AssignSetBody(ids=[6101], duration=60))
    assert _status(r) == 400 and b"NO_SESSION" in r.body, r.body
    assert db.assign_get() in (None, {}, {"ids": []}) or not (db.assign_get() or {}).get("ids")

    # 单班授课必须填班级；非法 mode 直接拒
    r = router.session_action(SessionActionBody(action="start", mode="single", klass=""))
    assert _status(r) == 400 and b"NO_KLASS" in r.body
    r = router.session_action(SessionActionBody(action="start", mode="banana", klass="26"))
    assert _status(r) == 400 and b"BAD_MODE" in r.body
    assert db.session() == {}

    # ---------------- ② 混班开课 ----------------
    r = router.session_action(SessionActionBody(action="start", mode="mixed", klass="26"))
    assert r["ok"] and r["data"]["on"], r
    s = db.session()
    assert s.get("mixed") is True and s.get("klass") == "", s
    st = session_part.session_state()["data"]
    assert st["on"] and st["mixed"] and st["mode"] == "mixed", st
    since = int(s["started_at"])

    # ---------------- ③ 混班开课后下发 ----------------
    r = router.assign_set({"ids": [6101], "duration": 60})
    assert r.get("ok"), r
    a = db.assign_get()
    assert a and a.get("ids") == [6101] and str(a.get("klass") or "") == "", a
    # 有课堂 klass 里带了班级的混班：误传 klass 也被忽略（session 为空 klass）

    # ---------------- ④ _filter 口径 ----------------
    f = router._filter("31", "all")
    assert f["klass"] == "31" and not f["day"], f          # 课中选「全部」= 照办
    f = router._filter(None, "all")
    assert not f["day"], f
    f = router._filter(None, "session")
    assert f["day"] == "session", f
    f = router._filter(None, "")
    assert f["day"] == "session" and f["klass"] is None, f  # 不传 → 老口径：本堂
    f = router._filter("31", "")
    assert f["klass"] == "31" and f["day"] == "session", f

    # ---------------- ⑤ 混班跨班任务 ----------------
    r = router.teacher_task_create({"template": "correct_n", "name": "全对 2 题得 1 星",
                                    "target": 2, "reward_points": 1})
    assert r.get("ok"), r
    items = router.teacher_tasks("31")["data"]["items"]
    assert any(it.get("klass") == "*" for it in items), items
    items_all = router.teacher_tasks("")["data"]["items"]
    assert items_all, items_all
    # 进度行记学生真实班级
    db.task_report("26", "张三", 6101, is_full=True)
    p26 = db.task_progress("26")["items"]
    p27 = db.task_progress("27")["items"]
    assert any(it["student"] == "张三" for it in p26), p26
    assert not any(it["student"] == "张三" for it in p27), p27

    # ---------------- ⑥ 成绩并源（归档后仍能查历史） ----------------
    now = int(time.time())
    now_in = now + 2
    db.con.execute(
        "INSERT INTO reports(klass,student,qid,subject,score,total,seconds,ts,"
        "qtitle,failed_items) VALUES(?,?,?,?,?,?,?,?,?,?)",
        ("26", "张三", 6101, "Word", 6, 10, 120, now_in, "设置段落缩进", FAIL))
    db.con.commit()
    assert [w[3] for w in db.wrong_items(klass="26")] == [6101]
    assert db.ranking(6101, klass="26")

    # 下课：reports → lesson_reports（归档）
    r = router.session_action(SessionActionBody(action="end"))
    assert r.get("ok"), r
    assert db.session() == {}
    assert db.con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0
    assert db.con.execute("SELECT COUNT(*) FROM lesson_reports").fetchone()[0] >= 1

    # 归档后：长期数据仍查得到（错题 / 排行）；「全部」不锁，session 只取上课以来
    rows = db.wrong_items(include_demo=False, klass="26", day=None)
    assert [w[2] for w in rows] == ["张三"] and [w[3] for w in rows] == [6101], rows
    rows_s = db.wrong_items(include_demo=False, klass="26", day="session")
    assert [w[2] for w in rows_s] == ["张三"], rows_s      # ts>=since 仍命中
    rk = db.ranking(6101, include_demo=False, klass="26", day=None)
    assert any(x["student"] == "张三" for x in rk), rk
    rk_s = db.ranking(6101, include_demo=False, klass="26", day="session")
    assert any(x["student"] == "张三" for x in rk_s), rk_s
    # 下课之后 _filter 不再强套本堂
    f = router._filter(None, "")
    assert not f["day"], f

    # 宠物口径：课后按传入班；课中传了班就按它查
    sc = pets_router._teacher_scope("31")
    assert sc == ("31", 0), sc

    print("OK 622 mixed-class / gate / switch-class")


if __name__ == "__main__":
    main()
# -*- coding: utf-8 -*-
"""7.2.0 回归：7.1.0 真机课堂暴露的四条数据链故障。

背景（2026-12-23 五中机房实测）：
  老师上完一节课发现「班级名单 / 座位表没了、导入名单失败、学情与错题像是丢了」。
  查下来数据本身在（864 条明细完整），是三个代码 bug 让它看起来像丢了，
  加上一条错误文案把排查带偏。本套件把这四件事钉住：

  ① 名单导入：db 层与路由层都不再 ImportError（7.1.0 是 `from .. import validate`），
     且格式不合规的行逐条回给界面，不静默丢弃。
  ② 学情并源：下课归档（reports 被清空）之后，薄弱算子 / 学生薄弱 / 学生逐条
     仍能从 lesson_reports 读到 —— 7.1.0 的三处只查 reports，归档后必然全空。
  ③ 一次下课只建一条课堂记录，起止时间按明细真实 ts 推导；重启迁移不重复建。
  ④ 前端 500 不再被写成「内核未连接」（静态断言 api.ts 的透传分支还在）。

跑法：``.venv\\Scripts\\python.exe tools\\test_720_datachain.py``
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
from core.routers.teacher_parts import roster as roster_part  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402

FAIL_ITEM = json.dumps([{
    "sub": 1, "label": "正文字体", "op": "文本块-文本块字体名称",
    "rid": 936, "prop": "22041", "sub_text": "把正文设成宋体",
}], ensure_ascii=False)


def _tmpdb():
    tmp = Path(tempfile.mkdtemp(prefix="xk-720-"))
    return TeacherDB(str(tmp / "teacher.db")), tmp


def _seed_reports(db, klass="31", names=("张三", "李四"), day_offset=(-1800, -900)):
    """插几条带错点的上报，ts 落在过去半小时内。"""
    now = int(time.time())
    for i, n in enumerate(names):
        db.con.execute(
            "INSERT INTO reports(klass,student,host,qid,subject,score,total,"
            "seconds,failed_ops,ts,ip,qtitle,failed_items,client_ts,rid,used_hint,demo) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (klass, n, "172.16.15.1%d" % (i + 1), 301001, "word", 8, 10, 90,
             "", now + day_offset[i % len(day_offset)], "10.0.0.%d" % (i + 1),
             "第一题", FAIL_ITEM, 0, None, 0, 0))
    db.con.commit()


def t1_import():
    db, _ = _tmpdb()
    r = db.roster_import(
        [("31", "张三", "3"), ("31", "李四", ""), ("abc", "王五", ""), ("31", "Tom", "")],
        "paste", "B1")
    assert r["added"] == 2, r
    assert r["exists"] == 0, r
    assert len(r["invalid"]) == 2, r
    assert {x["klass"] for x in r["invalid"]} == {"abc", "31"}, r

    # 路由层：7.1.0 就是这一层炸 ImportError → 500 → 界面说「内核未启动」
    router._DB = db
    kstate.STATE.mode = "teacher"
    resp = roster_part.roster_import(
        {"rows": [["31", "张三", "3"], ["31", "赵六", "7"]], "batch": "B2"})
    assert resp["ok"], resp
    assert resp["data"]["added"] == 1 and resp["data"]["exists"] == 1, resp
    print("  OK ① 名单导入 db/路由两层都通，非法行逐条回")


def t2_diag_union():
    db, tmp = _tmpdb()
    _seed_reports(db)
    assert db.weak_ops(10), "前提：未归档时弱算子应来自 reports"
    db.archive_all(label="课1", folder=str(tmp / "arc"), klass="31")
    assert db.q.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0, "归档应清空 reports"
    assert db.q.execute("SELECT COUNT(*) FROM lesson_reports").fetchone()[0] == 2

    wo = db.weak_ops(10)
    sw = db.student_weak("张三", klass="31")
    sd = db.student_detail("张三", klass="31")
    assert wo, "归档后 weak_ops 仍为空（7.1.0 故障复现）"
    assert sw, "归档后 student_weak 仍为空"
    assert sd, "归档后 student_detail 仍为空"
    assert sw[0]["rid"] == 936 and sw[0]["prop"] == "22041", sw[0]
    print("  OK ② 归档后学情三处仍可见（弱算子 %d / 弱点 %d / 明细 %d）"
          % (len(wo), len(sw), len(sd)))


def t3_one_lesson():
    db, tmp = _tmpdb()
    _seed_reports(db)
    now = int(time.time())
    db.archive_all(label="课2", folder=str(tmp / "arc"), klass="31")

    les = db.q.execute(
        "SELECT id,started_at,ended_at,source_archive_id FROM lessons").fetchall()
    assert len(les) == 1, "一次下课应只建一条课堂记录，实际 %d 条" % len(les)
    lid, started, ended, src = les[0]
    aid = db.q.execute("SELECT id FROM archives").fetchone()[0]
    assert src == aid, "课堂记录应挂到本次归档（%r != %r）" % (src, aid)
    assert ended - started >= 600, "课堂时长应按明细推导，实际 %d 秒" % (ended - started)
    lr = db.q.execute(
        "SELECT lesson_id,COUNT(*) FROM lesson_reports GROUP BY lesson_id").fetchall()
    assert lr == [(lid, 2)], lr

    db._migrate_v500()          # 模拟下次启动的迁移器
    again = db.q.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]
    assert again == 1, "重启迁移后不应再建课堂记录，实际 %d 条" % again
    print("  OK ③ 一次下课一条课堂记录，时长 %d 秒，重启不重复" % (ended - started))


def t4_error_text():
    src = (ROOT / "desktop" / "src" / "lib" / "api.ts").read_text(encoding="utf-8")
    assert "内核报错（HTTP" in src, "500 应原样透出后端报错，而不是说成内核未启动"
    assert "body?.detail" in src, "应读取后端的 detail 字段"
    print("  OK ④ 前端 500 透出后端 detail")


def main():
    print("7.2.0 数据链回归")
    t1_import()
    t2_diag_union()
    t3_one_lesson()
    t4_error_text()
    print("ALL OK (7.2.0 数据链 4 组)")


if __name__ == "__main__":
    main()

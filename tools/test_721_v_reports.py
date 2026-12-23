# -*- coding: utf-8 -*-
"""7.2.1 回归：成绩口径单一真源（v_reports）+ 一键清空名单的保险。

背景（2026-12-23 复盘）：
  「学情/错题/日期/学生页在归档后变空」这个 bug 修了三次还没修完，根因不是手滑，
  而是「哪些成绩算数」这条口径散在十几处 SQL 里，有的查 reports（下课即清空）、
  有的并 lesson_reports。本套件把治法钉住，防止有人再往单表口径上打补丁：

  ① 视图 v_reports = reports ∪ lesson_reports，列与 reports 对齐、vkey 唯一；
  ② 归档（reports 清空）之后，日期清单 / 班级清单 / 按日学生名单 / 概览仍有数；
  ③ 归档 JSON 带上了 roster 与 seat_log（整库丢了还能从归档抄回名单）；
  ④ 一键清空名单：人数对不上整单拒绝；对得上则先备份再删，并留审计。

跑法：``.venv\\Scripts\\python.exe tools\\test_721_v_reports.py``
"""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402

ok_n = fail_n = 0


def check(name, cond, extra=""):
    global ok_n, fail_n
    if cond:
        ok_n += 1
        print("  OK   %s %s" % (name, extra))
    else:
        fail_n += 1
        print("  FAIL %s %s" % (name, extra))


def _tmpdb():
    tmp = Path(tempfile.mkdtemp(prefix="xk-721-"))
    return TeacherDB(str(tmp / "teacher.db")), tmp


def _seed(db, klass="31", n=6, ts=None):
    """往活动表插 n 条成绩（含题名），模拟一堂课。"""
    ts = int(ts or (time.time() - 3600))
    cols = ("klass,student,host,qid,subject,score,total,seconds,failed_ops,"
            "ts,ip,qtitle,failed_items,client_ts,rid,used_hint,demo")
    for i in range(n):
        db.con.execute(
            "INSERT INTO reports(%s) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)" % cols,
            (klass, "学生%d" % (i + 1), "PC%02d" % i, 301001 + i, "word",
             8, 10, 60, "", ts + i, "172.16.0.%d" % i,
             "第%d题的题面" % (i + 1), "", ts + i, "rid-%d-%d" % (ts, i), 0, 0))
    db.con.commit()


def _lesson(db, klass="31", n=4, ts=None):
    """往长期明细直接插 n 条（模拟已归档的历史课）。"""
    ts = int(ts or (time.time() - 86400))
    lid = db.con.execute(
        "INSERT INTO lessons(klass,label,started_at,ended_at,goal,created_at)"
        " VALUES(?,?,?,?,?,?)", (klass, "历史课", ts, ts + 1800, 1, ts)).lastrowid
    for i in range(n):
        db.con.execute(
            "INSERT INTO lesson_reports(lesson_id,klass,student_raw,student,qid,"
            "subject,score,total,seconds,ts,client_ts,failed_items,failed_ops,"
            "module_hint,rid,used_hint,qtitle) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (lid, klass, "老学生%d" % i, "老学生%d" % i, 401001 + i, "excel",
             6, 10, 90, ts + i, ts + i, "", "", "", "lrid-%d" % i, 0,
             "历史第%d题" % (i + 1)))
    db.con.commit()
    return lid


def test_view_shape():
    print("\n① 视图 v_reports")
    db, _ = _tmpdb()
    _seed(db, n=3)
    _lesson(db, n=5)
    rp = db.q.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    lr = db.q.execute("SELECT COUNT(*) FROM lesson_reports").fetchone()[0]
    v = db.q.execute("SELECT COUNT(*) FROM v_reports").fetchone()[0]
    check("并集条数 = 活动表 + 明细", v == rp + lr, "%d = %d + %d" % (v, rp, lr))
    cols_r = {r[1] for r in db.con.execute("PRAGMA table_info(reports)")}
    cols_v = {r[1] for r in db.con.execute("PRAGMA table_info(v_reports)")}
    check("reports 的列在视图里都有", cols_r <= cols_v,
          str(sorted(cols_r - cols_v)))
    vk = [r[0] for r in db.q.execute("SELECT vkey FROM v_reports")]
    check("vkey 唯一（两表 id 撞号也不会 JOIN 膨胀）", len(vk) == len(set(vk)))
    check("题名可从明细读回", any("历史第" in (r[0] or "") for r in db.q.execute(
        "SELECT qtitle FROM v_reports WHERE qid=401001")))


def test_after_archive():
    print("\n② 归档之后（reports 清空）各页面仍有数")
    db, _ = _tmpdb()
    _seed(db, n=6)
    day = db.q.execute(
        "SELECT date(ts,'unixepoch','localtime') FROM reports LIMIT 1").fetchone()[0]
    before_days = db.days()
    check("归档前日期清单非空", bool(before_days), str(before_days))

    n, _s, _c, saved = db.archive_all("回归归档", folder=str(Path(tempfile.gettempdir())))
    check("归档拿到 %d 条" % n, n == 6, str(n))
    rp = db.q.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    check("活动表已清空", rp == 0, str(rp))

    days = db.days()
    check("日期清单仍含归档那天", day in days, str(days))
    kl = db.classes()
    check("班级清单仍含归档班", "31" in kl, str(kl))

    stu = db.students(None, False, "31", day)
    check("按那天的日期查学生名单仍有 %d 人" % len(stu), len(stu) == 6, str(len(stu)))
    ov = db.overview(klass="31")
    check("概览仍有 6 条 / 6 人", ov["reports"] == 6 and ov["students"] == 6,
          str(ov))

    # ③ 归档文件里带名单
    blob = json.loads(Path(saved).read_text(encoding="utf-8"))
    check("归档 JSON 带 roster 键", "roster" in blob, str(list(blob.keys())))
    check("归档 JSON 带 seat_log 键", "seat_log" in blob)


def test_roster_clear():
    print("\n③ 一键清空名单的保险")
    db, _ = _tmpdb()
    for k, names in (("41", ("甲", "乙", "丙")), ("42", ("丁", "戊"))):
        for nm in names:
            db.con.execute(
                "INSERT INTO roster(klass,student,seq,seat,source,batch,updated_at)"
                " VALUES(?,?,?,?,?,?,?)", (k, nm, 0, "", "manual", "b1", int(time.time())))
    db.con.commit()
    check("起始 5 人", db.q.execute("SELECT COUNT(*) FROM roster").fetchone()[0] == 5)

    r = db.roster_clear(klass="", expect=6)
    check("人数对不上 → 拒绝且一行不删",
          r["ok"] is False and r["reason"] == "COUNT_MISMATCH"
          and db.q.execute("SELECT COUNT(*) FROM roster").fetchone()[0] == 5, str(r))

    r = db.roster_clear(klass="41", expect=3)
    check("清一个班删 3 人", r["ok"] and r["removed"] == 3, str(r["removed"]))
    check("备份文件存在", bool(r["backup"]) and Path(r["backup"]).exists(), r["backup"])
    bak = json.loads(Path(r["backup"]).read_text(encoding="utf-8"))
    check("备份里有 3 行原数据", len(bak.get("rows") or []) == 3)
    check("42 班没被牵连",
          db.q.execute("SELECT COUNT(*) FROM roster WHERE klass='42'").fetchone()[0] == 2)

    r = db.roster_clear(klass="", expect=2)
    check("清全部删 2 人", r["ok"] and r["removed"] == 2)
    check("名单已空", db.q.execute("SELECT COUNT(*) FROM roster").fetchone()[0] == 0)
    row = db.con.execute(
        "SELECT value FROM flags WHERE name='roster_clear_last'").fetchone()
    check("留了审计", bool(row) and json.loads(row[0])["removed"] == 2, row[0] if row else "")
    r = db.roster_clear(klass="", expect=0)
    check("空库再清不报错", r["ok"] and r["removed"] == 0)


def main():
    print("7.2.1 成绩口径视图 + 清空名单保险")
    test_view_shape()
    test_after_archive()
    test_roster_clear()
    print("\n%s（%d 项通过 / %d 项失败）" % (
        "全部通过" if not fail_n else "有失败", ok_n, fail_n))
    return 0 if not fail_n else 1


if __name__ == "__main__":
    sys.exit(main())

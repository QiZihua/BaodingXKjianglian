# -*- coding: utf-8 -*-
"""7.2.1 回归：学情概览必须并源 lesson_reports。

7.2.0 只给 `wrong_items` / `weak_ops` / `student_weak` / `student_detail` 做了
`reports ∪ lesson_reports` 并源，**漏了 stats.py 那一层**：

  · `overview()`（首屏四个数）
  · `overview_bundle()`（概览页一次扫描：分布 / 科目 / 难题）
  · `score_dist()` / `subject_rates()` / `hard_questions()` / `question_list()`

而下课归档（`archive_all`）会把 `reports` 清空、明细搬进 `lesson_reports`。
只要查单表，老师在归档之后看到的就是「学情全空」——2026-12-23 真机课堂
（27 班 864 条明细、reports=0）就栽在这里，老师以为数据丢了。

本套件把「单表即空、并源即出」钉住，四组：

  ① reports=0 + lesson_reports 有数据 → overview 出数
  ② overview_bundle 的 ov / dist / subjects / hard 与四个单独函数逐项一致
  ③ 四个单独函数在仅 lesson_reports 时全部非空
  ④ 走一遍 archive_all：reports 被清空后 overview 读数不归零

跑法：``.venv\\Scripts\\python.exe tools\\test_721_overview.py``
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402

OK = 0
BAD = []


def ok(msg):
    global OK
    OK += 1
    print(f"  OK   {msg}")


def bad(msg):
    BAD.append(msg)
    print(f"  FAIL {msg}")


def _tmpdb():
    tmp = Path(tempfile.mkdtemp(prefix="xk-721-"))
    return TeacherDB(str(tmp / "teacher.db")), tmp


def _seed_archived(db, klass="27", n=40):
    """只往 lesson_reports 写（模拟"已归档"），reports 保持 0 行。"""
    now = int(time.time())
    db.con.execute(
        "INSERT INTO lessons(id, source_archive_id, klass, started_at, ended_at, created_at)"
        " VALUES(1, 0, ?, ?, ?, ?)", (klass, now - 1800, now, now))
    for i in range(n):
        qid = 301001 if i % 2 == 0 else 410001
        subj = "word" if qid == 301001 else "ppt"
        score = 10.0 if i % 3 else 6.0
        db.con.execute(
            "INSERT INTO lesson_reports(lesson_id, klass, student_raw, student,"
            " qid, subject, score, total, seconds, ts, rid)"
            " VALUES(1, ?, ?, ?, ?, ?, ?, 10.0, 60, ?, ?)",
            (klass, f"学生{i % 5}", f"学生{i % 5}", qid, subj,
             score, now - 1800 + i * 5, f"t-{i}"))
    db.con.commit()


def main() -> int:
    print("7.2.1 学情概览并源回归")
    db, _ = _tmpdb()
    _seed_archived(db, n=40)
    n_reports = db.con.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    n_lr = db.con.execute("SELECT COUNT(*) FROM lesson_reports").fetchone()[0]

    # ① overview 并源
    ov = db.overview(klass="27")
    if n_reports == 0 and n_lr == 40 and ov["reports"] == 40 and ov["students"] == 5:
        ok(f"① reports=0/明细 40 → overview 读到 {ov['reports']} 条 / {ov['students']} 人")
    else:
        bad(f"① overview 未并源：reports={n_reports} lr={n_lr} ov={ov}")
    if ov["rate"] > 0 and ov["full"] > 0 and ov["questions"] == 2:
        ok(f"① 命中率 {ov['rate']:.3f} / 满分 {ov['full']} / 题数 {ov['questions']}")
    else:
        bad(f"① 汇总字段异常：{ov}")

    # ② bundle 与单独函数一致
    b = db.overview_bundle(klass="27")
    same_ov = b["ov"] == db.overview(klass="27")
    same_dist = [tuple(x) for x in b["dist"]] == [tuple(x) for x in db.score_dist(klass="27")]
    # 科目只比内容不比顺序：人次相同时两边的 ORDER BY 来源不同（字典首现 vs SQL 字母序）
    same_sub = ({k: (n, round(r, 6)) for k, n, r in b["subjects"]}
                == {k: (n, round(r, 6)) for k, n, r in db.subject_rates(klass="27")})
    hard_b = [tuple(x[:1]) + tuple(x[3:]) for x in b["hard"]]
    hard_s = [tuple(x[:1]) + tuple(x[3:]) for x in db.hard_questions(klass="27")]
    if same_ov and same_dist and same_sub:
        ok("② bundle 的 ov / dist / subjects 与单独函数逐项一致")
    else:
        bad(f"② bundle 不一致：ov={same_ov} dist={same_dist} sub={same_sub}")
    if hard_b == hard_s:
        ok(f"② bundle 的 hard 与 hard_questions 一致（{len(hard_b)} 条）")
    else:
        bad(f"② hard 不一致：bundle={hard_b[:2]} single={hard_s[:2]}")

    # ③ 四个单独函数非空
    sd = db.score_dist(klass="27")
    sr = db.subject_rates(klass="27")
    hq = db.hard_questions(klass="27")
    ql = db.question_list(klass="27")
    if sum(c for _, c in sd) == 40:
        ok(f"③ score_dist 并源：合计 {sum(c for _, c in sd)} 人次")
    else:
        bad(f"③ score_dist 人次不对：{sd}")
    if sr and sr[0][1] == 20 and {r[0] for r in sr} == {"word", "ppt"}:
        ok(f"③ subject_rates 并源：{sr}")
    else:
        bad(f"③ subject_rates 异常：{sr}")
    if hq and len({r[0] for r in hq}) == 2:
        ok(f"③ hard_questions 并源：{len(hq)} 条")
    else:
        bad(f"③ hard_questions 异常：{hq}")
    if len(ql) == 2:
        ok(f"③ question_list 并源：{ql}")
    else:
        bad(f"③ question_list 异常：{ql}")

    # ④ 真走一次 archive_all：reports 被清空后概览不归零
    db.con.execute(
        "INSERT INTO reports(klass,student,host,qid,subject,score,total,seconds,ts)"
        " VALUES('27','学生0','PC01',301001,'word',10.0,10.0,50,?)", (int(time.time()),))
    db.con.commit()
    before = db.overview(klass="27")["reports"]
    db.archive_all()
    after_reports = db.con.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    after = db.overview(klass="27")["reports"]
    if before == 41 and after_reports == 0 and after >= 40:
        ok(f"④ 归档前 {before} → reports 清为 0 → 概览仍读到 {after}（来自明细）")
    else:
        bad(f"④ 归档后概览异常：before={before} reports={after_reports} after={after}")

    print()
    if BAD:
        print(f"FAILED: {len(BAD)} 项")
        for m in BAD:
            print("  -", m)
        return 1
    print(f"全部通过（{OK} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""6.2 清洗时确认的两处口径回归。

① 讲义清单不能塞"全班都已改对"的题（``students == 0``）——屏幕上有
   「只看未改对」开关挡着，导出这一路原先没有，24 题的清单里能有 14 道
   谁都不用看。
② 下课归档的 ``seen`` 必须按本堂班级过滤，否则签到人次会把别班机位算进来。

跑法：``.venv\\Scripts\\python.exe tools\\test_620_handout_seen.py``
"""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.routers import teacher as _teacher  # noqa: E402  （先过 teacher，解循环导入）
from core.routers.teacher_parts import diagnosis  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402

_pending_items = diagnosis._pending_items
_txt_class_handout = diagnosis._txt_class_handout
_write_wrong_txt = diagnosis._write_wrong_txt
assert _teacher._write_wrong_txt is _write_wrong_txt  # teacher 的门面仍指向同一函数


def _item(qid, students, attempts=30, rate=None, sub="Excel"):
    return {"qid": qid, "subject": sub, "title": "题%d" % qid,
            "rate": (rate if rate is not None else (0.0 if not attempts else
                                                    students / attempts)),
            "students": students, "attempts": attempts, "subs": []}


def test_handout_filter(tmp: Path):
    snap = {"items": [_item(6101, 12), _item(6102, 0), _item(6103, 3)],
            "people": []}

    pend = _pending_items(snap)
    assert [it["qid"] for it in pend] == [6101, 6103], pend

    txt = _txt_class_handout(snap, "27", "12月16日", "09:00", "按当前筛选")
    assert "共 2 道题有失分" in txt, txt
    assert "6102" not in txt, txt
    assert "6101" in txt and "6103" in txt, txt
    # 序号要连排，不能因为过滤出现 1. 3.
    assert "2. 题 6103" in txt, txt

    # 全班都改对：不写空讲义（只有抬头没有内容的纸没意义）
    snap_all_ok = {"items": [_item(6102, 0)], "people": []}
    files, n_class, n_each = _write_wrong_txt(
        snap_all_ok, "class", folder=tmp, stamp="空讲义", klass="27")
    assert files == [] and n_class == 0 and n_each == 0, (files, n_class, n_each)

    # 有题要重做时正常写一份，且文件里只有该题
    files, n_class, _ = _write_wrong_txt(
        snap, "class", folder=tmp, stamp="有讲义", klass="27")
    assert n_class == 1 and len(files) == 1, (files, n_class)
    body = Path(files[0]).read_text(encoding="utf-8-sig")
    assert "6102" not in body and "6101" in body, body


def test_archive_seen_by_klass(tmp: Path):
    db = TeacherDB(str(tmp / "teacher.db"))
    now = int(time.time())
    for klass, student, host in (("26", "张三", "pc01"), ("26", "李四", "pc02"),
                                 ("27", "王五", "pc03")):
        db.con.execute(
            "INSERT INTO seen(klass, student, host, ip, last_seen) "
            "VALUES(?,?,?,?,?)", (klass, student, host, "192.168.1.9", now))
    for klass, student, qid in (("26", "张三", 1), ("27", "王五", 2)):
        db.con.execute(
            "INSERT INTO reports(klass, student, qid, score, total, ts) "
            "VALUES(?,?,?,?,?,?)", (klass, student, qid, 1, 1, now))
    db.con.commit()

    _r, n_seen, _c, saved = db.archive_all(
        "26班测试", folder=tmp, filename="26_成绩归档.json", klass="26")
    assert n_seen == 2, n_seen                       # 只封存本班两人
    left = [r[0] for r in db.con.execute("SELECT klass FROM seen").fetchall()]
    assert left == ["27"], left                      # 别班的机位留着
    assert db.con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0

    blob = json.loads(Path(saved).read_text(encoding="utf-8"))
    assert len(blob["seen"]) == 2, blob["seen"]
    assert {r["klass"] for r in blob["seen"]} == {"26"}, blob["seen"]

    # 不传 klass ＝ 老行为（整表封存、整表清空）
    db.con.execute(
        "INSERT INTO seen(klass, student, host, ip, last_seen) "
        "VALUES(?,?,?,?,?)", ("28", "赵六", "pc04", "192.168.1.9", now))
    db.con.commit()
    _r2, n_seen2, _c2, saved2 = db.archive_all(
        "全部", folder=tmp, filename="all_成绩归档.json")
    assert n_seen2 == 2, n_seen2                     # 27 班 1 人 + 28 班 1 人
    assert db.con.execute("SELECT COUNT(*) FROM seen").fetchone()[0] == 0
    blob2 = json.loads(Path(saved2).read_text(encoding="utf-8"))
    assert len(blob2["seen"]) == 2, blob2["seen"]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="xk-620-clean-"))
    test_handout_filter(tmp)
    test_archive_seen_by_klass(tmp)
    print("OK 620 handout/seen clean")


if __name__ == "__main__":
    main()
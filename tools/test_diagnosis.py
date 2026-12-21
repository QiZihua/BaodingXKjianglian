# -*- coding: utf-8 -*-
"""6.3.1 学情诊断口径回归（此前 31 套里没有任何 diagnosis 测试）。

覆盖这轮口径纠偏的每一条：
1. 每题最后一次提交：先错后对 = 对；先对后错 = 错。
2. 帮扶分层单一来源：laggards.level / summary 与 overview 完全一致；
   「overall 0.80 + 3 个顽固点」的学生不再被判红（旧 rule: stubborn>=3 即红）。
3. 顽固点新定义：历史错、最近一次已改对 → 不算顽固；最近一次仍错且跨 >=2 天 → 算。
4. recent_below 按题去重：同一题错 5 次只算 1 道低分题。
5. 成长/进步：用「每天每题最后一次」的日均比较，提前错、近期对 → improving。
6. 个人报告与 overview 并轨：模块集合 / 掌握度 / overall 完全同数，rate ∈ [0,1]；
   同一天同一题做对 12 次不再把掌握度放大成 1200%（旧权重多乘 len(rates)）。
7. 科目感知映射：字号 excel→单元格格式、ppt→文字格式；老师按科目改映射即时生效。
8. 动作句/路径型标签模式归并（win 文件操作 6 大类）+ choice 题 label 落「选择判断」。
9. 缓存：key=(klass, 窗口标签) 不随调用增长；LRU 上限；数值 since 归到命名窗口。
10. 时间窗口：7d 排除 20 天前的记录，30d/all 包含。
11. 老库迁移：旧 kpoint_map(label 主键) 就地重建为 (label, subject)，旧行保留；
    种子 seed2 补灌；二次打开幂等。
"""
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import kpoint_seed  # noqa: E402
from src.checker.choice import grade  # noqa: E402
from src.report_view import failed_of  # noqa: E402
from src.teacher import diagnosis as diag  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402

DAY = 86400
NOW = int(time.time())


def rpt(db, klass, stu, qid, sc, tt, ts, subj, fails=None):
    """往活动表 reports 插一条提交。fails: [(op, label), ...]"""
    fails = fails or []
    fi = json.dumps([{"op": op, "label": lb} for op, lb in fails], ensure_ascii=False)
    fo = json.dumps([op for op, _ in fails], ensure_ascii=False)
    db.con.execute(
        "INSERT INTO reports(klass,student,host,qid,subject,score,total,seconds,"
        "failed_ops,ts,ip,qtitle,failed_items,client_ts,rid,used_hint,demo) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
        (klass, stu, "h", qid, subj, sc, tt, 10, fo, ts, "", "t", fi, ts, None, 0))


def build(db):
    K = "T1"
    # 甲：加粗先错两次（两天）后改对 → 不顽固；excel/ppt 字号各做对 → 三个模块 100%
    for dd, sc in ((12, 0), (8, 0)):
        rpt(db, K, "甲", 90001, sc, 5, NOW - dd * DAY, "word", [("字-加粗", "加粗")])
    rpt(db, K, "甲", 90001, 5, 5, NOW - 2 * DAY, "word")
    rpt(db, K, "甲", 90002, 0, 5, NOW - 10 * DAY, "excel", [("op", "字号")])
    rpt(db, K, "甲", 90002, 5, 5, NOW - 3 * DAY, "excel")
    rpt(db, K, "甲", 90003, 5, 5, NOW - 3 * DAY, "ppt", [("op", "字号")])
    # 乙：18 题对 15 题（overall≈0.845 绿），3 道错题各带 1 个考点、跨两天且最近仍错 → 顽固 3
    rpt(db, K, "乙", 90011, 0, 5, NOW - 12 * DAY, "word", [("字-加粗", "加粗")])
    rpt(db, K, "乙", 90011, 0, 5, NOW - 8 * DAY, "word", [("字-加粗", "加粗")])
    rpt(db, K, "乙", 90012, 0, 5, NOW - 12 * DAY, "excel", [("op", "字号")])
    rpt(db, K, "乙", 90012, 0, 5, NOW - 8 * DAY, "excel", [("op", "字号")])
    rpt(db, K, "乙", 90013, 0, 5, NOW - 12 * DAY, "ppt", [("op", "字号")])
    rpt(db, K, "乙", 90013, 0, 5, NOW - 8 * DAY, "ppt", [("op", "字号")])
    for i in range(15):   # 先错后改对：最后一次全对，不再是顽固点
        rpt(db, K, "乙", 90020 + i, 0, 5, NOW - 12 * DAY, "word", [("字-加粗", "加粗")])
        rpt(db, K, "乙", 90020 + i, 5, 5, NOW - 3 * DAY, "word")
    # 丙：真薄弱（5 题错 4）→ 红
    for i in range(4):
        rpt(db, K, "丙", 90031 + i, 0, 5, NOW - 5 * DAY, "word", [("字-加粗", "加粗")])
    rpt(db, K, "丙", 90035, 5, 5, NOW - 5 * DAY, "word")
    # 丁：更早两天全错、近期两天全对 → improving，且已改对不算顽固
    for dd in (45, 44):
        rpt(db, K, "丁", 90041, 0, 5, NOW - dd * DAY, "excel", [("op", "字号")])
        rpt(db, K, "丁", 90042, 0, 5, NOW - dd * DAY, "excel", [("op", "字号")])
    for dd in (10, 9):
        rpt(db, K, "丁", 90041, 5, 5, NOW - dd * DAY, "excel")
        rpt(db, K, "丁", 90042, 5, 5, NOW - dd * DAY, "excel")
    # 戊：同一题今天错 5 次 → recent_below 记 1 道题（不是 5 次）
    for i in range(5):
        rpt(db, K, "戊", 90051, 0, 5, NOW - 100 - i * 60, "word", [("字-加粗", "加粗")])
    # 庚：先错一次，今天再把同一题做对 12 次 → 掌握度必须恰为 1.0（旧实现会放大 12 倍）
    rpt(db, K, "庚", 90061, 0, 5, NOW - 3 * DAY, "excel", [("op", "字号")])
    for i in range(12):
        rpt(db, K, "庚", 90061, 5, 5, NOW - 200 - i * 60, "excel")
    # 辛：选择题答错（新 label「选择判断」+ 老 label「choice」都归到选择判断模块）
    rpt(db, K, "辛", 90071, 0, 3, NOW - 2 * DAY, "choice", [("choice", "选择判断")])
    rpt(db, K, "辛", 90072, 0, 2, NOW - 1 * DAY, "choice", [("choice", "choice")])
    # 壬：唯一一条 20 天前 → 7d 窗口不该出现，30d/all 应出现
    rpt(db, K, "壬", 90081, 0, 5, NOW - 20 * DAY, "word", [("字-加粗", "加粗")])
    # 癸：Windows 路径型标签 → 模式归并到「文件与文件夹查找」
    rpt(db, K, "癸", 90091, 0, 5, NOW - 2 * DAY, "win",
        [("文件存在", "文件 WINKT\\EXAM9-2\\统计.xlsx")])
    db.con.commit()


def main():
    db = TeacherDB(Path(tempfile.mkdtemp()) / "diag631.db")
    build(db)
    diag.clear_cache()
    K = "T1"

    # ---------- 1/2/3/4/5 概览 + 帮扶 ----------
    ov = diag.overview(db, K, "all")
    stu = {s["student"]: s for s in ov["students"]}
    assert set(stu) == {"甲", "乙", "丙", "丁", "戊", "庚", "辛", "壬", "癸"}, set(stu)
    assert stu["甲"]["mastery"].get("字体格式") == 1.0, stu["甲"]["mastery"]
    assert stu["甲"]["mastery"].get("单元格格式") == 1.0, stu["甲"]["mastery"]
    assert stu["甲"]["mastery"].get("文字格式") == 1.0, stu["甲"]["mastery"]
    assert stu["甲"]["overall"] == 1.0 and stu["甲"]["level"] == "green"
    assert stu["乙"]["overall"] >= 0.8 and stu["乙"]["level"] == "green", stu["乙"]
    assert stu["丙"]["level"] == "red"
    assert "文件与文件夹查找" in ov["modules"], ov["modules"]
    assert stu["壬"]["mastery"].get("字体格式") == 0.0

    lg = diag.laggards(db, K, "all")
    assert lg["summary"] == {"red": ov["summary"]["red"], "amber": ov["summary"]["amber"],
                             "green": ov["summary"]["green"]}, (lg["summary"], ov["summary"])
    assert lg["summary"] == {"red": 5, "amber": 0, "green": 4}, lg["summary"]
    lm = {p["student"]: p for lv in ("red", "amber", "green") for p in lg[lv]}
    for name, p in lm.items():
        assert p["level"] == stu[name]["level"], (name, p["level"], stu[name]["level"])
        assert p["overall"] == stu[name]["overall"], (name, p["overall"], stu[name]["overall"])
    # 乙：0.80 + 顽固 3 → 绿（旧规则判红）
    assert lm["乙"]["level"] == "green" and lm["乙"]["stubborn_count"] == 3, lm["乙"]
    # 甲/丁：历史错但最近改对 → 不顽固
    assert lm["甲"]["stubborn_count"] == 0, lm["甲"]
    assert lm["丁"]["stubborn_count"] == 0, lm["丁"]
    # 戊：同题错 5 次只算 1 道低分题
    assert lm["戊"]["recent_below"] == 1, lm["戊"]
    assert lm["戊"]["stubborn_count"] == 0  # 只有 1 天，不满足跨天
    # 丁：更早全错、近期全对 → improving
    assert lm["丁"]["improving"] is True and lm["丁"]["growth"] >= 0.9, lm["丁"]
    assert lg["red"] and lg["red"][0]["level"] == "red"
    for p in lg["green"]:
        assert p["improving"] in (True, False)

    # ---------- 6 个人报告并轨 ----------
    for name in ("甲", "乙", "庚"):
        rep = diag.student_report(db, K, name, "all")
        o = stu[name]
        assert rep["overall_now"] == o["overall"], (name, rep["overall_now"], o["overall"])
        assert {m["module"] for m in rep["modules"]} == set(o["mastery"]), name
        for m in rep["modules"]:
            assert m["rate"] == o["mastery"][m["module"]], (name, m)
            assert 0.0 <= m["rate"] <= 1.0, (name, m)
        assert rep["timeline"], name
        assert rep["lesson_timeline"], name
    rep_g = diag.student_report(db, K, "庚", "all")
    assert [m["rate"] for m in rep_g["modules"] if m["module"] == "单元格格式"] == [1.0], rep_g["modules"]
    rep_a = diag.student_report(db, K, "甲", "all")
    assert rep_a["stubborn"] == [], rep_a["stubborn"]

    # ---------- 7 科目感知映射 + 老师按科目改映射即时生效 ----------
    assert ("字号", "excel") in diag._module_map(db.q) and diag._module_map(db.q)[("字号", "excel")] == "单元格格式"
    assert diag._module_map(db.q)[("字号", "ppt")] == "文字格式"
    diag.kpoint_map_set(db, "字号", "字号专项", None, 1, "ppt")
    ov2 = diag.overview(db, K, "all")
    a2 = next(s for s in ov2["students"] if s["student"] == "甲")
    e2 = next(s for s in ov2["students"] if s["student"] == "乙")
    assert a2["mastery"].get("字号专项") == 1.0 and "文字格式" not in a2["mastery"], a2["mastery"]
    assert e2["mastery"].get("字号专项") == 0.0, e2["mastery"]  # 乙的 ppt 字号错题也进专项
    assert a2["mastery"].get("单元格格式") == 1.0  # excel 字号不受影响
    diag.kpoint_map_set(db, "字号", "文字格式", None, 1, "ppt")   # 还原
    # 映射更新后不需要清缓存也即时生效（缓存的是原始明细，不是聚合结果）
    a3 = next(s for s in diag.overview(db, K, "all")["students"] if s["student"] == "甲")
    assert a3["mastery"].get("文字格式") == 1.0

    # ---------- 8 模式归并 / choice / class_kpoints ----------
    assert kpoint_seed.normalize_label("文件 WINKT\\EXAM9-2\\统计.xlsx", "win") == "文件与文件夹查找"
    assert kpoint_seed.normalize_label('删除"学科.xlsx"', "win") == "删除文件与文件夹"
    assert kpoint_seed.normalize_label('"学科.xlsx"重命名为"英语.xlsx"', "win") == "重命名文件与文件夹"
    assert kpoint_seed.normalize_label("“数据.xlsx”复制到EXAM2文件夹", "win") == "复制文件与文件夹"
    assert kpoint_seed.normalize_label('新建名为"英语"的文件夹', "win") == "新建文件与文件夹"
    assert kpoint_seed.normalize_label("移动“我的作文.docx”", "win") == "移动文件与文件夹"
    assert kpoint_seed.normalize_label("删除后两行", "word") == ""   # 非文件类动词不误伤
    assert kpoint_seed.resolve_module(diag._module_map(db.q), "加粗", "ppt") == "字体格式"
    xin = stu["辛"]
    assert xin["mastery"].get("选择判断") == 0.0 and "choice" not in xin["mastery"], xin["mastery"]
    assert "选择判断" in ov["domains"] and ov["mod_domain"].get("选择判断") == "选择判断"
    # 新学生端判分：选择题 CheckResult.label = 选择判断
    q = {"id": 1, "type": "choice", "qtype": "single", "answer": "A", "pnt": 3,
         "options": [("A", "对"), ("B", "错")]}
    _ops, items = failed_of(grade(q, "B"))
    assert items and items[0]["label"] == "选择判断", items
    kp = diag.class_kpoints(db, K, "all")
    by = {(it["label"], it["subject"]): it for it in kp["items"]}
    assert by[("字号", "excel")]["module"] == "单元格格式"
    assert by[("字号", "excel")]["subject"] == "excel"
    path_item = by[("文件 WINKT\\EXAM9-2\\统计.xlsx", "win")]
    assert path_item["module"] == "" and path_item["auto"] == "文件与文件夹查找", path_item
    assert by[("选择判断", "choice")]["module"] == "选择判断"
    # 未映射的普通标签：module/auto 都空
    assert by[("加粗", "word")]["module"] == "字体格式"

    # ---------- 9 缓存 ----------
    diag.clear_cache()
    diag.overview(db, K, "7d")
    diag.overview(db, K, "7d")
    diag.laggards(db, K, "30d")
    diag.overview(db, K, "all")
    diag.overview(db, K, diag._window_tag(NOW - 2 * DAY))
    assert set(diag._ROWS_CACHE.keys()) == {(K, "7d"), (K, "30d"), (K, "all")}, list(diag._ROWS_CACHE)
    assert diag._window_tag(NOW - 2 * DAY) == "7d"
    assert diag._window_tag(NOW - 20 * DAY) == "30d"
    assert diag._window_tag(0) == "all" and diag._window_tag("") == "all" and diag._window_tag("30d") == "30d"
    assert diag._ROWS_TTL >= 15.0 and diag._ROWS_MAX == 32
    for i in range(80):
        diag._cache_put(("cap%d" % i, "all"), [], time.time())
    assert len(diag._ROWS_CACHE) <= diag._ROWS_MAX, len(diag._ROWS_CACHE)
    assert ("cap0", "all") not in diag._ROWS_CACHE and ("cap79", "all") in diag._ROWS_CACHE

    # ---------- 10 时间窗口 ----------
    ov7 = diag.overview(db, K, "7d")
    names7 = {s["student"] for s in ov7["students"]}
    assert "壬" not in names7, names7          # 20 天前的记录不进 7d
    assert "戊" in names7 and "庚" in names7
    ov30 = diag.overview(db, K, "30d")
    assert "壬" in {s["student"] for s in ov30["students"]}
    lg7 = diag.laggards(db, K, "7d")
    assert {p["student"] for p in lg7["red"]} == {s["student"] for s in ov7["students"] if s["level"] == "red"}

    # ---------- 11 老库迁移 ----------
    p2 = Path(tempfile.mkdtemp()) / "old_kpoint.db"
    con = sqlite3.connect(str(p2))
    con.executescript(
        "CREATE TABLE kpoint_map(label TEXT PRIMARY KEY, module TEXT NOT NULL,"
        " standard TEXT, enabled INTEGER DEFAULT 1);"
        "INSERT INTO kpoint_map VALUES('旧标签A','旧模块A',NULL,1);"
        "INSERT INTO kpoint_map VALUES('函数与公式','数据处理',NULL,1);"
        "CREATE TABLE flags(name TEXT PRIMARY KEY, value TEXT);"
        "INSERT INTO flags VALUES('kpoint_seed_version','6.3.0-seed1');")
    con.commit()
    con.close()
    d2 = TeacherDB(p2)
    cols = [r[1] for r in d2.q.execute("PRAGMA table_info(kpoint_map)").fetchall()]
    assert cols == ["label", "subject", "module", "standard", "enabled"], cols
    rows = {(r[0], r[1]): r[2] for r in d2.q.execute(
        "SELECT label, subject, module FROM kpoint_map").fetchall()}
    assert rows.get(("旧标签A", "")) == "旧模块A"           # 老师自己的映射保留
    assert rows.get(("函数与公式", "")) == "数据处理"        # 原有人工条目保留
    assert rows.get(("字号", "excel")) == "单元格格式" and rows.get(("字号", "ppt")) == "文字格式"
    assert rows.get(("choice", "")) == "选择判断"
    assert d2.get_flag("kpoint_seed_version") == kpoint_seed.KPOINT_SEED_VERSION
    n1 = d2.q.execute("SELECT COUNT(*) FROM kpoint_map").fetchone()[0]
    d2.con.close()
    d3 = TeacherDB(p2)
    cols3 = [r[1] for r in d3.q.execute("PRAGMA table_info(kpoint_map)").fetchall()]
    assert cols3 == cols
    assert d3.q.execute("SELECT COUNT(*) FROM kpoint_map").fetchone()[0] == n1  # 二次打开幂等
    d3.con.close()

    db.con.close()
    print("ALL OK (diagnosis 6.3.1: 11 组口径全部通过; 9 students, %d modules)"
          % len(ov["modules"]))


if __name__ == "__main__":
    main()
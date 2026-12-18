# -*- coding: utf-8 -*-
"""6.2.3 回归：学生名单「未登记人数 + 看名单（本班本堂课未登记学生）」。

口径：已登记 = 本堂课活动表（seen 签到/轮询 ∪ reports 交卷）里出现过。
覆盖点：
  ① 指定班级：逐人 registered 判定（seen 命中、reports 命中、没出现）→ 未登记人数正确。
  ② 「全部班级」（klass 为空）：按 (班级, 姓名) 逐班判定 —— 同名不同班互不串
     （31 班张三登记了，32 班张三仍是未登记）。
  ③ 未登记名单可由 rows 推出：只含 registered=False 的人，且人数 == total - reg。
  ④ 下课归档（seen / reports 清空）后：已登记归零、未登记 = 名单总人数。
  ⑤ 名单为空 / 没导入的班：rows 为空，不抛错。

跑法：``.venv\\Scripts\\python.exe tools\\test_623_roster_miss.py``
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


def _miss(resp):
    rows = resp["data"]["rows"]
    reg = [r for r in rows if r["registered"]]
    miss = [r for r in rows if not r["registered"]]
    return reg, miss


def main():
    tmp = Path(tempfile.mkdtemp(prefix="xk-623-"))
    db = TeacherDB(str(tmp / "teacher.db"))
    router._DB = db
    kstate.STATE.mode = "teacher"

    # 名单：31 班 3 人（张三有座位 3、李四座位 1、王五没填机位）；32 班 2 人（张三同名、赵六）
    for k, n, seat in [("31", "张三", "3"), ("31", "李四", "1"), ("31", "王五", ""),
                       ("32", "张三", "5"), ("32", "赵六", "2")]:
        db.roster_add(k, n, seat, "manual")

    now = int(time.time())
    # 本堂活动表：seen 里有 31 班张三（学生端签到）；reports 里有 31 班李四（交过卷）
    db.con.execute(
        "INSERT OR REPLACE INTO seen(klass,student,host,ip,last_seen) VALUES(?,?,?,?,?)",
        ("31", "张三", "03", "10.0.0.3", now))
    db.con.execute(
        "INSERT INTO reports(klass,student,qid,subject,score,total,seconds,ts) "
        "VALUES(?,?,?,?,?,?,?,?)",
        ("31", "李四", 6101, "Word", 6, 10, 120, now))
    db.con.commit()

    # ---------------- ① 指定班级 ----------------
    r31 = roster_part.roster_list("31")
    assert r31["ok"], r31
    reg, miss = _miss(r31)
    assert sorted(x["student"] for x in reg) == ["张三", "李四"], reg
    assert [x["student"] for x in miss] == ["王五"], miss
    assert r31["data"]["counts"].get("31") == 3, r31["data"]["counts"]

    # ---------------- ② 全部班级：按 (班级, 姓名) 逐班判定 ----------------
    rall = roster_part.roster_list("")
    assert rall["ok"], rall
    reg, miss = _miss(rall)
    assert sorted((x["klass"], x["student"]) for x in reg) == [("31", "张三"), ("31", "李四")], reg
    assert sorted((x["klass"], x["student"]) for x in miss) == [
        ("31", "王五"), ("32", "张三"), ("32", "赵六")], miss
    # 32 班张三不能因为 31 班有个同名同姓就算已登记
    by_key = {(x["klass"], x["student"]): x["registered"] for x in rall["data"]["rows"]}
    assert by_key[("32", "张三")] is False and by_key[("31", "张三")] is True, by_key

    # 31 班视图里同名判定只看本班（32 班张三不混进来）
    r32 = roster_part.roster_list("32")
    _, miss32 = _miss(r32)
    assert sorted(x["student"] for x in miss32) == ["张三", "赵六"], miss32

    # ---------------- ③ 未登记名单 = rows 里 registered=False 的人 ----------------
    all_rows = rall["data"]["rows"]
    assert len(miss) == len(all_rows) - len(reg) == 3
    # 名单按班分组后组内人数之和 == 未登记总数
    groups = {}
    for x in miss:
        groups.setdefault(x["klass"], []).append(x)
    assert {k: len(v) for k, v in groups.items()} == {"31": 1, "32": 2}, groups

    # ---------------- ④ 下课归档（活动表清空）→ 归零 ----------------
    db.con.execute("DELETE FROM seen")
    db.con.execute("DELETE FROM reports")
    db.con.commit()
    for k, total in (("31", 3), ("32", 2), ("", 5)):
        r = roster_part.roster_list(k)
        reg2, miss2 = _miss(r)
        assert reg2 == [] and len(miss2) == total, (k, reg2, miss2)

    # ---------------- ⑤ 没有名单的班 ----------------
    r99 = roster_part.roster_list("99")
    assert r99["ok"] and r99["data"]["rows"] == [], r99

    print("OK 623 roster miss list (per-class + all-classes + archive)")


if __name__ == "__main__":
    main()
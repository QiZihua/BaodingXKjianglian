# -*- coding: utf-8 -*-
"""6.2.6 宠物页可用性回归（后端口径）：

1. pet_overview / pet_dashboard 在「不锁班级」（混班练习 / 本堂全体）时
   最多只返回 200 人——真实名单 10 个班 523 人，后 323 人被静默截掉，
   指标带还写「200 人」像全员都在。6.2.6 上限提到 1000。
2. 显式传 limit 仍然生效（不会被忽略）。
3. 单班查询只回该班，不串班。
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402


def main():
    d = TeacherDB(Path(tempfile.mkdtemp()) / "pet626.db")
    classes = ["25", "26", "27"]
    per = 80                                    # 3 × 80 = 240 > 200
    for k in classes:
        for i in range(1, per + 1):
            assert d.roster_add(k, "生%03d" % i, str(i), "manual") == "added"
    # 其中两人有星，确认排序口径没被改坏（有星的在前）
    d.pet_grant("25", "生001", "points", 7, "", "test")
    d.pet_grant("27", "生080", "points", 3, "", "test")

    total = per * len(classes)
    ov = d.pet_overview(None, 1000)["items"]
    assert len(ov) == total, "不锁班级应拿到全员 %d 人，实际 %d" % (total, len(ov))
    assert ov[0]["student"] == "生001" and ov[0]["points"] == 7
    assert {r["klass"] for r in ov} == set(classes)

    dash = d.pet_dashboard(None, 0)
    assert len(dash["rows"]) == total, len(dash["rows"])
    assert dash["metrics"]["rosterTotal"] == total, dash["metrics"]["rosterTotal"]

    # 显式 limit 仍生效
    assert len(d.pet_overview(None, 50)["items"]) == 50
    assert len(d.pet_dashboard(None, 0, 50)["rows"]) == 50
    # 超过硬上限也不截到 200 以下（1000 以内按传入）
    assert len(d.pet_overview(None, 9999)["items"]) == total

    # 单班口径只回该班
    one = d.pet_dashboard("26", 0)["rows"]
    assert len(one) == per and all(r["klass"] == "26" for r in one)
    # 全部口径不带 sessionActive（前端才知道该按累计 points==0 筛）
    assert all("sessionActive" not in r for r in dash["rows"])

    # 本堂口径：逐行标 sessionActive；KPI「还没参与」= 没有 sessionActive 的人数，
    # 与前端「未参与」筛选同一判据（6.2.6 修的不一致）
    since = int(time.time()) - 3
    d.pet_grant("26", "生002", "shards", 5, "", "test")
    d2 = d.pet_dashboard(None, since)
    rows2 = d2["rows"]
    assert len(rows2) == total
    active = sorted((r["klass"], r["student"]) for r in rows2 if r.get("sessionActive"))
    # 三个班都有同名学生（生001/生002/生080），只有真正有流水的那一班被标已参与
    assert active == [("25", "生001"), ("26", "生002"), ("27", "生080")], active
    idle_rows = sum(1 for r in rows2 if not r.get("sessionActive"))
    assert idle_rows == d2["metrics"]["idle"] == total - 3, (idle_rows, d2["metrics"]["idle"])
    # 单班本堂口径同样带标记，且只数本班
    d3 = d.pet_dashboard("26", since)
    assert [(r["klass"], r["student"]) for r in d3["rows"] if r.get("sessionActive")] == [("26", "生002")]
    assert d3["metrics"]["idle"] == per - 1

    print("ALL OK (pet 6.2.6: %d rows no 200-cap, sessionActive aligns idle/filter)" % total)


if __name__ == "__main__":
    main()
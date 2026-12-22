# -*- coding: utf-8 -*-
"""7.0 离线版基础闭环：题库自带 + 本机判分 + 进度 + 本轮记录 + 错题本。

为什么单独一组回归
------------------
离线版（独立版本线 2.0.0）是"装在家里电脑上自己练"的形态：不联网、不找教师机、
不上报成绩。7.0 把它的范围收敛成**基础闭环**五件事：
题库（随包自带）、本机判分（学生端一直如此）、题目树进度、本轮记录、错题本。

前四件原本就有，这次新补的是**错题本**。它的口径容易做偏，所以钉在这里：

  · 判据是「历史最高得分率 < 100%」——做对过一次就离开，不是"错一次记一辈子"；
  · 每道题只出现一行，按**最近一次作答时间**倒序；
  · 行里带做过几次、最近一次得分、历史最高得分率（整数百分比）。

用法：``.venv\\Scripts\\python.exe tools\\test_700_offline.py``
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILED: list[str] = []


def check(name: str, ok, detail: str = "") -> None:
    if ok:
        print("  OK   %s %s" % (name, detail))
    else:
        print("  FAIL %s %s" % (name, detail))
        FAILED.append(name)


def test_wrong_book() -> None:
    # 隔离：整个测试把 LOCALAPPDATA 指到临时目录，绝不碰真机成绩库
    tmp = tempfile.mkdtemp(prefix="xk-offline-")
    os.environ["LOCALAPPDATA"] = tmp
    os.environ["XK_OFFLINE"] = "1"

    from src import config, store

    config.set_mode("student")
    check("离线版数据目录独立",
          config.user_dir().name == "XKPracticeOffline", str(config.user_dir()))

    store.clear_all()
    # 1 号题：0 → 5 分，从没满分 → 应在错题本
    store.save(1, "Word", 0, 10, {})
    store.save(1, "Word", 5, 10, {})
    # 2 号题：一次满分 → 不在错题本
    store.save(2, "Excel", 10, 10, {})
    # 3 号题：先错后满分 → 也不在（做到过满分就离开）
    store.save(3, "PPT", 4, 10, {})
    store.save(3, "PPT", 10, 10, {})
    # 4 号题：最近一次错 → 在错题本，且排在最前
    store.save(4, "Windows", 6, 10, {})

    rows = store.wrong_book(50)
    qids = [r[0] for r in rows]
    check("错题本只收没拿满分的题", sorted(qids) == [1, 4], str(qids))
    check("按最近作答时间倒序", qids == [4, 1], str(qids))

    by_qid = {r[0]: r for r in rows}
    q1 = by_qid[1]
    check("1 号题做过 2 次", q1[2] == 2, str(q1[2]))
    check("1 号题最高 50%", abs(float(q1[3]) - 0.5) < 1e-9, str(q1[3]))
    check("1 号题最近一次 5/10", (q1[5], q1[6]) == (5.0, 10.0), str((q1[5], q1[6])))

    # 服务层：元组 → 前端字段，best 折成整数百分比
    from core.services import exam as svc

    data = svc.wrong_book(50)
    check("服务层 count 对得上", data["count"] == 2, str(data["count"]))
    first = data["items"][0]
    check("服务层字段齐全",
          set(first) == {"qid", "subject", "tries", "best", "score", "total", "ts"},
          str(sorted(first)))
    by_id = {it["qid"]: it for it in data["items"]}
    check("服务层 best 是整数百分比", by_id[1]["best"] == 50, str(by_id[1]["best"]))
    check("服务层最近一次是 4 号题在前", first["qid"] == 4, str(first["qid"]))

    # 做到满分之后就离开错题本
    store.save(4, "Windows", 10, 10, {})
    qids = [r[0] for r in store.wrong_book(50)]
    check("补做满分后 4 号题离开错题本", qids == [1], str(qids))


def test_offline_loop_endpoints() -> None:
    from core.app import create_app

    app = create_app()
    paths = [getattr(r, "path", "") for r in app.routes]
    for p in ("/api/exam/export", "/api/bank/reload", "/api/records/wrong"):
        check("离线闭环接口在册：%s" % p, p in paths)


def test_offline_export() -> None:
    from src import store

    data = store.export_data()
    check("导出成绩包带 records 列表", isinstance(data.get("records"), list),
          str(list(data)[:4]))
    check("导出成绩包条数 > 0", len(data["records"]) > 0, str(len(data["records"])))


def main() -> int:
    print("7.0 离线版基础闭环")
    test_wrong_book()
    test_offline_loop_endpoints()
    test_offline_export()
    if FAILED:
        print("\nFAILED: %s" % ", ".join(FAILED))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

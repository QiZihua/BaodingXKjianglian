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
    for p in ("/api/exam/export", "/api/exam/export/preview",
              "/api/bank/reload", "/api/records/wrong"):
        check("离线闭环接口在册：%s" % p, p in paths)


def test_offline_export() -> None:
    from src import store

    data = store.export_data()
    check("导出成绩包带 records 列表", isinstance(data.get("records"), list),
          str(list(data)[:4]))
    check("导出成绩包条数 > 0", len(data["records"]) > 0, str(len(data["records"])))


def test_export_scope() -> None:
    """7.0.3：导出可选范围（今天 / 最近 7 天 / 全部 / 自定义 + 学科）。

    ★ 造历史记录必须直接写 ts：store.save() 只会盖当前时间，
      "昨天/3 天前/20 天前" 这三档只能靠插入时指定。
    """
    import time as _t

    from src import store

    store.clear_all()
    now = int(_t.time())
    day = 86400
    con = store._db()
    for qid, subj, ts in ((11, "excel", now), (12, "word", now - day),
                          (13, "excel", now - 3 * day), (14, "ppt", now - 20 * day)):
        con.execute("INSERT INTO records(qid,subject,score,total,detail,ts)"
                    " VALUES(?,?,?,?,?,?)", (qid, subj, 5.0, 10.0, "{}", ts))
    con.commit()

    qids = lambda data: sorted(r["qid"] for r in data["records"])
    check("范围_全部", qids(store.export_data()) == [11, 12, 13, 14],
          str(qids(store.export_data())))
    check("范围_今天只含今天判的题", qids(store.export_data("today")) == [11],
          str(qids(store.export_data("today"))))
    check("范围_最近 7 天含今天与 3 天前", qids(store.export_data("7d")) == [11, 12, 13],
          str(qids(store.export_data("7d"))))
    d = lambda s: _t.strftime("%Y-%m-%d", _t.localtime(s))
    check("范围_自定义区间两端都含当天",
          qids(store.export_data("custom", d(now - day), d(now))) == [11, 12],
          str(qids(store.export_data("custom", d(now - day), d(now)))))
    check("范围_自定义只给起始就放开结束",
          qids(store.export_data("custom", d(now - 5 * day), None)) == [11, 12, 13],
          str(qids(store.export_data("custom", d(now - 5 * day), None))))
    check("范围_按学科筛", qids(store.export_data(subject="excel")) == [11, 13],
          str(qids(store.export_data(subject="excel"))))
    check("范围_时间与学科叠加",
          qids(store.export_data("today", None, None, "excel")) == [11],
          str(qids(store.export_data("today", None, None, "excel"))))
    check("范围_坏值退回全部", qids(store.export_data("whatever")) == [11, 12, 13, 14],
          str(qids(store.export_data("whatever"))))

    pack = store.export_data("today")
    check("成绩包结构：version/scope/records 三件都在",
          pack.get("version") == 1 and pack.get("scope", {}).get("kind") == "today"
          and "records" in pack, str(sorted(pack)))
    check("scope 元信息不改导入契约（教师端只读 records）",
          set(pack["records"][0]) == {"qid", "subject", "score", "total", "detail", "ts"},
          str(sorted(pack["records"][0])))

    prev = store.export_preview("today")
    check("预览_本机总数与筛出数分开报", (prev["total"], prev["selected"]) == (4, 1),
          str((prev["total"], prev["selected"])))
    check("预览_今天条数", prev["todayCount"] == 1, str(prev["todayCount"]))
    check("预览_学科列表从库里取",
          {s["key"] for s in prev["subjects"]} == {"excel", "word", "ppt"},
          str(prev["subjects"]))

    # 旧前端（7.0.0/7.0.1）POST {} 不带任何字段，必须还是全量
    check("旧前端空 body 仍是全量", qids(store.export_data(None, None, None, None))
          == [11, 12, 13, 14], "空参")


def test_export_ui_wiring() -> None:
    """7.0.3：导出面板 + 壳「另存为」的接线守卫。

    ★ 这几处任何一环掉了，学生点了会「导出到下载目录」或「静默无反应」，
      而单元测试（只测内核）全是绿的 —— 所以必须静态守一遍。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dlg = os.path.join(root, "desktop", "src", "components", "student",
                       "ExportRecordsDialog.tsx")
    check("导出面板存在", os.path.exists(dlg), dlg)
    dlg_src = open(dlg, encoding="utf-8").read() if os.path.exists(dlg) else ""
    check("面板调 save_export（另存为）", '"save_export"' in dlg_src)
    check("面板有范围预览（导出前先说清几条）", "exportPreview" in dlg_src)
    check("面板四档范围齐全",
          all(k in dlg_src for k in ('"today"', '"7d"', '"all"', '"custom"')))

    shell = open(os.path.join(root, "desktop", "src-tauri", "src", "lib.rs"),
                 encoding="utf-8").read()
    check("壳里有 save_export 命令", "async fn save_export" in shell)
    check("save_export 已注册进 invoke_handler",
          "save_export" in shell.split("generate_handler![")[1].split("]")[0])

    api_src = open(os.path.join(root, "desktop", "src", "lib", "api.ts"),
                   encoding="utf-8").read()
    check("前端字段用 snake_case（驼峰会被 pydantic 静默丢掉）",
          "date_from?:" in api_src and "dateFrom?:" not in api_src)


def main() -> int:
    print("7.0 离线版基础闭环")
    test_wrong_book()
    test_offline_loop_endpoints()
    test_offline_export()
    test_export_scope()
    test_export_ui_wiring()
    if FAILED:
        print("\nFAILED: %s" % ", ".join(FAILED))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

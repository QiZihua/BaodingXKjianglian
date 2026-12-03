# -*- coding: utf-8 -*-
"""教师端成绩库只读诊断（2026-11-12 加固配套）。

用途：课堂上「学生端显示已连接、教师端显示在线，但成绩看不到」时，
在**教师机**上跑一次，立刻区分是「成绩根本没写进来」还是「写进来了被
本堂过滤掉」，并给出两机时钟偏差等证据。

    python tools/diagnose_reports.py
    python tools/diagnose_reports.py --db "D:\\path\\teacher.db"

本脚本**只读**，不修改任何数据；不连内核、不依赖第三方包。
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path


def default_db():
    root = os.environ.get("LOCALAPPDATA") or ""
    return Path(root) / "XKTeacher" / "teacher.db" if root else Path("teacher.db")


def line(title):
    print("\n" + "=" * 62)
    print(title)
    print("=" * 62)


def scalar(con, sql, args=()):
    try:
        row = con.execute(sql, args).fetchone()
        return row[0] if row else None
    except Exception as e:
        return "查询失败: %s" % e


def main():
    ap = argparse.ArgumentParser(description="教师端成绩库只读诊断")
    ap.add_argument("--db", default=str(default_db()), help="teacher.db 路径")
    args = ap.parse_args()
    p = Path(args.db)

    line("信考讲练 · 成绩上报只读诊断")
    print("时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    print("数据库：%s" % p)
    if not p.exists():
        print("!! 库文件不存在。确认这是教师机、且教师端至少启动过一次。")
        return 2
    print("大小：%.1f MB" % (p.stat().st_size / 1024 / 1024))

    con = sqlite3.connect("file:%s?mode=ro" % p.as_posix(), uri=True)
    cols = {r[1] for r in con.execute("PRAGMA table_info(reports)")}
    has_client = "client_ts" in cols
    has_rid = "rid" in cols
    print("reports 列：client_ts=%s  rid=%s（缺列说明是升级前的旧库）"
          % (has_client, has_rid))

    line("① 成绩表 reports")
    print("总条数：%s" % scalar(con, "SELECT COUNT(*) FROM reports"))
    print("ts 范围：%s ~ %s" % (
        scalar(con, "SELECT MIN(ts) FROM reports"),
        scalar(con, "SELECT MAX(ts) FROM reports")))
    print("本堂(非 demo)条数：%s" % scalar(
        con, "SELECT COUNT(*) FROM reports WHERE COALESCE(demo,0)=0"))
    if has_client:
        print("两机时钟偏差 ts-client_ts（秒）：平均 %s / 最小 %s / 最大 %s"
              % (scalar(con, "SELECT ROUND(AVG(ts-client_ts),1) FROM reports "
                             "WHERE client_ts IS NOT NULL"),
                 scalar(con, "SELECT MIN(ts-client_ts) FROM reports "
                             "WHERE client_ts IS NOT NULL"),
                 scalar(con, "SELECT MAX(ts-client_ts) FROM reports "
                             "WHERE client_ts IS NOT NULL")))
        print("  ↑ 正值 = 学生机比教师机慢。旧库里这个差值越大，"
              "当时 ts>=started_at 过滤掉的成绩越多。")
    if has_rid:
        print("带 rid 的成绩：%s（补发幂等键）" % scalar(
            con, "SELECT COUNT(*) FROM reports WHERE rid IS NOT NULL AND rid<>''"))

    line("② 在线名单 seen")
    print("总人数：%s" % scalar(con, "SELECT COUNT(*) FROM seen"))
    print("last_seen 范围：%s ~ %s（当前 %s）" % (
        scalar(con, "SELECT MIN(last_seen) FROM seen"),
        scalar(con, "SELECT MAX(last_seen) FROM seen"),
        int(time.time())))
    try:
        for k, n in con.execute(
                "SELECT klass, COUNT(*) FROM seen GROUP BY klass ORDER BY 2 DESC"):
            print("  班级 %-20s %s 人" % (k or "(空)", n))
    except Exception as e:
        print("  班级分组失败：%s" % e)

    line("③ 本堂 session 与课中可见条数（关键判据）")
    raw = scalar(con, "SELECT value FROM flags WHERE name='session'")
    session = {}
    try:
        session = json.loads(raw) if isinstance(raw, str) else {}
    except Exception:
        pass
    started = int(session.get("started_at") or 0)
    sk = str(session.get("klass") or "").strip()
    print("session：%s" % (session or "未上课 / 无记录"))
    if started:
        print("started_at=%s（%s）" % (
            started, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started))))
        sql = ("SELECT COUNT(*) FROM reports WHERE COALESCE(demo,0)=0 "
               "AND ts>=?")
        a = [started]
        if sk:
            sql += " AND klass=?"
            a.append(sk)
        print("课中口径可见条数（排除演示数据）：%s（klass=%s）"
              % (scalar(con, sql, a), sk or "不限"))
        sql_all = "SELECT COUNT(*) FROM reports WHERE ts>=?"
        a_all = [started]
        if sk:
            sql_all += " AND klass=?"
            a_all.append(sk)
        print("课中按时间可见总数（含教师机本机演示）：%s"
              % scalar(con, sql_all, a_all))
        print("被课中过滤掉的历史条数：%s" % scalar(
            con, "SELECT COUNT(*) FROM reports WHERE COALESCE(demo,0)=0 AND ts<?",
            (started,)))
    else:
        print("未上课：classroom_scope() 不启用 ts>= 过滤，所有历史成绩都可见。")

    line("④ 班级口径")
    try:
        for k, n in con.execute(
                "SELECT klass, COUNT(*) FROM reports GROUP BY klass ORDER BY 2 DESC"):
            print("  %-24s %s 条" % (k or "(空)", n))
    except Exception as e:
        print("  查询失败：%s" % e)

    line("⑤ 结论提示")
    n_reports = scalar(con, "SELECT COUNT(*) FROM reports")
    n_seen = scalar(con, "SELECT COUNT(*) FROM seen")
    if isinstance(n_reports, int) and isinstance(n_seen, int):
        if n_reports > 0 and started and isinstance(
                scalar(con, "SELECT COUNT(*) FROM reports WHERE ts>=?", (started,)), int):
            visible = scalar(con, "SELECT COUNT(*) FROM reports WHERE ts>=?", (started,))
            if visible == 0 and n_reports > 0:
                print("!! 成绩已入库但课中一条都看不见 → 高度怀疑时钟偏差 / "
                      "上课时间被重置；下课后成绩会『复活』。")
                print("   请比对两机系统时间，并检查课上是否重复点过『开始上课』。")
            else:
                print("成绩已入库，按服务端时间课中可见 %s 条（含教师机本机演示数据）；"
                      "若界面仍空，检查班级口径与前端 token。" % visible)
        elif n_reports == 0 and n_seen > 0:
            print("!! 在线名单满、成绩表空 → 上报通道静默失败或连到了别的目标。")
            print("   查学生端 kernel.log、教师端 net.stats.reports、19100 端口占用。")
        else:
            print("未发现典型的『两端绿但成绩不到』组合，请结合现场截图继续排查。")

    line("⑥ 内核日志（最近 15 行）")
    log = p.parent / "kernel.log"
    if log.exists():
        try:
            rows = log.read_text(encoding="utf-8", errors="replace").splitlines()
            for r in rows[-15:]:
                print("  " + r)
        except Exception as e:
            print("  读取失败：%s" % e)
    else:
        print("  %s 不存在（升级后的内核才会写）" % log)

    con.close()
    print("\n诊断结束。本脚本未修改任何数据。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

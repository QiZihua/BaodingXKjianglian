# -*- coding: utf-8 -*-
"""6.1 的两件事：一键导出运行日志 + 清理与备份页能动手清。

这一套守的是下面这些容易悄悄坏掉的地方：

  门禁
    1. 连错 3 次上锁，锁着的时候连正确邮箱也进不去
    2. 满 3 次后计数归零 —— 解锁后重新给 3 次，不是永久锁死
    3. 「重启不清零」：计数落在 diag_guard.json，换进程读出来还在
    4. 大小写和前后空格不算错

  诊断包
    5. 六个文本齐全，不含 teacher.db / records.db
    6. 摘要不能把「INFO uvicorn.error」当成错误行（原来 878 条命中、
       877 条是噪音）
    7. 外壳日志是 GBK、内核日志是 utf-8，一份包里两种编码都要读得出来
    8. 同一分钟导两次不会互相覆盖

  数据清理（在真实库的副本上跑）
    9. 删归档连带删掉对应的那节课
   10. 删孤儿人：钱包与账本一起走
   11. 删空班级：任务、进度、课堂、班名册，以及这个班里的孤儿人
   12. 删掉的东西能从回收站原样恢复（含 class_task 这类保护表）
   13. 拒绝路径：坏类型 / 有人的班 / 进行中的课堂
   14. 备份裁剪只留最近 N 份

跑：python tools/test_610_diag_clean.py
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import diagbundle, support                                # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s %s" % (name, extra))
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, extra))


# ------------------------------------------------------------------ 一、门禁
def test_guard(tmp: Path):
    print("\n一、邮箱门禁")
    gpath = tmp / "diag_guard.json"
    support._path = lambda: gpath                          # 不碰真实用户目录

    s = support.status()
    ok("起始有 3 次机会", s["left"] == 3 and not s["locked"], str(s))

    r1 = support.verify("a@b.c")
    ok("第 1 次错：还剩 2 次", r1["error"] == "BAD_EMAIL" and r1["left"] == 2, str(r1))
    r2 = support.verify("a@b.c")
    ok("第 2 次错：还剩 1 次", r2["left"] == 1, str(r2))
    r3 = support.verify("a@b.c")
    ok("第 3 次错：上锁", r3["error"] == "LOCKED" and r3["remain"] > 0, str(r3))

    r4 = support.verify(support.DEV_EMAIL)
    ok("锁着时正确邮箱也进不去", not r4["ok"] and r4["error"] == "LOCKED", str(r4))

    d = json.loads(gpath.read_text("utf-8"))
    ok("计数落在盘上", d.get("locked_until", 0) > int(time.time()), str(d))
    ok("上锁时失败计数归零", int(d.get("fails") or 0) == 0)

    # 模拟「锁到期」—— 重启软件也绕不过，但等满 1 分钟就放行，且仍是 3 次
    gpath.write_text(json.dumps({"fails": 0, "locked_until": int(time.time()) - 1}), "utf-8")
    ok("锁到期后自动放行", not support.status()["locked"])
    r5 = support.verify(support.DEV_EMAIL)
    ok("正确邮箱通过", r5["ok"] and r5["error"] == "", str(r5))

    support.verify("x@y.z")
    r6 = support.verify("  LIYANG_LSSZ@Outlook.COM  ")
    ok("大小写与空格不算错", r6["ok"], str(r6))
    ok("输对后计数归零", support.status()["fails"] == 0)


# ---------------------------------------------------------------- 二、诊断包
def test_bundle(tmp: Path):
    print("\n二、诊断包")
    out = tmp / "out"
    out.mkdir(exist_ok=True)
    r = diagbundle.export("teacher", str(out))
    p = Path(r["path"])
    ok("生成了 zip", p.exists() and r["size"] > 0,
       "%.1f KB" % (r["size"] / 1024))

    z = zipfile.ZipFile(p)
    names = set(z.namelist())
    want = {"0-摘要.txt", "1-环境.txt", "2-状态.txt",
            "3-内核日志.txt", "4-外壳日志.txt", "5-怎么用.txt"}
    ok("六个文本齐全", want <= names, str(sorted(names)))
    ok("不带数据库文件", not any(n.endswith(".db") for n in names))
    ok("不带作答文件", not any(n.endswith((".docx", ".xlsx")) for n in names))

    env = z.read("1-环境.txt").decode("utf-8")
    ok("环境里写了角色", "角色：" in env)
    ok("环境里写了数据目录", "数据目录：" in env)
    st = z.read("2-状态.txt").decode("utf-8")
    ok("状态里有成绩服务", "成绩服务" in st)
    ok("状态里没有读取失败", "读取失败" not in st,
       [ln for ln in st.splitlines() if "读取失败" in ln][:2])
    howto = z.read("5-怎么用.txt").decode("utf-8")
    ok("怎么用里写了收件邮箱", support.DEV_EMAIL in howto)
    ok("怎么用里写了提醒：可能含姓名", "姓名" in howto)

    # 摘要：不能把日志器名字当成错误
    digest = z.read("0-摘要.txt").decode("utf-8")
    noise = [ln for ln in digest.splitlines() if "INFO uvicorn.error" in ln]
    ok("摘要不把 INFO 当错误", not noise, noise[:1])

    # 同名不覆盖
    r2 = diagbundle.export("teacher", str(out))
    ok("同分钟再导不覆盖", r2["path"] != r["path"], Path(r2["path"]).name)
    ok("重名自动加序号", "(2)" in Path(r2["path"]).name, Path(r2["path"]).name)


def test_encoding(tmp: Path):
    print("\n三、一份包里两种编码")
    raw = "2026-12-18 10:00:00 内核出现异常 GET /api/x".encode("gbk")
    p = tmp / "shell.log"
    p.write_bytes(raw)
    got = diagbundle._read_text(p)
    ok("GBK 日志能读回中文", "内核出现异常" in got, got[:40])

    p2 = tmp / "mix.log"
    p2.write_bytes("第一行 utf8 混合\n".encode("utf-8") + raw)
    got2 = diagbundle._read_text(p2)
    ok("混合编码逐行救回", "内核出现异常" in got2 and "utf8" in got2,
       got2.replace("\n", " | ")[:60])


# -------------------------------------------------------------- 四、数据清理
def _copy_db(dst: Path) -> bool:
    """用在线备份复制真实库（直接 copy 会丢 WAL 里的数据）。"""
    try:
        from src.teacher import paths as tpaths
        src_path = tpaths.user_dir() / "teacher.db"
        if not src_path.exists():
            return False
        src = sqlite3.connect("file:%s?mode=ro" % src_path.as_posix(), uri=True)
        out = sqlite3.connect(str(dst))
        src.backup(out)
        out.close()
        src.close()
        return True
    except Exception:
        return False


def test_clean(tmp: Path):
    print("\n四、数据清理（真实库副本）")
    if not _copy_db(tmp / "teacher.db"):
        print("  SKIP 本机没有 teacher.db，跳过清理实测")
        return

    from src.teacher import paths as tpaths
    tpaths.user_dir = lambda: tmp                          # 备份目录也进临时区
    from src.teacher.db import TeacherDB
    db = TeacherDB(str(tmp / "teacher.db"))

    def n(sql, args=()):
        return db.q.execute(sql, args).fetchone()[0]

    ov = db.data_overview()
    ok("首屏数字齐全",
       {"db", "classroom", "orphans", "backups", "trash"} <= set(ov),
       "库 %s 行 / 归档 %s / 课堂 %s" % (
           ov["db"]["rows"], ov["classroom"]["archives"], ov["classroom"]["lessons"]))
    ok("库行数是正数", ov["db"]["rows"] > 0)
    ok("备份保留默认份数下发到前端",
       ov["backups"]["keepDefault"] == 20,
       "keepDefault=%s" % ov["backups"].get("keepDefault"))

    cls = db.data_classroom()
    ok("归档与课堂都有明细",
       len(cls["archives"]) == cls["counts"]["archives"]
       and len(cls["lessons"]) == cls["counts"]["lessons"])
    ok("空归档被标出来",
       sum(1 for a in cls["archives"] if a["empty"]) == cls["counts"]["archivesEmpty"])

    orp = db.data_orphans()
    ok("孤儿人与空班分开统计",
       len(orp["people"]) == orp["counts"]["people"]
       and sum(1 for c in orp["classes"] if c["orphan"]) == orp["counts"]["emptyClasses"],
       "%s 人 / %s 个空班" % (orp["counts"]["people"], orp["counts"]["emptyClasses"]))
    ok("孤儿人都有来源表计数",
       all(p["ledger"] + p["wallet"] + p["attempts"] + p["reports"] > 0
           for p in orp["people"]))

    # ① 删归档：连带课堂
    empties = [a["id"] for a in cls["archives"] if a["empty"]]
    if empties:
        aid = empties[0]
        linked = [x["id"] for x in cls["lessons"] if x["sourceArchiveId"] == aid]
        r = db.data_clean([{"kind": "archive", "id": aid}], "回归-删归档")
        ok("删归档成功", r["ok"] and r["total"] >= 1, str(r["moved"]))
        ok("归档真的没了", n("SELECT COUNT(*) FROM archives WHERE id=?", (aid,)) == 0)
        if linked:
            ph = ",".join("?" * len(linked))
            ok("连带课堂一起删了",
               n("SELECT COUNT(*) FROM lessons WHERE id IN (%s)" % ph, linked) == 0,
               "连带 %d 条" % len(linked))

    # ② 删孤儿人
    if orp["people"]:
        p0 = orp["people"][0]
        r = db.data_clean([{"kind": "orphan_person",
                            "klass": p0["klass"], "student": p0["student"]}], "回归-孤儿")
        ok("删孤儿人成功", r["ok"] and r["total"] >= 1, str(r["moved"]))
        ok("钱包清空",
           n("SELECT COUNT(*) FROM pet_wallet WHERE klass=? AND student=?",
             (p0["klass"], p0["student"])) == 0)
        ok("账本清空",
           n("SELECT COUNT(*) FROM pet_ledger WHERE klass=? AND student=?",
             (p0["klass"], p0["student"])) == 0)

    # ③ 删空班（连带这个班的孤儿人）
    empty_classes = [c for c in orp["classes"] if c["orphan"]]
    if empty_classes:
        k = empty_classes[0]["klass"]
        before_people = n("SELECT COUNT(*) FROM pet_ledger WHERE klass=?", (k,))
        r = db.data_clean([{"kind": "orphan_class", "klass": k}], "回归-空班")
        ok("删空班成功", r["ok"], str(r["moved"]))
        ok("班里的任务没了", n("SELECT COUNT(*) FROM class_task WHERE klass=?", (k,)) == 0)
        if before_people:
            ok("连带班里的孤儿人", n("SELECT COUNT(*) FROM pet_ledger WHERE klass=?", (k,)) == 0)
        book = db.q.execute("SELECT value FROM flags WHERE name='klass_book'").fetchone()
        arr = json.loads(book[0]) if book and book[0] else []
        ok("班名册里摘掉了", k not in [str(x) for x in arr], str(arr))

    # ④ 恢复
    act = db.data_quarantine_list("active", 300)["items"]
    ok("隔离区有记录", len(act) > 0, "%d 条" % len(act))
    ok("隔离记录带了整行存档",
       all(isinstance(i, dict) for i in act))
    ids = [i["id"] for i in act]
    rr = db.data_restore(ids)
    ok("全部恢复成功", len(rr["restored"]) == len(ids) and not rr["failed"],
       "恢复 %d 条 / 失败 %d" % (len(rr["restored"]), len(rr["failed"])))
    ok("保护表也能恢复", not [f for f in rr["failed"]],
       str(rr["failed"][:2]))
    if empties:
        ok("归档回来了", n("SELECT COUNT(*) FROM archives WHERE id=?", (empties[0],)) == 1)

    # ⑤ 拒绝路径
    bad = db.data_clean([{"kind": "flags", "id": 1}], "x")
    ok("坏类型被拒", not bad["ok"] and bad["error"] == "BAD_KIND")
    empty = db.data_clean([], "x")
    ok("空列表被拒", not empty["ok"] and empty["error"] == "EMPTY")
    busy_klass = [c["klass"] for c in db.data_orphans()["classes"] if not c["orphan"]]
    if busy_klass:
        r = db.data_clean([{"kind": "orphan_class", "klass": busy_klass[0]}], "x")
        ok("有人的班被拒",
           r["ok"] and r["refused"] and r["total"] == 0,
           str(r["refused"][:1]))
    # 进行中的课堂：造一条
    db.con.execute(
        "INSERT INTO lessons(klass,label,started_at,ended_at,created_at)"
        " VALUES('25','回归造',?,0,?)", (int(time.time()), int(time.time())))
    db.con.commit()
    lid = db.q.execute("SELECT id FROM lessons WHERE label='回归造'").fetchone()[0]
    r = db.data_clean([{"kind": "lesson", "id": lid}], "x")
    ok("进行中的课堂被拒",
       r["ok"] and r["refused"] and r["total"] == 0, str(r["refused"][:1]))
    ok("进行中的课堂还在",
       n("SELECT COUNT(*) FROM lessons WHERE id=?", (lid,)) == 1)

    # ⑥ 备份裁剪
    bdir = tmp / "data_maintenance" / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    for i in range(25):
        (bdir / ("teacher-backup-%d.db" % (2000000 + i))).write_bytes(b"x" * 512)
    bk = db.data_backups()
    ok("备份盘查有数字", bk["count"] >= 25 and bk["size"] > 0,
       "%d 份 %.0f KB" % (bk["count"], bk["size"] / 1024))
    pr = db.data_backup_prune(10)
    ok("裁剪按 keep 生效", pr["ok"] and pr["kept"] == 10, str(pr))
    ok("文件系统一致",
       len(list(bdir.glob("teacher-backup-*.db"))) == 10)

    db.close()


# ------------------------------------------------------------ 五、路由契约
def test_routes():
    print("\n五、路由都挂上了")
    from core.app import create_app
    app = create_app(dev=True)
    paths = {r.path for r in app.routes if hasattr(r, "path")}
    want = [
        "/api/diag/guard", "/api/diag/export",
        "/api/teacher/data/overview", "/api/teacher/data/classroom",
        "/api/teacher/data/orphans", "/api/teacher/data/backups",
        "/api/teacher/data/backups/prune", "/api/teacher/data/clean",
    ]
    for w in want:
        ok(w, w in paths)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="xk610-"))
    print("临时目录：%s" % tmp)
    test_guard(tmp)
    test_bundle(tmp)
    test_encoding(tmp)
    test_clean(tmp)
    test_routes()
    print("\n%s  通过 %d / 失败 %d" % ("全绿" if not FAIL else "有失败", PASS, FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
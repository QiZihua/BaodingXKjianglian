# -*- coding: utf-8 -*-
"""7.2.2 回归：数据防呆（自检 / 备份轮转校验 / 周备份 / 第二份备份 / 从备份恢复）
+ 学生页「未登记」「名单外」语义守卫。

背景（2026-12-23/24）：
  · 12-23 教师机 teacher.db 被换成新建空库，界面毫无察觉，老师上到一半才发现
    半年的学情/宠物全空；
  · 12-24 08:02 启动自动备份的轮转（保留 7 份）一次删掉 11 份旧备份，12-22 那份
    全量备份差点没保住；
  · 7.2.1 学生页「未登记」按钮接错源（挂到了 roster/orphans = 花名册外的人），
    把「谁没来上课」这个功能语义弄反了。

本套件五组：
  ① 自检 data_health：库被换成空库 → warn + 给出可恢复的备份；正常库不告警
  ② 轮转 data_backup_prune：最新一份校验不过/明显变空 → 拒绝删除；正常时
     留最近 keep 份 + 最近 weekly 个自然周各一份
  ③ 第二份备份：自动备份再写一份到 文档\\信考讲练备份（临时库不往文档写）
  ④ 从备份恢复 data_backup_restore：确认/文件名/上课中 三类拒绝；成功后
     名单+长期明细回来、v_reports 可查、恢复前先另存一份、记审计
  ⑤ 前端守卫：学生页「未登记」读 /roster 的 registered；两种按钮/弹窗文案；
     首页自检红条 + 设置页备份恢复入口 + API 函数都在

跑法：``.venv\\Scripts\\python.exe tools\\test_722_dataguard.py``
"""
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402
from src.teacher.db_parts import data_maintenance as dm  # noqa: E402

OK = 0
BAD = []


def ok(msg):
    global OK
    OK += 1
    print(f"  OK   {msg}")


def bad(msg):
    BAD.append(msg)
    print(f"  FAIL {msg}")


def _tmpdir(tag):
    return Path(tempfile.mkdtemp(prefix=f"xk-722-{tag}-"))


def _seed(db, klass="27", n_roster=12, n_lr=30, n_reports=4):
    """造一份「有名单 + 有归档明细 + 有活动成绩」的正常库。"""
    now = int(time.time())
    for i in range(n_roster):
        db.con.execute(
            "INSERT INTO roster(klass,student,seq,seat,source,batch,updated_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (klass, f"学生{i}", i, str(i + 1), "import", "b1", now))
    db.con.execute(
        "INSERT INTO lessons(id, source_archive_id, klass, started_at, ended_at, created_at)"
        " VALUES(1, 0, ?, ?, ?, ?)", (klass, now - 1800, now, now))
    for i in range(n_lr):
        db.con.execute(
            "INSERT INTO lesson_reports(lesson_id, klass, student_raw, student,"
            " qid, subject, score, total, seconds, ts, rid, qtitle)"
            " VALUES(1, ?, ?, ?, 301001, 'word', 10.0, 10.0, 60, ?, ?, '题A')",
            (klass, f"学生{i % n_roster}", f"学生{i % n_roster}",
             now - 1800 + i * 3, f"lr-{i}"))
    for i in range(n_reports):
        db.con.execute(
            "INSERT INTO reports(klass,student,host,qid,subject,score,total,seconds,ts,qtitle)"
            " VALUES(?,?,?,301001,'word',8.0,10.0,40,?,'题A')",
            (klass, f"学生{i}", f"PC{i:02d}", now - 60 + i))
    db.con.commit()


def _copy_backup(src_db_path: Path, backups: Path, ts: int):
    backups.mkdir(parents=True, exist_ok=True)
    dst = backups / ("teacher-backup-%d.db" % ts)
    # 用 sqlite 在线备份拿一份干净的整库副本（库可能还在 WAL）
    import sqlite3
    s = sqlite3.connect(str(src_db_path))
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    return dst


def main() -> int:
    print("7.2.2 数据防呆回归")

    # ---------------- ① 自检 data_health ----------------
    t1 = _tmpdir("health")
    good_dir = t1 / "good"
    good_dir.mkdir()
    good = TeacherDB(str(good_dir / "teacher.db"))
    _seed(good)
    # 造一份「好备份」放在旁边
    bdir1 = good_dir / "data_maintenance" / "backups"
    _copy_backup(good_dir / "teacher.db", bdir1, int(time.time()) - 3600)
    h = good.data_health()
    if h["warn"] is False and h["current"]["roster"] == 12 and h["current"]["lessonReports"] == 30:
        ok(f"① 正常库不告警：名单 {h['current']['roster']} · 明细 {h['current']['lessonReports']}")
    else:
        bad(f"① 正常库误告警：{h}")
    if h["backup"] is None and len(h["candidates"]) >= 1 and h["candidates"][0]["ok"]:
        ok(f"① 候选备份探针可用：{h['candidates'][0]['name']} rows={h['candidates'][0]['rows']}")
    else:
        bad(f"① 候选备份探针异常：{h['candidates']}")

    # 模拟 12-23：新空库 + 旁边躺着一份「内容齐全」的旧备份
    bad_dir = t1 / "bad"
    bad_dir.mkdir()
    bdir2 = bad_dir / "data_maintenance" / "backups"
    _copy_backup(good_dir / "teacher.db", bdir2, 1797906816)   # 旧的全量备份
    empty = TeacherDB(str(bad_dir / "teacher.db"))
    h2 = empty.data_health()
    if h2["warn"] is True and h2["backup"] and h2["backup"]["name"] == "teacher-backup-1797906816.db" \
            and h2["backup"]["roster"] == 12 and h2["backup"]["lessonReports"] == 30:
        ok("① 空库自检告警，并指向内容齐全的那份备份")
    else:
        bad(f"① 空库自检未告警或选错备份：{h2}")

    # ---------------- ② 轮转 data_backup_prune ----------------
    # 2a 最新一份是空库（0 条）→ 拒绝删任何旧备份
    gdir = bad_dir / "data_maintenance" / "backups"
    for i in range(3):
        _copy_backup(good_dir / "teacher.db", gdir, 1797900000 + i * 1000)
    # 此刻最新的一份 = 空库构造时自动备的那份（空）；再显式备一份空库确保最新是空的
    empty.data_backup()
    before = len(list(gdir.glob("teacher-backup-*.db")))
    pr = empty.data_backup_prune(1, "test")
    after = len(list(gdir.glob("teacher-backup-*.db")))
    if pr.get("refused") is True and pr.get("deleted") == 0 and before == after and pr.get("reason"):
        ok(f"② 最新备份是空的 → 拒绝轮转（{before} 份一份没少）")
    else:
        bad(f"② 空最新备份仍被轮转：before={before} after={after} pr={pr}")

    # 2b 正常轮转：留最近 keep 份（同周）
    t2 = _tmpdir("prune")
    p2 = t2 / "db"
    p2.mkdir()
    pdir = p2 / "data_maintenance" / "backups"
    db2 = TeacherDB(str(p2 / "teacher.db"))
    _seed(db2)
    now = int(time.time())
    _copy_backup(p2 / "teacher.db", pdir, now + 5)          # 最新一份 = 有内容的正常备份
    for i in range(18):
        _copy_backup(p2 / "teacher.db", pdir, now - 100 - i * 60)
    before = len(list(pdir.glob("teacher-backup-*.db")))
    res = db2.data_backup_prune(5, "test", weekly=0)
    after = len(list(pdir.glob("teacher-backup-*.db")))
    if before >= 19 and res.get("deleted") == before - 5 and after == 5 and res.get("refused") is False:
        ok(f"② keep=5：{before} → {after}（删 {res['deleted']} 份）")
    else:
        bad(f"② keep=5 轮转异常：before={before} after={after} res={res}")

    # 2c 周备保底：跨 6 个自然周、keep=1 → 每周各留一份
    t3 = _tmpdir("weekly")
    p3 = t3 / "db"
    p3.mkdir()
    wdir = p3 / "data_maintenance" / "backups"
    db3 = TeacherDB(str(p3 / "teacher.db"))
    _seed(db3)
    today = datetime.now()
    for w in range(6):
        ts = int((today - timedelta(days=w * 7)).timestamp())
        _copy_backup(p3 / "teacher.db", wdir, ts)
    res = db3.data_backup_prune(1, "test", weekly=6)
    kept = dm._backup_list(db3)
    weeks = {dm._week_key(x["ts"]) for x in kept}
    if res.get("refused") is False and len(kept) >= 5 and len(weeks) >= 5:
        ok(f"② 周备份保底：keep=1 + weekly=6 → 留 {len(kept)} 份，覆盖 {len(weeks)} 个自然周")
    else:
        bad(f"② 周备份保底异常：kept={len(kept)} weeks={len(weeks)} res={res}")

    # ---------------- ③ 第二份备份（文档 镜像） ----------------
    mdir = dm._docs_backup_dir()
    if mdir.name == "信考讲练备份" and mdir.parent.name in ("Documents", "文档"):
        ok(f"③ 第二份备份目录 = {mdir}")
    else:
        bad(f"③ 第二份备份目录异常：{mdir}")
    n_mirror_before = len(dm._mirror_list())
    b = db2.data_backup()
    bk = db2.data_backups()
    if "mirror" in b and b.get("mirror") == "" and len(dm._mirror_list()) == n_mirror_before:
        ok("③ 临时库（非老师真实数据目录）备份不往「文档」写")
    else:
        bad(f"③ 临时库备份写了镜像：{b}")
    if bk.get("autoKeepDaily") == 14 and bk.get("autoKeepWeekly") == 8 \
            and bk.get("mirrorDir") and "mirrorCount" in bk:
        ok(f"③ data_backups 给出防呆参数：日备 {bk['autoKeepDaily']} 份 / 周备 {bk['autoKeepWeekly']} 周 / 镜像 {bk['mirrorCount']} 份")
    else:
        bad(f"③ data_backups 防呆字段缺失：{bk}")

    # ---------------- ④ 从备份恢复 ----------------
    name = "teacher-backup-1797906816.db"
    r = empty.data_backup_restore(name, "")
    if r.get("ok") is False and r.get("error") == "NEED_CONFIRM":
        ok("④ 没带 confirm 被拒（NEED_CONFIRM）")
    else:
        bad(f"④ 未确认也能恢复：{r}")
    r = empty.data_backup_restore("../teacher.db", "RESTORE")
    if r.get("ok") is False and r.get("error") == "BAD_NAME":
        ok("④ 非法文件名（路径穿越）被拒（BAD_NAME）")
    else:
        bad(f"④ 非法文件名没拦住：{r}")
    r = empty.data_backup_restore("teacher-backup-123.db", "RESTORE")
    if r.get("ok") is False and r.get("error") == "NOT_FOUND":
        ok("④ 不存在的备份被拒（NOT_FOUND）")
    else:
        bad(f"④ 不存在的备份没拦住：{r}")
    # 正在上课时拒绝
    empty.session_start("27", "", "1-40")
    r = empty.data_backup_restore(name, "RESTORE")
    if r.get("ok") is False and r.get("error") == "IN_CLASS":
        ok("④ 上课进行中拒绝整库恢复（IN_CLASS）")
    else:
        bad(f"④ 上课中仍能恢复：{r}")
    empty.session_end()
    # 正常恢复
    r = empty.data_backup_restore(name, "RESTORE")
    if r.get("ok") and r.get("roster") == 12 and r.get("lessonReports") == 30 and r.get("reports") == 4:
        ok(f"④ 恢复成功：名单 {r['roster']} · 明细 {r['lessonReports']} · 活动成绩 {r['reports']}")
    else:
        bad(f"④ 恢复结果不对：{r}")
    try:
        v = empty.q.execute("SELECT COUNT(*) FROM v_reports").fetchone()[0]
    except Exception as e:  # noqa: BLE001
        v = -1
        bad(f"④ 恢复后 v_reports 查询报错：{e}")
    if v == 34:
        ok(f"④ 恢复后 v_reports 可查（{v} 条 = 明细 30 + 活动 4）")
    else:
        bad(f"④ 恢复后 v_reports 行数不对：{v}")
    if r.get("safety") and Path(r["safety"]).is_file():
        ok("④ 恢复前已先把当前库另存一份（反悔药）")
    else:
        bad(f"④ 恢复前没留下当前库快照：{r.get('safety')}")
    logs = empty.data_log(5)
    acts = [x["action"] for x in (logs.get("items") if isinstance(logs, dict) else logs)]
    if "restore_backup" in acts:
        ok("④ 操作记录里有 restore_backup 审计")
    else:
        bad(f"④ 审计缺失：{acts}")
    h3 = empty.data_health()
    if h3["warn"] is False:
        ok("④ 恢复后自检不再告警")
    else:
        bad(f"④ 恢复后仍告警：{h3}")

    # ---------------- ⑤ 前端守卫 ----------------
    fe = ROOT / "desktop" / "src"
    sp = (fe / "screens" / "teacher" / "StudentsPage.tsx").read_text(encoding="utf-8")
    tm = (fe / "screens" / "TeacherMain.tsx").read_text(encoding="utf-8")
    dp = (fe / "screens" / "teacher" / "settings" / "DataMaintenancePanel.tsx").read_text(encoding="utf-8")
    api = (fe / "lib" / "dataMaintenanceApi.ts").read_text(encoding="utf-8")

    if "teacherApi.roster(klass" in sp and "registered === false" in sp:
        ok("⑤ 学生页「未登记」改读 /roster 的 registered===false（花名册里有、本堂没登记）")
    else:
        bad("⑤ 学生页「未登记」没挂到 /roster 的 registered")
    if "本堂未登记名单" in sp and "本堂名单外的人" in sp and "名单外{orphans.length" in sp \
            and "未登记{missCount ? " in sp:
        ok("⑤ 学生页按钮/弹窗文案：未登记（本堂未登记名单）· 名单外（本堂名单外的人）")
    else:
        bad("⑤ 学生页「未登记 / 名单外」文案或按钮不对")
    if "const inClass = goal > 0;" in sp and "const missCount = inClass ? missRows.length : 0;" in sp:
        ok("⑤ 未登记只在课中亮数字（未上课 / 归档后不报数）")
    else:
        bad("⑤ 未登记没按课中口径收口")
    if "dataMaintenanceApi.health()" in tm and "dataMaintenanceApi.restoreBackup(" in tm \
            and "数据异常：当前库比备份空很多" in tm and "从这份备份恢复" in tm:
        ok("⑤ 首页自检红条 +「从这份备份恢复」+ 二次确认都在")
    else:
        bad("⑤ 首页自检红条 / 恢复入口缺失")
    if '"/api/teacher/data/health"' in api and '"/api/teacher/data/backups/restore"' in api:
        ok("⑤ 前端 API：/data/health 与 /data/backups/restore 已接")
    else:
        bad("⑤ 前端 API 缺 health / restoreBackup")
    if "doRestoreBackup" in dp and "从备份恢复整个数据库" in dp and "r.refused" in dp:
        ok("⑤ 设置页备份弹窗：有整库恢复列表，且轮转被拒时照实提示")
    else:
        bad("⑤ 设置页备份恢复入口缺失")

    # 后端路由也在
    rt = (ROOT / "core" / "routers" / "teacher_parts" / "data_maintenance.py").read_text(encoding="utf-8")
    if '"/data/health"' in rt and '"/data/backups/restore"' in rt and "IN_CLASS" in rt:
        ok("⑤ 路由：/data/health · /data/backups/restore（含 IN_CLASS）已注册")
    else:
        bad("⑤ 路由缺 /data/health 或 /data/backups/restore")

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
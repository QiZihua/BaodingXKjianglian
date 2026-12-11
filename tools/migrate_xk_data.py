#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
信考讲练 —— 换电脑 / 备份迁移工具（独立脚本，只用标准库，可拷到实机运行）

为什么不用软件自带的「导出记录」
  那个只导 reports 一张表。真正在用的 lesson_reports（几万行明细）、roster 名单、
  archives 归档、attempts、offline、宠物/积分/任务、班级簿、布局偏好全带不走。
  本工具把「用户产生的数据」整包搬走。

数据分布（代码与使用说明第 8 节确认）
  %LOCALAPPDATA%\\XKTeacher\\teacher.db    教师成绩库（所有表都在这，含 WAL）
  %LOCALAPPDATA%\\XKTeacher\\teacher.json  设置（archive_dir 可能是绝对路径）
  %LOCALAPPDATA%\\XKTeacher\\归档\\         归档 JSON 文件副本
  %LOCALAPPDATA%\\XKTeacher\\teach\\        讲题数据（current_bank.json 可能写死题库路径）
  <安装目录>\\课堂记录\\                    下课归档的 json / txt
  <安装目录>\\题库\\                        题库（上级下发，通常很大，可选）
  %LOCALAPPDATA%\\XKPractice\\records.db   学生端成绩
  %LOCALAPPDATA%\\XKPracticeOffline\\      离线版学生端成绩

两个必须处理的坑
  1. teacher.db 是 WAL 模式：直接 copy 会漏掉未落盘的数据 → 一律用 SQLite backup 快照。
  2. 绝对路径：teacher.json 的 archive_dir、teach/current_bank.json 的 path 指向旧电脑，
     还原时改写/清空，否则新机「归档找不到 / 题库找不到」。

用法
  ★ 最简单：用 Python IDLE 打开本文件按 F5 → 交互菜单，输序号即可。
  ★ 命令行：
     python migrate_xk_data.py pack       打包旧机数据成一个 .zip
     python migrate_xk_data.py list 包.zip  查看包里有什么、各表多少行
     python migrate_xk_data.py restore 包.zip  在新机还原
     python migrate_xk_data.py merge        合并多台机器的数据（交互菜单「还原」里也能进）

合并入口
  交互菜单里不单列合并项：选「3 在新电脑还原数据」→ 再选「2 合并多台机器的数据」。
  命令行仍可直接 merge。

合并说明
  学生机：多台 XKPractice / XKPracticeOffline 的 records.db 并到一台；固定按 qid 去重
          （同一题只留一条，本机已有优先），无需选择。
  教师机：多份 teacher.db / 迁移包并到一台；有唯一键的表按业务键、其余按内容去重，
          同一份数据重复合并不会翻倍（已验证新增 0 行）。合并前自动整库备份，可回退。
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

MANIFEST = "manifest.json"
CORE_TABLES = (
    "archives", "attempts", "lesson_reports", "lessons", "offline", "pet_ledger",
    "pet_celebrate", "pet_config", "pet_owned", "pet_wallet", "roster", "reports",
    "seat_log", "class_task", "class_task_progress", "teach_progress", "flags",
)
# 可重建的缓存 / 运行痕迹，不进包
SKIP_NAMES = {
    "core.lock", "kernel.log", "monitor.json", ".wtest",
    "teacher.db-shm", "teacher.db-wal", "records.db-shm", "records.db-wal",
}
SKIP_DIRS = {"mdbcache", "__pycache__", "data_maintenance"}
VERSION_HINT = "两端版本必须一致（见软件「设置」页 / 标题栏）；迁移后先核对版本号再用。"


def ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        raise SystemExit("交互模式需要键盘输入；请用命令行方式。")


def confirm(prompt):
    return ask(prompt + "（输入 y / 是 确认，其它取消）：").strip().lower() in (
        "y", "yes", "是")


def local_root():
    return Path(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"))


def dir_size(path):
    if not path.exists():
        return 0, 0
    n = sz = 0
    for f in path.rglob("*"):
        if f.is_file():
            n += 1
            sz += f.stat().st_size
    return n, sz


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%.1f TB" % n


def db_stats(db):
    """只读统计各表行数，用于包内清单与还原后核对。"""
    out = {}
    if not db.exists():
        return out
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
        for (t,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            if t in ("sqlite_sequence", "xk_cleanup_trash", "xk_fix_log"):
                continue
            try:
                out[t] = con.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
            except Exception:
                pass
        con.close()
    except Exception as e:
        out["__error__"] = str(e)
    return out


def snapshot_db(src, dst):
    """用 SQLite backup 生成一致性快照（含 WAL 里未落盘的数据）。"""
    con = sqlite3.connect(str(src))
    try:
        out = sqlite3.connect(str(dst))
        try:
            con.backup(out)
        finally:
            out.close()
    finally:
        con.close()


def json_read(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def find_install_dir():
    """猜测安装目录（含「课堂记录」或「题库」的目录）。"""
    cands = []
    for root in (Path("D:/"), Path("C:/Program Files"), Path("C:/Program Files (x86)")):
        if not root.exists():
            continue
        try:
            for d in root.iterdir():
                if d.is_dir() and ("信考" in d.name or "xk" in d.name.lower()):
                    cands.append(d)
                    for sub in d.iterdir():
                        if sub.is_dir():
                            cands.append(sub)
        except Exception:
            pass
    cands.append(Path(sys.argv[0]).resolve().parent)
    seen, out = set(), []
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        if (c / "课堂记录").exists() or (c / "题库").exists():
            out.append(c)
    return out


# ---------------------------------------------------------------- pack
def do_pack(args):
    root = Path(args.teacher_dir).expanduser() if args.teacher_dir else local_root() / "XKTeacher"
    student = Path(args.student_dir).expanduser() if args.student_dir else local_root() / "XKPractice"
    offline = Path(args.offline_dir).expanduser() if args.offline_dir else local_root() / "XKPracticeOffline"
    install = Path(args.install_dir).expanduser() if args.install_dir else None
    banks = Path(args.banks_dir).expanduser() if args.banks_dir else None
    td = root / "teacher.db"

    print("=" * 64)
    print("打包旧电脑的数据")
    print("=" * 64)
    print("教师数据目录：%s %s" % (root, "✓" if root.exists() else "✗ 不存在"))
    print("教师成绩库  ：%s %s" % (td, ("%.1f MB" % (td.stat().st_size / 1048576)) if td.exists() else "✗ 不存在"))
    if not td.exists():
        raise SystemExit("找不到 teacher.db，确认目录后重试（命令行加 --teacher-dir）。")

    stats = db_stats(td)
    print("\n库内主要表行数：")
    for t in CORE_TABLES:
        if t in stats:
            print("  %-24s %d" % (t, stats[t]))

    # 安装目录 / 题库：交互时探测并询问
    if not args.noninteractive:
        guesses = find_install_dir()
        if install is None and guesses:
            print("\n探测到可能的安装目录：")
            for i, g in enumerate(guesses, 1):
                print("  %d  %s" % (i, g))
            raw = ask("选中编号（多个用逗号；直接回车=不打包课堂记录/题库）：").strip()
            for x in raw.split(","):
                if x.strip().isdigit() and 1 <= int(x) <= len(guesses):
                    install = guesses[int(x) - 1]
                    break
        if install is not None:
            print("安装目录：%s" % install)
            if banks is None and (install / "题库").exists():
                if confirm("把题库一起打进包？（题库通常几百 MB，新机若另发题库可跳过）"):
                    banks = install / "题库"
    if banks is not None and not banks.exists():
        print("题库目录不存在，跳过：%s" % banks)
        banks = None

    # 输出路径
    out = Path(args.out).expanduser() if args.out else None
    if out is None:
        stamp = time.strftime("%Y%m%d-%H%M")
        out = Path.cwd() / ("信考讲练数据迁移-%s.zip" % stamp)
    out.parent.mkdir(parents=True, exist_ok=True)

    abs_paths = {}
    tj = json_read(root / "teacher.json")
    if tj.get("archive_dir"):
        abs_paths["teacher.json:archive_dir"] = str(tj["archive_dir"])
    cb = json_read(root / "teach" / "current_bank.json")
    if cb.get("path"):
        abs_paths["teach/current_bank.json:path"] = str(cb["path"])

    manifest = {
        "kind": "xk-migration", "version": 1,
        "packed_at": int(time.time()),
        "packed_at_text": time.strftime("%Y-%m-%d %H:%M"),
        "source_localappdata": str(local_root()),
        "source_teacher_dir": str(root),
        "install_dir": str(install) if install else "",
        "banks_dir": str(banks) if banks else "",
        "stats": stats,
        "absolute_paths": abs_paths,
        "note": VERSION_HINT,
    }

    tmpdir = Path(tempfile.mkdtemp(prefix="xk_pack_"))
    tmpdb = tmpdir / "teacher.db"
    print("\n正在生成数据库快照（含 WAL）…")
    snapshot_db(td, tmpdb)
    studb = tmpdir / "student_records.db"
    offdb = tmpdir / "offline_records.db"
    if (student / "records.db").exists():
        snapshot_db(student / "records.db", studb)
    if (offline / "records.db").exists():
        snapshot_db(offline / "records.db", offdb)

    def add_tree(zf, base, arc, label):
        if not base.exists():
            return 0
        n, sz = dir_size(base)
        print("  打包 %-12s %4d 个文件  %s" % (label, n, human(sz)))
        cnt = 0
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(base)
            if f.name in SKIP_NAMES or any(p in SKIP_DIRS for p in rel.parts[:-1]):
                continue
            zf.write(f, "%s/%s" % (arc, rel.as_posix()))
            cnt += 1
        return cnt

    print("正在写压缩包：%s" % out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(tmpdb, "teacher_db/teacher.db")
        if studb.exists():
            zf.write(studb, "student/records.db")
        if offdb.exists():
            zf.write(offdb, "offline/records.db")
        for name in ("teacher.json",):
            f = root / name
            if f.is_file():
                zf.write(f, "teacher_settings/" + name)
        add_tree(zf, root / "归档", "teacher_archive", "归档")
        add_tree(zf, root / "teach", "teacher_teach", "讲题数据")
        add_tree(zf, root / "content", "teacher_content", "内容")
        if install and (install / "课堂记录").exists():
            add_tree(zf, install / "课堂记录", "classroom", "课堂记录")
        if banks:
            add_tree(zf, banks, "banks", "题库")
        zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))

    shutil.rmtree(tmpdir, ignore_errors=True)
    print("\n打包完成：%s（%s）" % (out, human(out.stat().st_size)))
    if abs_paths:
        print("发现 %d 处旧机绝对路径，还原时会自动处理：" % len(abs_paths))
        for k, v in abs_paths.items():
            print("  %s = %s" % (k, v))
    print(VERSION_HINT)
    print("\n把上面这个 zip 拷到新电脑，在新电脑运行本工具选「还原」。")


# ---------------------------------------------------------------- list
def do_list(pkg):
    pkg = Path(pkg).expanduser()
    if not pkg.exists():
        raise SystemExit("找不到包：%s" % pkg)
    with zipfile.ZipFile(pkg) as zf:
        names = zf.namelist()
        if MANIFEST not in names:
            raise SystemExit("这不是本工具打的包（缺 %s）" % MANIFEST)
        m = json.loads(zf.read(MANIFEST).decode("utf-8"))
    print("=" * 64)
    print("迁移包：%s" % pkg)
    print("=" * 64)
    print("打包时间：%s" % m.get("packed_at_text", "?"))
    print("来源机器：%s" % m.get("source_localappdata", "?"))
    print("包大小  ：%s" % human(pkg.stat().st_size))
    groups = {}
    for n in names:
        groups[n.split("/", 1)[0]] = groups.get(n.split("/", 1)[0], 0) + 1
    print("\n包内分组：")
    for g, c in sorted(groups.items()):
        print("  %-24s %d 个文件" % (g, c))
    print("\n库内表行数（还原后会核对）：")
    for t, n in sorted(m.get("stats", {}).items()):
        print("  %-24s %d" % (t, n))
    if m.get("absolute_paths"):
        print("\n旧机绝对路径（还原时会改写）：")
        for k, v in m["absolute_paths"].items():
            print("  %s = %s" % (k, v))
    print("\n" + m.get("note", VERSION_HINT))


# ---------------------------------------------------------------- restore
def safe_members(zf):
    """拒绝 zip-slip：成员名不允许绝对路径或 .. 穿越。"""
    out = []
    for n in zf.namelist():
        p = Path(n)
        if p.is_absolute() or ".." in p.parts:
            print("  跳过不安全路径：%s" % n)
            continue
        out.append(n)
    return out


def extract_group(zf, members, prefix, dest):
    dest = Path(dest)
    n = 0
    for name in members:
        if not name.startswith(prefix + "/"):
            continue
        rel = Path(name[len(prefix) + 1:])
        if not rel.parts:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(name) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        n += 1
    return n


def do_restore(pkg, args):
    pkg = Path(pkg).expanduser()
    if not pkg.exists():
        raise SystemExit("找不到包：%s" % pkg)
    with zipfile.ZipFile(pkg) as zf:
        members = safe_members(zf)
        if MANIFEST not in members:
            raise SystemExit("这不是本工具打的包（缺 %s）" % MANIFEST)
        m = json.loads(zf.read(MANIFEST).decode("utf-8"))

        print("=" * 64)
        print("在新电脑还原数据")
        print("=" * 64)
        print("包时间：%s  来源：%s"
              % (m.get("packed_at_text", "?"), m.get("source_localappdata", "?")))
        print("库行数：核心明细 %s 行 / 名单 %s 行 / 归档 %s 条"
              % (m.get("stats", {}).get("lesson_reports", 0),
                 m.get("stats", {}).get("roster", 0),
                 m.get("stats", {}).get("archives", 0)))
        tgt_teacher = Path(args.target_teacher_dir).expanduser() if args.target_teacher_dir else local_root() / "XKTeacher"
        tgt_student = Path(args.target_student_dir).expanduser() if args.target_student_dir else local_root() / "XKPractice"
        tgt_offline = Path(args.target_offline_dir).expanduser() if args.target_offline_dir else local_root() / "XKPracticeOffline"
        print("\n将写入：")
        print("  教师数据  %s" % tgt_teacher)
        print("  学生数据  %s" % tgt_student)
        print("  离线数据  %s" % tgt_offline)
        if not args.yes and not confirm("确认还原？（会先备份新机现有数据，可回退）"):
            print("已取消。")
            return
        tgt_install = Path(args.target_install_dir).expanduser() if args.target_install_dir else None
        if tgt_install is None and m.get("install_dir"):
            guesses = find_install_dir()
            if args.yes and guesses:
                tgt_install = guesses[0]
            elif guesses:
                print("\n探测到安装目录：")
                for i, g in enumerate(guesses, 1):
                    print("  %d  %s" % (i, g))
                raw = ask("选中编号（回车=不还原课堂记录）：").strip()
                if raw.strip().isdigit() and 1 <= int(raw) <= len(guesses):
                    tgt_install = guesses[int(raw) - 1]

        for d in (tgt_teacher, tgt_student, tgt_offline):
            d.mkdir(parents=True, exist_ok=True)

        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_dir = tgt_teacher / ("迁移前备份-%s" % stamp)
        backup_dir.mkdir(parents=True, exist_ok=True)
        print("\n备份新机现有数据到：%s" % backup_dir)
        for f in ("teacher.db", "teacher.json"):
            p = tgt_teacher / f
            if p.exists():
                if f == "teacher.db":
                    snapshot_db(p, backup_dir / f)
                else:
                    shutil.copy2(p, backup_dir / f)
        # 学生库快照备份
        for src, name in ((tgt_student / "records.db", "student_records.db"),
                          (tgt_offline / "records.db", "offline_records.db")):
            if src.exists():
                snapshot_db(src, backup_dir / name)

        # 写教师库：用快照文件替换，同时删除旧 WAL/shm（否则旧 WAL 会污染新库）
        print("还原教师成绩库…")
        tmpdir = Path(tempfile.mkdtemp(prefix="xk_restore_"))
        tmpdb = tmpdir / "teacher.db"
        with zf.open("teacher_db/teacher.db") as src, open(tmpdb, "wb") as dst:
            shutil.copyfileobj(src, dst)
        target_db = tgt_teacher / "teacher.db"
        shutil.copy2(tmpdb, target_db)
        for suffix in ("-wal", "-shm"):
            q = Path(str(target_db) + suffix)
            if q.exists():
                q.unlink()
        shutil.rmtree(tmpdir, ignore_errors=True)

        print("还原设置 / 归档 / 讲题数据…")
        n_json = extract_group(zf, members, "teacher_settings", tgt_teacher)
        n_arc = extract_group(zf, members, "teacher_archive", tgt_teacher / "归档")
        n_teach = extract_group(zf, members, "teacher_teach", tgt_teacher / "teach")
        n_content = extract_group(zf, members, "teacher_content", tgt_teacher / "content")
        n_stu = extract_group(zf, members, "student", tgt_student)
        n_off = extract_group(zf, members, "offline", tgt_offline)
        if tgt_install:
            n_cls = extract_group(zf, members, "classroom", tgt_install / "课堂记录")
            print("  课堂记录 %d 个文件" % n_cls)
        if m.get("banks_dir") and not args.no_banks:
            # 题库还原到原包里记录的位置的同级「题库」；新机可显式指定
            bank_dest = Path(args.target_banks_dir).expanduser() if args.target_banks_dir else (
                tgt_install / "题库" if tgt_install else tgt_teacher / "题库")
            n_bank = extract_group(zf, members, "banks", bank_dest)
            print("  题库 %d 个文件 → %s" % (n_bank, bank_dest))

        # 处理绝对路径
        tj_path = tgt_teacher / "teacher.json"
        tj = json_read(tj_path)
        changed = False
        if tj.get("archive_dir"):
            old = str(tj["archive_dir"])
            if not Path(old).exists() or Path(old) != tgt_teacher / "归档":
                tj["archive_dir"] = str(tgt_teacher / "归档")
                changed = True
                print("  改写归档路径：%s → %s" % (old, tj["archive_dir"]))
        if changed:
            tj_path.write_text(json.dumps(tj, ensure_ascii=False, indent=2), encoding="utf-8")

        cb_path = tgt_teacher / "teach" / "current_bank.json"
        if cb_path.exists():
            cb = json_read(cb_path)
            if cb.get("path"):
                old = str(cb["path"])
                # 题库若随包还原，指向新机题库位置；否则清空让软件自动找最新题库
                if m.get("banks_dir") and not args.no_banks:
                    tgt_bank = Path(args.target_banks_dir).expanduser() if args.target_banks_dir else (
                        tgt_install / "题库" if tgt_install else tgt_teacher / "题库")
                    cb["path"] = str(tgt_bank)
                    print("  改写题库路径：%s → %s" % (old, cb["path"]))
                else:
                    cb.pop("path", None)
                    print("  清空旧题库路径：%s（软件会自动找新机题库）" % old)
                cb_path.write_text(json.dumps(cb, ensure_ascii=False, indent=2), encoding="utf-8")

    # 校验行数
    print("\n校验还原结果：")
    after = db_stats(target_db)
    bad = []
    for t, n in m.get("stats", {}).items():
        got = after.get(t)
        if got != n:
            bad.append((t, n, got))
    if bad:
        for t, want, got in bad[:20]:
            print("  ✗ %-22s 应为 %s，实为 %s" % (t, want, got))
        print("  ⚠ 有 %d 张表行数不一致，先别用，回到备份目录核对。" % len(bad))
    else:
        print("  ✓ 全部表行数一致，数据完整。")
    print("\n还原完成。新机数据备份在：%s" % backup_dir)
    print("注意：")
    print("  1. %s" % VERSION_HINT)
    print("  2. 首次启动若提示题库未加载，把题库文件夹放到新机安装目录\\题库\\ 后重启。")
    print("  3.  classroom / 归档文件是 JSON 副本，成绩库里也有一份，重复不影响使用。")


# ---------------------------------------------------------------- merge
# 合并策略：每张表怎么判断"同一条、不重复导入"。
#   (表, 去重方式)  dedup=unique_index → 依赖表自带的 UNIQUE 索引，INSERT OR IGNORE
#                   dedup=content     → 没有唯一键，按整行内容指纹去重（学生端 records）
#                   dedup=all         → 无唯一键且语义上允许重复（日志/流水），原样追加
# 教师库里 reports / lesson_reports 的 rid 是软件补发幂等键，用 OR IGNORE 最安全。
# 策略简化：有 UNIQUE 索引的表一律 INSERT OR IGNORE（按业务键去重）；
# 没有任何唯一键的纯日志表才原样追加。表的去重方式在运行时用 PRAGMA 自动判定，
# 下面的字典只标注"即使有唯一键也仍可能合法重复"的例外（目前留空）。
MERGE_FORCE_APPEND = set()
# 这些表合并会互相冲突或不是"用户数据"，跳过
MERGE_SKIP = {"sqlite_sequence", "data_maintenance_log", "data_quarantine",
              "xk_cleanup_trash", "xk_fix_log"}


def list_tables(db):
    con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
    try:
        return [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    finally:
        con.close()


def _table_cols(con, table):
    return [r[1] for r in con.execute('PRAGMA table_info("%s")' % table)]


def _has_unique_index(con, table):
    for r in con.execute('PRAGMA index_list("%s")' % table):
        if r[2] == 1:
            return True
    return False


def _autoincrement_pk(con, table):
    """返回自增主键列名（INTEGER PRIMARY KEY 单列），否则 None。
    合并时必须排除它：源库和目标库的 id 各自从 1 开始，带着 id 插会误撞/误挡。"""
    info = list(con.execute('PRAGMA table_info("%s")' % table))
    pks = [r for r in info if r[5]]
    if len(pks) == 1 and pks[0][2].upper() == "INTEGER":
        return pks[0][1]
    return None


def merge_one_table(src_con, dst_con, table, mode, dedup_content=False, dedup_key=None):
    """把源表行并入目标表；返回 (尝试, 实际新增, 去重跳过)。

    dedup_key 指定单列去重键（学生机固定用 qid）：该键在目标库已存在就跳过，
    本机已有记录优先，不同机器重复出现的同一题只留一条。
    """
    auto_pk = _autoincrement_pk(dst_con, table)
    scols = _table_cols(src_con, table)
    dcols = set(_table_cols(dst_con, table))
    # 排除自增主键，让目标库重新分配 id
    cols = [c for c in scols if c in dcols and c != auto_pk]
    if not cols:
        return 0, 0, 0
    collist = ",".join('"%s"' % c for c in cols)
    rows = src_con.execute('SELECT %s FROM "%s"' % (collist, table)).fetchall()
    ph = ",".join("?" for _ in cols)
    sql = 'INSERT %s INTO "%s"(%s) VALUES(%s)' % (
        "OR IGNORE" if mode != "all" else "", table, collist, ph)
    added = skipped = 0
    seen = set()
    key_i = cols.index(dedup_key) if (dedup_key and dedup_key in cols) else None
    if key_i is not None or dedup_content:
        # 目标库已有内容也算"已存在"，否则重复合并会翻倍
        for row in dst_con.execute('SELECT %s FROM "%s"' % (collist, table)):
            seen.add(_dedup_fingerprint(row, key_i))
    for row in rows:
        if key_i is not None or dedup_content:
            key = _dedup_fingerprint(row, key_i)
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
        before = dst_con.total_changes
        try:
            dst_con.execute(sql, row)
        except sqlite3.IntegrityError:
            skipped += 1
            continue
        if dst_con.total_changes > before:
            added += 1
    return len(rows), added, skipped


def _dedup_fingerprint(row, key_i):
    """按去重键取指纹；key_i 为 None 时按整行内容。"""
    if key_i is None:
        return tuple("" if v is None else str(v) for v in row)
    v = row[key_i]
    return ("" if v is None else str(v),)


def _merge_db_into(target, sources, label):
    """把多个源库的记录并入一个目标库（先备份、事务、逐表统计）。

    学生机固定按 qid 去重（无需用户选择）；教师机按唯一键 + 内容双重去重。
    """
    target = Path(target)
    if not target.exists():
        raise SystemExit("目标库不存在：%s" % target)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_dir = target.parent / ("合并前备份-%s" % stamp)
    backup_dir.mkdir(parents=True, exist_ok=True)
    bdst = sqlite3.connect(str(backup_dir / target.name))
    tcon = sqlite3.connect(str(target))
    try:
        tcon.backup(bdst)          # 合并前完整备份（含 WAL）
    finally:
        bdst.close()

    src_cons = []
    for s in sources:
        s = Path(s)
        if not s.exists():
            raise SystemExit("找不到源库：%s" % s)
        src_cons.append(sqlite3.connect("file:%s?mode=ro" % s.as_posix(), uri=True))

    print("\n目标库：%s" % target)
    print("源库 %d 个：" % len(src_cons))
    for s, c in zip(sources, src_cons):
        print("  %s  (%s 行 records)" % (
            s, c.execute('SELECT count(*) FROM records').fetchone()[0]
            if label == "学生机" else
            c.execute('SELECT count(*) FROM reports').fetchone()[0]))
    print("去重：%s" % ("学生成绩固定按 qid（同一题只留一条，本机已有优先）"
                       if label == "学生机" else
                       "教师库：有唯一键的表按业务键，无键的表按内容去重"))
    if not confirm("确认合并？（已先备份，可回退）"):
        print("已取消。")
        for c in src_cons:
            c.close()
        tcon.close()
        return

    total_added = 0
    try:
        if label == "学生机":
            # 学生端只有 records 一张表：固定按 qid 去重，不再询问用户
            for src in src_cons:
                n, a, sk = merge_one_table(src, tcon, "records", "unique_index",
                                           dedup_key="qid")
                total_added += a
                print("  records：读 %d 行，新增 %d 行，按 qid 跳过 %d 行" % (n, a, sk))
        else:
            tables = [t for t in list_tables(target) if t not in MERGE_SKIP]
            for src in src_cons:
                src_tables = set(list_tables(Path(sources[src_cons.index(src)])))
                print("\n合并源：%s" % sources[src_cons.index(src)])
                for t in tables:
                    if t not in src_tables:
                        continue
                    # 有唯一索引 → OR IGNORE；无论有无唯一键都再叠一层内容去重。
                    # 原因：部分唯一索引（如 lessons 的 source_archive_id WHERE NOT NULL）
                    # 挡不住空值行，只靠 OR IGNORE 会让整库重复导入翻倍。
                    has_uniq = _has_unique_index(tcon, t)
                    if t in MERGE_FORCE_APPEND:
                        mode, dc = "all", False
                    elif has_uniq:
                        mode, dc = "unique_index", True
                    else:
                        mode, dc = "content", True
                    n, a, _sk = merge_one_table(src, tcon, t, mode, dedup_content=dc)
                    if n:
                        total_added += a
                        tag = "追加" if mode == "all" else (
                            "按内容去重" if dc else "按唯一键去重")
                        print("  %-22s 读 %6d 行，新增 %6d 行  [%s]" % (t, n, a, tag))
        tcon.commit()
    except Exception as e:
        tcon.rollback()
        raise SystemExit("合并失败，已回滚：%s" % e)
    finally:
        for c in src_cons:
            c.close()
        tcon.close()
    print("\n合并完成：新增 %d 行。备份在：%s" % (total_added, backup_dir))
    print("回退：把备份里的 %s 覆盖回 %s 即可。" % (target.name, target))


def _points_to_db(points, label):
    """从一批 .db / 迁移包 .zip / 目录里，提取出要合并的库文件路径。"""
    out = []
    for raw in points:
        p = Path(raw.strip()).expanduser()
        if not p.exists():
            print("  跳过不存在：%s" % p)
            continue
        if p.is_dir():
            cand = p / ("records.db" if label == "学生机" else "teacher.db")
            if cand.exists():
                out.append(cand)
            else:
                print("  目录里找不到库：%s" % p)
        elif p.suffix.lower() == ".db":
            out.append(p)
        elif p.suffix.lower() == ".zip":
            # 迁移包：解包里面的库到临时目录
            tmp = Path(tempfile.mkdtemp(prefix="xk_merge_"))
            with zipfile.ZipFile(p) as zf:
                member = ("student/records.db" if label == "学生机"
                          else "teacher_db/teacher.db")
                if member in zf.namelist():
                    dst = tmp / ("student_records.db" if label == "学生机" else "teacher.db")
                    with zf.open(member) as s, open(dst, "wb") as d:
                        shutil.copyfileobj(s, d)
                    out.append(dst)
                else:
                    print("  包里没有 %s：%s" % (member, p))
        else:
            print("  不认识的文件：%s" % p)
    return out


def do_merge(args=None):
    print("=" * 64)
    print("合并多台机器的数据")
    print("=" * 64)
    print("  1  合并学生机 —— 多台学生机的成绩并到一台")
    print("  2  合并教师机 —— 多份教师数据 / 迁移包并到一台")
    print("  0  返回")
    c = ask("\n输入序号回车：").strip()
    if c == "0":
        return
    label = "学生机" if c == "1" else "教师机" if c == "2" else None
    if not label:
        print("无效序号。")
        return

    default_target = (local_root() / "XKPractice" / "records.db" if label == "学生机"
                      else local_root() / "XKTeacher" / "teacher.db")
    print("\n【%s合并】" % label)
    print("目标库（本机，会被追加）：%s" % default_target)
    tgt = ask("目标库路径（回车=用上面这个）：\n> ").strip().strip('"')
    target = Path(tgt).expanduser() if tgt else default_target

    print("\n源数据：可以是 .db 文件、迁移包 .zip、或数据目录（XKTeacher / XKPractice）。")
    print("多个用换行输入，全部输完后单独按一次回车结束。")
    points = []
    while True:
        line = ask("> ")
        if not line.strip():
            break
        points.append(line)
    if not points:
        print("没有源数据，已取消。")
        return
    sources = _points_to_db(points, label)
    if not sources:
        print("没找到可用的源库，已取消。")
        return

    if label == "学生机":
        print("\n学生成绩固定按 qid 去重：同一题只留一条，本机已有记录优先，无需选择。")
    _merge_db_into(target, sources, label)


# ---------------------------------------------------------------- 菜单
def menu():
    while True:
        print("\n" + "=" * 64)
        print("信考讲练 数据迁移工具")
        print("=" * 64)
        print("  1  打包旧电脑的数据（生成一个 .zip）")
        print("  2  查看迁移包内容")
        print("  3  在新电脑还原数据 / 合并多台机器的数据")
        print("  0  退出")
        c = ask("\n输入序号回车：").strip()
        try:
            if c == "0":
                print("已退出。")
                return
            if c == "1":
                out = ask("压缩包存到哪里？（回车=当前目录，文件名自动带日期）\n> ").strip()
                if not confirm("开始打包？（先退出教师端）"):
                    continue
                do_pack(argparse.Namespace(**{
                    "teacher_dir": "", "student_dir": "", "offline_dir": "",
                    "install_dir": "", "banks_dir": "", "noninteractive": False,
                    "out": out or ""}))
            elif c == "2":
                do_list(ask("迁移包路径：\n> ").strip().strip('"'))
            elif c == "3":
                print("\n还原 / 合并：")
                print("  1  从迁移包还原到本机")
                print("  2  合并多台机器的数据（学生机 / 教师机）")
                print("  0  返回上一级")
                sub = ask("\n输入序号回车：").strip()
                if sub == "1":
                    pkg = ask("迁移包路径：\n> ").strip().strip('"')
                    do_restore(pkg, argparse.Namespace(
                        yes=False, target_teacher_dir="", target_student_dir="",
                        target_offline_dir="", target_install_dir="", target_banks_dir="",
                        no_banks=False))
                elif sub == "2":
                    do_merge()
                elif sub != "0":
                    print("  无效序号：%s" % sub)
            else:
                print("  无效序号：%s" % c)
        except SystemExit as e:
            print("  操作未完成：%s" % e)
        except Exception as e:
            print("  出错：%s" % e)


def main():
    ap = argparse.ArgumentParser(description="信考讲练 数据迁移工具")
    ap.add_argument("action", nargs="?", help="pack / list / restore / merge；不填进交互菜单")
    ap.add_argument("pkg", nargs="?", help="list / restore 用的 .zip 路径")
    ap.add_argument("--teacher-dir", default="", help="源 XKTeacher 目录")
    ap.add_argument("--student-dir", default="", help="源 XKPractice 目录")
    ap.add_argument("--offline-dir", default="", help="源 XKPracticeOffline 目录")
    ap.add_argument("--install-dir", default="", help="源安装目录（含课堂记录/题库）")
    ap.add_argument("--banks-dir", default="", help="源题库目录")
    ap.add_argument("--out", default="", help="打包输出 .zip 路径")
    ap.add_argument("--target-teacher-dir", default="")
    ap.add_argument("--target-student-dir", default="")
    ap.add_argument("--target-offline-dir", default="")
    ap.add_argument("--target-install-dir", default="")
    ap.add_argument("--target-banks-dir", default="")
    ap.add_argument("--no-banks", action="store_true", help="还原时不还原题库")
    ap.add_argument("--noninteractive", action="store_true", help="打包时不询问")
    ap.add_argument("--yes", action="store_true", help="还原时跳过确认")
    args = ap.parse_args()
    if not args.action:
        menu()
        return
    if args.action == "pack":
        do_pack(args)
    elif args.action == "list":
        if not args.pkg:
            raise SystemExit("list 需要包路径")
        do_list(args.pkg)
    elif args.action == "restore":
        if not args.pkg:
            raise SystemExit("restore 需要包路径")
        do_restore(args.pkg, args)
    elif args.action == "merge":
        do_merge(args)
    else:
        raise SystemExit("未知动作：%s（pack / list / restore / merge）" % args.action)


if __name__ == "__main__":
    main()

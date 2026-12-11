#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
教师机脏数据体检 / 清理 / 恢复 —— 独立脚本，可直接拷到实际使用机运行。

为什么需要它
  软件内置的「设置 → 数据源维护」有三道硬限制：
    1. 只覆盖 6 条白名单规则，attempts / lesson_reports / 宠物表等从不体检；
    2. flags 整张表属于 PROTECTED_TABLES，用过的班级、上次课堂状态永远删不掉；
    3. 近 7 天数据、进行中课堂、含作答归档一律受保护。
  本脚本绕过界面，但坚持三条底线：先备份、只按白名单删、删掉的能恢复。

用法（在教师机上，先退出教师端）
  ★ 最简单：直接用 Python IDLE 打开本文件，按 F5 运行 → 出现交互菜单，输入序号即可，
    不用记任何命令、不用手工建 JSON 映射文件。
    菜单 2 看写错项 → 3 修正（保成绩）或 9 删除（连成绩删）；菜单 5 输 ALL 清全部空数据；
    菜单 6 恢复删除、菜单 4 撤回修正。写操作前自动备份。
  ★ 命令行方式（可选）：
  python clean_teacher_data.py scan                   只读体检（空数据 / 演示数据）
  python clean_teacher_data.py values                 列出所有班级 / 姓名取值，标出可疑写错项
  python clean_teacher_data.py fix --map-file m.json --yes   按映射批量修正写错的班级 / 姓名
  python clean_teacher_data.py undo --yes             撤回 fix 的全部改动
  python clean_teacher_data.py clean --only flag_history,attempt_test --yes
  python clean_teacher_data.py restore                撤回 clean 的删除
  python clean_teacher_data.py trash                  查看隔离区

映射文件 m.json 格式（只写需要改的，值是"改成什么"）：
  {"klass": {"26班": "26"}, "student": {"张三 ": "张三"}}

数据库位置
  默认 %LOCALAPPDATA%\\XKTeacher\\teacher.db，可用 --db 显式指定。
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

TRASH = "xk_cleanup_trash"
FIXLOG = "xk_fix_log"

# 班级 / 姓名相关列：用于扫描"写错"的早期数据
# 班级列一律应是纯数字（使用说明：最多 6 位），带"班"字/空格/文字 = 写错
CLASS_COLS = ("klass",)
NAME_COLS = ("student", "student_raw", "raw_name", "canonical_name")

# flags 里属于"使用痕迹"的键；以下是系统标记，绝不动：
# teacher_name / roster_ver / features_seeded / migration_v500
FLAG_HISTORY_KEYS = (
    "session", "klass_book", "classroom_seats", "classroom_goal",
    "deductions", "students_layout", "group_race", "group_mode",
)

# 表规则：key -> (表名, WHERE, 说明, 是否默认谨慎)
TABLE_RULES = {
    "lesson_empty": (
        "lessons",
        "trim(coalesce(klass,''))='' OR (ended_at<>0 AND ended_at=started_at)",
        "空课堂 / 零时长课堂", True),
    "archive_empty": (
        "archives",
        "coalesce(reports,0)=0 AND coalesce(seen,0)=0 AND coalesce(calls,0)=0",
        "空归档", False),
    "attempt_test": (
        "attempts",
        "lower(coalesce(klass,'')) LIKE '%test%' OR lower(coalesce(student,'')) "
        "LIKE '%test%' OR klass LIKE '%测试%' OR student LIKE '%测试%' "
        "OR lower(coalesce(bank_version,''))='test'",
        "测试 / 演示作答", False),
    "report_demo": (
        "reports", "coalesce(demo,0)=1", "演示成绩", False),
    "report_no_identity": (
        "reports",
        "trim(coalesce(klass,''))='' OR trim(coalesce(student,''))=''",
        "缺班级 / 姓名成绩", False),
    "lesson_report_bad": (
        "lesson_reports",
        "trim(coalesce(klass,''))='' OR trim(coalesce(student,''))=''",
        "缺班级 / 姓名的课堂明细", True),
}


def default_db() -> Path:
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return Path(root) / "XKTeacher" / "teacher.db"


def connect(path: Path, readonly=True):
    if readonly:
        if not path.exists():
            raise SystemExit("找不到数据库：%s" % path)
        return sqlite3.connect("file:%s?mode=ro" % path.as_posix(), uri=True)
    return sqlite3.connect(str(path))


def cols(con, table):
    return [r[1] for r in con.execute('PRAGMA table_info("%s")' % table)]


def fmt_time(ts):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(ts)))
    except Exception:
        return str(ts)


def scan(con, db_path):
    print("数据库：%s" % db_path)
    print("大小：%d bytes\n" % (db_path.stat().st_size if db_path.exists() else 0))

    print("=== 1. flags 中的使用痕迹（界面无法删除）===")
    for name in FLAG_HISTORY_KEYS:
        r = con.execute("SELECT value FROM flags WHERE name=?", (name,)).fetchone()
        if r and r[0] not in (None, "", "[]", "{}", "0", "off"):
            v = str(r[0])
            print("  %-20s %s%s" % (name, v[:100], "…" if len(v) > 100 else ""))

    print("\n=== 2. 表内脏数据 ===")
    summary = {}
    for key, (table, where, label, cautious) in TABLE_RULES.items():
        try:
            n = con.execute('SELECT COUNT(*) FROM "%s" WHERE %s' % (table, where)).fetchone()[0]
        except Exception as e:
            n = -1
            label += "（规则字段不匹配：%s）" % e
        summary[key] = n
        print("  %-22s %-22s %s 条%s" % (
            key, label, n, "  [谨慎]" if cautious and n else ""))

    print("\n=== 3. 各表行数 ===")
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        if t in ("sqlite_sequence", TRASH):
            continue
        n = con.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        print("  %-24s %d" % (t, n))
    return summary


def ensure_trash(con):
    con.execute(
        'CREATE TABLE IF NOT EXISTS "%s" ('
        "id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, ref TEXT, "
        "flag_name TEXT, payload TEXT, deleted_at INTEGER, restored_at INTEGER)"
        % TRASH)


def backup(con, db_path):
    folder = db_path.parent / "data_maintenance" / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("teacher-backup-clean-%d.db" % int(time.time()))
    dst = sqlite3.connect(str(target))
    try:
        con.backup(dst)
    finally:
        dst.close()
    print("已备份：%s (%d bytes)" % (target, target.stat().st_size))
    return target


def do_clean(con, only, db_path, skip_backup=False):
    only = set(x for x in (only or "").split(",") if x)
    if not only:
        raise SystemExit("请指定 --only，例如 --only flag_history,attempt_test,archive_empty")
    unknown = only - set(TABLE_RULES) - {"flag_history"}
    if unknown:
        raise SystemExit("未知类别：%s" % ", ".join(sorted(unknown)))

    print("将清理：%s" % ", ".join(sorted(only)))
    if not skip_backup:
        backup(con, db_path)
    ensure_trash(con)
    now = int(time.time())
    moved = 0

    if "flag_history" in only:
        for name in FLAG_HISTORY_KEYS:
            r = con.execute("SELECT value FROM flags WHERE name=?", (name,)).fetchone()
            if not r:
                continue
            con.execute(
                'INSERT INTO "%s"(source,ref,flag_name,payload,deleted_at) '
                "VALUES('flags',?,?,?,?)" % TRASH,
                (name, name, json.dumps({"name": name, "value": r[0]}, ensure_ascii=False), now))
            con.execute("DELETE FROM flags WHERE name=?", (name,))
            moved += 1
            print("  flags.%s 已清理" % name)

    for key in sorted(only & set(TABLE_RULES)):
        table, where, label, _ = TABLE_RULES[key]
        columns = cols(con, table)
        if "id" not in columns:
            print("  跳过 %s：表无 id 列，无法精确回退" % key)
            continue
        rows = con.execute('SELECT * FROM "%s" WHERE %s' % (table, where)).fetchall()
        for row in rows:
            d = dict(zip(columns, row))
            con.execute(
                'INSERT INTO "%s"(source,ref,payload,deleted_at) VALUES(?,?,?,?)' % TRASH,
                (table, str(d["id"]),
                 json.dumps(d, ensure_ascii=False, default=str), now))
            con.execute('DELETE FROM "%s" WHERE id=?' % table, (d["id"],))
        moved += len(rows)
        print("  %s：清理 %d 条" % (key, len(rows)))

    con.commit()
    print("\n共清理 %d 项。需要撤回时执行：python %s restore" % (moved, Path(sys.argv[0]).name))


def do_restore(con, db_path):
    ensure_trash(con)
    rows = con.execute(
        'SELECT id,source,ref,flag_name,payload FROM "%s" '
        'WHERE coalesce(restored_at,0)=0 ORDER BY id' % TRASH
    ).fetchall()
    if not rows:
        print("隔离区为空，无需恢复。")
        return
    backup(con, db_path)
    now = int(time.time())
    ok, fail = 0, []
    for tid, source, ref, flag_name, payload in rows:
        data = json.loads(payload)
        try:
            if source == "flags":
                con.execute("INSERT OR REPLACE INTO flags(name,value) VALUES(?,?)",
                            (data["name"], data["value"]))
            else:
                keys = list(data.keys())
                con.execute('INSERT OR REPLACE INTO "%s"(%s) VALUES(%s)' % (
                    source, ",".join('"%s"' % k for k in keys),
                    ",".join("?" for _ in keys)), [data[k] for k in keys])
            con.execute('UPDATE "%s" SET restored_at=? WHERE id=?' % TRASH, (now, tid))
            ok += 1
        except Exception as e:
            fail.append((tid, source, str(e)))
    con.commit()
    print("已恢复 %d 项。" % ok)
    for item in fail:
        print("  恢复失败：%s" % (item,))


# 成绩列：用于提示"这一批删除会带走多少条成绩"
SCORE_COLS = ("score", "got", "total", "point", "points", "mark", "grade",
              "correct", "right", "award")


def drop_preview(con, klass_values, name_values):
    """统计按班级/姓名删除会影响哪些表、多少行、其中多少带成绩。"""
    groups = []
    for wanted, values in ((CLASS_COLS, klass_values), (NAME_COLS, name_values)):
        for t, cs in _tables_with_cols(con, wanted).items():
            tcols = cols(con, t)
            scores = [c for c in tcols if c in SCORE_COLS]
            score_cond = (" AND (" + " OR ".join(
                'CAST("%s" AS REAL)<>0' % c for c in scores) + ")") if scores else ""
            for c in cs:
                for val in values:
                    n = con.execute('SELECT COUNT(*) FROM "%s" WHERE "%s"=?' % (t, c),
                                    (val,)).fetchone()[0]
                    if not n:
                        continue
                    scored = 0
                    if score_cond:
                        scored = con.execute(
                            'SELECT COUNT(*) FROM "%s" WHERE "%s"=?%s' % (t, c, score_cond),
                            (val,)).fetchone()[0]
                    groups.append((t, c, val, n, scored))
    return groups


def do_drop(con, klass_values, name_values, db_path, skip_backup=False, quiet=False):
    """删除指定班级/姓名的所有记录（跨表），每行进隔离区，可 restore。"""
    groups = drop_preview(con, klass_values, name_values)
    if not groups:
        print("这些值在库里没有对应记录，无需删除。")
        return
    total = sum(g[3] for g in groups)
    scored = sum(g[4] for g in groups)
    if not quiet:
        print("\n=== 将删除的记录 ===")
        for t, col, val, n, sc in groups:
            print("  %-22s %s=%r  %6d 条%s" % (
                t, col, val, n, "（其中 %d 条带成绩）" % sc if sc else ""))
        print("\n合计 %d 行，其中 %d 行带成绩。"
              % (total, scored))
        if scored:
            print("⚠️  删除后这些成绩会消失；事后可用菜单 6 从隔离区恢复。")

    if not skip_backup:
        backup(con, db_path)
    ensure_trash(con)
    now = int(time.time())
    deleted = 0
    done = set()
    for t, col, val, _n, _sc in groups:
        if (t, col, val) in done:
            continue
        done.add((t, col, val))
        columns = cols(con, t)
        rows = con.execute('SELECT * FROM "%s" WHERE "%s"=?' % (t, col),
                           (val,)).fetchall()
        for row in rows:
            d = dict(zip(columns, row))
            con.execute(
                'INSERT INTO "%s"(source,ref,payload,deleted_at) VALUES(?,?,?,?)' % TRASH,
                (t, str(d.get("id") or ""),
                 json.dumps(d, ensure_ascii=False, default=str), now))
        con.execute('DELETE FROM "%s" WHERE "%s"=?' % (t, col), (val,))
        deleted += len(rows)
        print("  %s.%s=%r 已删 %d 行" % (t, col, val, len(rows)))

    # 班级候选里也去掉这些值（klass_book 是 JSON 数组）
    removed_flags = 0
    kv = set(str(x) for x in klass_values)
    if kv:
        r = con.execute("SELECT value FROM flags WHERE name='klass_book'").fetchone()
        if r and r[0]:
            try:
                arr = json.loads(r[0])
                new = [x for x in arr if str(x) not in kv]
                if new != arr:
                    con.execute(
                        'INSERT INTO "%s"(source,ref,flag_name,payload,deleted_at) '
                        "VALUES('flags','klass_book','klass_book',?,?)" % TRASH,
                        (json.dumps({"name": "klass_book", "value": r[0]},
                                    ensure_ascii=False), now))
                    con.execute("UPDATE flags SET value=? WHERE name='klass_book'",
                                (json.dumps(new, ensure_ascii=False),))
                    removed_flags = 1
                    print("  flags.klass_book 已去掉：%s"
                          % ", ".join(repr(x) for x in arr if str(x) in kv))
            except Exception as e:
                print("  flags.klass_book 解析失败，跳过：%s" % e)

    con.commit()
    print("\n共删除 %d 行%s。撤回：菜单 6（restore --yes）"
          % (deleted, "，并清理了班级候选" if removed_flags else ""))


def _is_suspect_klass(v):
    """班级应为 1-6 位纯数字；其余（含'班'、空格、文字、空）都算写错。"""
    s = "" if v is None else str(v)
    return not (s.isdigit() and 1 <= len(s) <= 6)


def _is_suspect_name(v):
    s = "" if v is None else str(v)
    if not s.strip():
        return True
    if s != s.strip():                      # 首尾空格
        return True
    if any(ch.isdigit() for ch in s):       # 姓名里带数字
        return True
    if "\u3000" in s or "\xa0" in s:        # 全角 / 不换行空格
        return True
    return False


def _tables_with_cols(con, wanted):
    """返回 {表名: [命中列名]}，跳过本工具的日志表。"""
    out = {}
    for (t,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        if t in ("sqlite_sequence", TRASH, FIXLOG):
            continue
        hit = [c for c in cols(con, t) if c in wanted]
        if hit:
            out[t] = hit
    return out


def collect_values(con):
    """返回 (班级取值统计, 姓名取值统计)：{值: {n, where}}。"""
    seen_klass, seen_name = {}, {}
    for cols_wanted, bucket in ((CLASS_COLS, seen_klass), (NAME_COLS, seen_name)):
        for t, cs in _tables_with_cols(con, cols_wanted).items():
            for c in cs:
                for v, n in con.execute(
                        'SELECT "%s", COUNT(*) FROM "%s" GROUP BY "%s"' % (c, t, c)):
                    key = "" if v is None else str(v)
                    bucket.setdefault(key, {"n": 0, "where": []})
                    bucket[key]["n"] += n
                    bucket[key]["where"].append("%s.%s" % (t, c))
    return seen_klass, seen_name


def scan_values(con):
    """列出所有班级 / 姓名的不同取值，标出疑似写错项（只读）。"""
    seen_klass, seen_name = collect_values(con)
    print("=== 班级取值（应为 1-6 位纯数字，其余标 [?]）===")
    if not seen_klass:
        print("  （无班级列）")
    for k in sorted(seen_klass):
        info = seen_klass[k]
        flag = " [?]写错" if _is_suspect_klass(k) else ""
        print("  %-12r %6d 条%s  来自: %s" % (
            k, info["n"], flag, ", ".join(info["where"][:6])))

    print("\n=== 姓名取值（标 [?] 的可疑：空/首尾空格/带数字/全角空格）===")
    if not seen_name:
        print("  （无姓名列）")
    suspect = [(k, v) for k, v in seen_name.items() if _is_suspect_name(k)]
    for k, info in sorted(suspect, key=lambda x: -x[1]["n"]):
        print("  %-16r %6d 条 [?]  来自: %s" % (
            k, info["n"], ", ".join(info["where"][:6])))
    print("\n  姓名共 %d 个不同取值，其中可疑 %d 个"
          % (len(seen_name), len(suspect)))
    print("\n下一步：菜单 3 修正（保住成绩），或菜单 9 删除（成绩一并删除，可撤回）。")


def ensure_fixlog(con):
    con.execute(
        'CREATE TABLE IF NOT EXISTS "%s" ('
        "id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, ref TEXT, "
        "col TEXT, old_value TEXT, new_value TEXT, created_at INTEGER, "
        "restored_at INTEGER)" % FIXLOG)


def load_mapping(map_file):
    """从 JSON 文件读入映射（命令行方式用）。"""
    p = Path(map_file).expanduser()
    if not p.exists():
        raise SystemExit("找不到映射文件：%s" % p)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise SystemExit("映射文件不是合法 JSON：%s" % e)


def do_fix(con, mapping, db_path, skip_backup=False):
    if not isinstance(mapping, dict) or not mapping:
        raise SystemExit("映射为空或格式不对，应形如 {\"klass\": {\"26班\": \"26\"}}")

    allowed = set(CLASS_COLS + NAME_COLS)
    bad = set(mapping) - allowed
    if bad:
        raise SystemExit("映射里的列名不认识：%s（只允许 %s）"
                         % (", ".join(sorted(bad)), ", ".join(allowed)))
    for col, pairs in mapping.items():
        if not isinstance(pairs, dict):
            raise SystemExit("映射[%s] 应是 {\"旧值\": \"新值\"} 对象" % col)
        for old, new in pairs.items():
            if col in CLASS_COLS and not str(new).isdigit():
                raise SystemExit("班级的新值必须是纯数字：%s -> %s" % (old, new))
            if str(old) == str(new):
                raise SystemExit("映射值没变化：%s -> %s" % (old, new))

    print("将按以下映射修正：")
    for col, pairs in mapping.items():
        for old, new in pairs.items():
            print("  %s: %r -> %r" % (col, old, new))
    if not skip_backup:
        backup(con, db_path)
    ensure_fixlog(con)
    now = int(time.time())
    changed = 0
    for col, pairs in mapping.items():
        for old, new in pairs.items():
            for t, cs in _tables_with_cols(con, (col,)).items():
                if col not in cs:
                    continue
                # 只改值精确相等的；id 存在时记 ref，否则记 rowid
                rows = con.execute(
                    'SELECT rowid, * FROM "%s" WHERE "%s"=?' % (t, col), (old,)).fetchall()
                if not rows:
                    continue
                full_cols = ["rowid"] + cols(con, t)
                for row in rows:
                    d = dict(zip(full_cols, row))
                    # 一律用 rowid 定位：不是所有表都有 id 列（如 attempts 主键是 attempt_id）
                    con.execute(
                        'INSERT INTO "%s"(source,ref,col,old_value,new_value,created_at) '
                        "VALUES(?,?,?,?,?,?)" % FIXLOG,
                        (t, str(d["rowid"]), col, str(old), str(new), now))
                    con.execute('UPDATE "%s" SET "%s"=? WHERE rowid=?' % (t, col),
                                (new, d["rowid"]))
                    changed += 1
                print("  %s.%s: 改 %d 行 (%r -> %r)" % (t, col, len(rows), old, new))
    con.commit()
    print("\n共修正 %d 行。撤回：python %s undo --yes"
          % (changed, Path(sys.argv[0]).name))


def do_undo(con, db_path):
    ensure_fixlog(con)
    rows = con.execute(
        'SELECT id,source,ref,col,old_value FROM "%s" '
        'WHERE coalesce(restored_at,0)=0 ORDER BY id DESC'
        % FIXLOG).fetchall()
    if not rows:
        print("没有可撤回的修正。")
        return
    backup(con, db_path)
    now = int(time.time())
    ok, fail = 0, []
    for lid, source, ref, col, old in rows:
        try:
            con.execute('UPDATE "%s" SET "%s"=? WHERE rowid=?' % (source, col),
                        (old, int(ref)))
            con.execute('UPDATE "%s" SET restored_at=? WHERE id=?' % FIXLOG,
                        (now, lid))
            ok += 1
        except Exception as e:
            fail.append((lid, source, ref, str(e)))
    con.commit()
    print("已撤回 %d 行修正。" % ok)
    for item in fail:
        print("  撤回失败：%s" % (item,))


def show_trash(con):
    print("=== clean 的删除（restore 可撤回）===")
    if not con.execute("SELECT name FROM sqlite_master WHERE name=?", (TRASH,)).fetchone():
        print("  空。")
    else:
        found = False
        for r in con.execute(
                'SELECT id,source,ref,flag_name,deleted_at,restored_at FROM "%s" ORDER BY id DESC LIMIT 50' % TRASH):
            found = True
            print("  #%s  %s.%s  删于 %s  %s" % (
                r[0], r[1], r[3] or r[2], fmt_time(r[4]),
                "已恢复" if r[5] else "可恢复"))
        if not found:
            print("  空。")
    print("\n=== fix 的修正（undo 可撤回）===")
    if not con.execute("SELECT name FROM sqlite_master WHERE name=?", (FIXLOG,)).fetchone():
        print("  空。")
        return
    found = False
    for r in con.execute(
            'SELECT id,source,ref,col,old_value,new_value,created_at,restored_at '
            'FROM "%s" ORDER BY id DESC LIMIT 50' % FIXLOG):
        found = True
        print("  #%s  %s.%s=%r -> %r  %s  %s" % (
            r[0], r[1], r[3], r[4], r[5], fmt_time(r[6]),
            "已撤回" if r[7] else "可撤回"))
    if not found:
        print("  空。")


def _ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        raise SystemExit("交互模式需要键盘输入；请用命令行方式运行。")


def _confirm(prompt):
    return _ask(prompt + "（输入 y / 是 确认，其它一律取消）：").strip().lower() in (
        "y", "yes", "是")


def interactive_fix_input():
    """交互式收集映射，不要求用户手写 JSON（姓名首尾空格是有意义的，不能 strip）。"""
    print("\n=== 修正写错的班级 / 姓名 ===")
    print("每行一条，格式：列名|旧值|新值")
    print("  列名：klass（班级）或 student（姓名）")
    print("  例：klass|26班|26")
    print("  例：student|张三 |张三     ← 注意：旧值里的空格要照原样输入，别删")
    print("输入完直接按回车（空行）结束。\n")
    mapping = {}
    while True:
        line = _ask("> ")
        if not line.strip():
            break
        parts = line.split("|")
        if len(parts) != 3:
            print("  格式不对，应为 列名|旧值|新值（用竖线 | 分隔）")
            continue
        col, old, new = parts[0].strip(), parts[1], parts[2]
        if col not in CLASS_COLS + NAME_COLS:
            print("  列名只能是 %s" % ", ".join(CLASS_COLS + NAME_COLS))
            continue
        if old == new:
            print("  新旧值一样，跳过")
            continue
        mapping.setdefault(col, {})[old] = new
        print("  已记录：%s  %r -> %r" % (col, old, new))
    return mapping


def interactive_clean_input():
    """交互式选择清理类别，返回逗号分隔的类别串。"""
    keys = list(TABLE_RULES)
    print("\n=== 选择要清理的类别 ===")
    print("  0  flag_history  使用痕迹（用过的班级候选、上次课堂状态、布局）")
    for i, k in enumerate(keys, 1):
        _t, _w, label, cautious = TABLE_RULES[k]
        print("  %d  %-20s %s%s" % (i, k, label, " [谨慎]" if cautious else ""))
    print("输入编号，逗号分隔（如 0,2）；ALL=全部；直接回车取消。")
    raw = _ask("\n> ").strip()
    if not raw:
        return None
    if raw.upper() == "ALL":
        return ",".join(["flag_history"] + list(TABLE_RULES))
    picked = []
    for x in raw.split(","):
        x = x.strip()
        if x == "0":
            picked.append("flag_history")
        elif x.isdigit() and 1 <= int(x) <= len(keys):
            picked.append(keys[int(x) - 1])
        elif x:
            print("  无效编号：%s" % x)
    return ",".join(picked) if picked else None


def interactive_drop_input(con):
    """交互式选要删除的班级/姓名值：ALL=全部可疑，或手工输入。"""
    seen_k, seen_n = collect_values(con)
    sk = sorted(k for k in seen_k if _is_suspect_klass(k))
    sn = sorted((k for k in seen_n if _is_suspect_name(k)),
                key=lambda x: -seen_n[x]["n"])
    print("\n=== 删除写错的班级 / 姓名记录（会连成绩一起删）===")
    print("检测到的可疑班级：%s" % (", ".join(repr(x) for x in sk) or "无"))
    print("检测到的可疑姓名：%s" % (
        ", ".join(repr(x) for x in sn[:30]) + (" ..." if len(sn) > 30 else "") or "无"))
    print("\n输入要删除的值，逗号分隔；ALL=全部可疑；直接回车=不删这一类。")
    print("（姓名里的空格要照原样输入，别删）")
    kr = _ask("\n要删的班级> ")
    nr = _ask("要删的姓名> ")

    def parse(raw, suspects, is_name):
        raw = raw.strip()
        if not raw:
            return []
        if raw.upper() == "ALL":
            return suspects
        if is_name:
            # 姓名按逗号切；前后空格是值本身，不 strip
            return [x for x in raw.split(",") if x]
        return [x.strip() for x in raw.split(",") if x.strip()]

    return parse(kr, sk, False), parse(nr, sn, True)


def interactive_menu(db_path):
    """无命令行参数时（IDLE 按 F5 / 双击）进入的交互菜单。"""
    print("=" * 62)
    print("教师机脏数据工具 —— 交互模式")
    print("（在 IDLE 里按 F5 运行即用，不用记命令，也不用手工建映射文件）")
    print("=" * 62)
    print("数据库：%s" % db_path)
    print("提醒：执行写操作前请先退出教师端。\n")

    while True:
        print("-" * 62)
        print("请选择操作：")
        print("  1  只读体检 —— 看空数据 / 演示数据有多少")
        print("  2  列出班级 / 姓名取值 —— 找出写错的项 [?]")
        print("  3  修正写错的班级 / 姓名 —— 不删成绩，可撤回 ★推荐")
        print("  4  撤回修正（undo）")
        print("  5  清理空数据 —— 空课堂 / 空归档 / 使用痕迹")
        print("  6  撤回清理（restore）")
        print("  7  查看隔离区")
        print("  8  更换数据库路径")
        print("  9  删除写错的班级/姓名（连成绩一起删，可撤回）⚠")
        print("  0  退出")
        choice = _ask("\n输入序号回车：").strip()

        try:
            if choice == "0":
                print("已退出。")
                return
            if choice == "8":
                new = _ask("新路径（ teacher.db 完整路径，直接回车取消）：\n> ").strip()
                if new:
                    p = Path(new).expanduser().strip('"')
                    if not p.exists():
                        print("  找不到该文件：%s" % p)
                    else:
                        db_path = p
                        print("  已切换：%s" % db_path)
                continue

            if choice in ("1", "2", "7"):
                con = connect(db_path, readonly=True)
                if choice == "1":
                    scan(con, db_path)
                elif choice == "2":
                    scan_values(con)
                else:
                    show_trash(con)
                continue

            if choice == "3":
                mapping = interactive_fix_input()
                if not mapping:
                    print("  没有输入任何映射，已取消。")
                    continue
                print("\n将修正：")
                for col, pairs in mapping.items():
                    for old, new in pairs.items():
                        print("  %s: %r -> %r" % (col, old, new))
                if not _confirm("确认执行修正？"):
                    print("  已取消。")
                    continue
                con = connect(db_path, readonly=False)
                do_fix(con, mapping, db_path)
                continue

            if choice == "4":
                if not _confirm("撤回全部修正（undo）？"):
                    print("  已取消。")
                    continue
                con = connect(db_path, readonly=False)
                do_undo(con, db_path)
                continue

            if choice == "5":
                only = interactive_clean_input()
                if not only:
                    print("  已取消。")
                    continue
                print("\n将清理：%s" % only)
                if not _confirm("确认执行清理？（会自动备份）"):
                    print("  已取消。")
                    continue
                con = connect(db_path, readonly=False)
                do_clean(con, only, db_path)
                continue

            if choice == "6":
                if not _confirm("撤回全部清理（restore）？"):
                    print("  已取消。")
                    continue
                con = connect(db_path, readonly=False)
                do_restore(con, db_path)
                continue

            if choice == "9":
                con = connect(db_path, readonly=True)
                kvals, nvals = interactive_drop_input(con)
                con.close()
                if not kvals and not nvals:
                    print("  没有输入要删的值，已取消。")
                    continue
                con = connect(db_path, readonly=True)
                targets = drop_preview(con, kvals, nvals)
                con.close()
                if not targets:
                    print("  没有匹配到任何记录，已取消。")
                    continue
                total = sum(g[3] for g in targets)
                scored = sum(g[4] for g in targets)
                print("\n=== 删除清单 ===")
                for t, col, val, n, sc in targets:
                    print("  %-22s %s=%r  %6d 条%s" % (
                        t, col, val, n, "（含 %d 条成绩）" % sc if sc else ""))
                print("\n合计 %d 行，其中 %d 行带成绩。"
                      % (total, scored))
                print("⚠️  删除后成绩消失；事后可用菜单 6 从隔离区恢复。")
                if _ask("确认请输入 DELETE（其它一律取消）：").strip() != "DELETE":
                    print("  已取消。")
                    continue
                con = connect(db_path, readonly=False)
                do_drop(con, kvals, nvals, db_path, quiet=True)
                continue

            print("  无效序号：%s" % choice)

        except SystemExit as e:
            print("  操作未完成：%s" % e)
        except Exception as e:
            print("  出错：%s" % e)


def main():
    ap = argparse.ArgumentParser(description="教师机脏数据体检 / 清理 / 恢复")
    ap.add_argument("action", nargs="?", default=None,
                    choices=("scan", "values", "clean", "fix", "undo", "restore", "trash"))
    ap.add_argument("--db", default=str(default_db()), help="teacher.db 路径")
    ap.add_argument("--only", default="", help="清理类别，逗号分隔；scan 时忽略")
    ap.add_argument("--map-file", default="", help="fix 用的映射 JSON 文件")
    ap.add_argument("--yes", action="store_true", help="确认执行写操作")
    ap.add_argument("--no-backup", action="store_true", help="跳过备份（不推荐）")
    args = ap.parse_args()
    db_path = Path(args.db).expanduser()
    if args.action is None:
        interactive_menu(db_path)
        return
    if args.action == "scan":
        con = connect(db_path, readonly=True)
        scan(con, db_path)
        return
    if args.action in ("trash", "values"):
        con = connect(db_path, readonly=True)
        if args.action == "trash":
            show_trash(con)
        else:
            scan_values(con)
        return
    if not args.yes:
        raise SystemExit("写操作需要显式确认：追加 --yes 参数（先跑 scan / values 看清清单）")
    con = connect(db_path, readonly=False)
    if args.action == "clean":
        do_clean(con, args.only, db_path, args.no_backup)
    elif args.action == "restore":
        do_restore(con, db_path)
    elif args.action == "fix":
        if not args.map_file:
            raise SystemExit("fix 需要 --map-file 映射文件（或直接在 IDLE 里按 F5 用交互菜单）")
        do_fix(con, load_mapping(args.map_file), db_path, args.no_backup)
    elif args.action == "undo":
        do_undo(con, db_path)


if __name__ == "__main__":
    main()

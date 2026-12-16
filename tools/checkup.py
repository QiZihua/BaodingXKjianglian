# -*- coding: utf-8 -*-
"""一键体检：出问题时先跑这个，别靠猜。

设计原则：
    · **只读**。数据库一律用 ``mode=ro`` 打开，不修数据、不加锁、不改配置。
    · **说人话**。每条结果都是「正常 / 要注意 / 有问题」+ 一句怎么办。
    · **能带走**。``--pack`` 打成一个 zip，发给我就能定位，不用你截图解释。

用法：
    .venv\\Scripts\\python.exe tools\\checkup.py                 # 自动判断教师机/学生机
    .venv\\Scripts\\python.exe tools\\checkup.py --pack          # 额外打包 zip 到桌面
    .venv\\Scripts\\python.exe tools\\checkup.py --pack --with-db # 连库副本一起打包（含姓名，慎用）

退出码：0 = 没发现问题；1 = 有「有问题」级别；2 = 有「要注意」级别。
"""
import argparse
import datetime as _dt
import glob
import json
import os
import platform
import socket
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK, WARN, BAD = "正常", "要注意", "有问题"
_rows = []          # (级别, 检查项, 结论, 建议)


def add(level, item, text, hint=""):
    _rows.append((level, item, text, hint))


def _ro(path):
    """只读打开，绝不修改现场。"""
    p = str(path).replace("\\", "/")
    return sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=3)


def _ver():
    try:
        from src import version
        v = getattr(version, "VERSION", "?")
    except Exception:
        v = "?"
    tv = "?"
    try:
        from src.teacher import version as tver
        tv = getattr(tver, "TEACHER_VERSION", "?")
    except Exception:
        pass
    return v, tv


def _user_dirs():
    base = os.environ.get("LOCALAPPDATA") or ""
    return {"teacher": Path(base) / "XKTeacher" if base else None,
            "student": Path(base) / "XKPractice" if base else None}


def _which_mode():
    d = _user_dirs()
    t, s = d["teacher"], d["student"]
    if t and (t / "teacher.db").exists():
        return "teacher"
    if s and s.exists():
        return "student"
    return "unknown"


def _port_open(host, port, timeout=1.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


# --------------------------------------------------------------------- 教师机
def check_teacher(udir: Path):
    db = udir / "teacher.db"
    add(OK, "数据目录", str(udir))
    size = db.stat().st_size / 1024 / 1024 if db.exists() else 0
    add(OK if db.exists() else BAD, "成绩库",
        "%.2f MB" % size if db.exists() else "找不到 teacher.db",
        "" if db.exists() else "先启动一次教师端，让它建库")

    # 端口：19100 是学生上报口，必须在本机监听
    cfgp = udir / "teacher.json"
    port = 19100
    if cfgp.exists():
        try:
            port = int(json.loads(cfgp.read_text("utf-8")).get("port") or 19100)
        except Exception:
            pass
    if _port_open("127.0.0.1", port):
        add(OK, "上报端口 %d" % port, "已监听")
    else:
        add(WARN, "上报端口 %d" % port, "没在监听",
            "教师端没开，或被别的程序占了端口；学生端会显示连不上")

    if not db.exists():
        return

    con = _ro(db)
    try:
        tabs = [r[0] for r in con.execute(
            "select name from sqlite_master where type='table'")]
        add(OK if len(tabs) >= 25 else WARN, "表结构", "%d 张表" % len(tabs),
            "" if len(tabs) >= 25 else "库可能是旧版本，升级到最新版会自动补表")

        q = con.execute("pragma quick_check").fetchone()
        add(OK if q and q[0] == "ok" else BAD, "库完整性", q[0] if q else "无返回",
            "" if q and q[0] == "ok" else "库文件可能损坏，先把 teacher.db 复制一份留底")

        def cnt(t):
            try:
                return con.execute("select count(*) from %s" % t).fetchone()[0]
            except Exception:
                return None

        stu = cnt("roster") or cnt("students")
        rep = cnt("reports")
        add(OK if stu else WARN, "名单 / 成绩", "名单 %s 人、成绩 %s 条" % (stu, rep),
            "" if stu else "还没导入名单，学生上报会认不出人")

        # ---------------- 宠物经济一致性（这是最近出问题最多的地方）
        if "pet_wallet" in tabs:
            neg = con.execute(
                "select count(*) from pet_wallet where points<0 or shards<0 or eggs<0"
            ).fetchone()[0]
            add(OK if neg == 0 else BAD, "钱包负数",
                "%d 条" % neg,
                "" if neg == 0 else "有学生的星/碎片被扣成负数，说明某次扣费没校验，请把库发我")

            # 装备的宠物必须真的拥有
            bad_eq = con.execute("""
                select count(*) from pet_wallet w
                 where coalesce(w.equipped_pet_id,'')<>''
                   and not exists (select 1 from pet_owned o
                                    where o.klass=w.klass and o.student=w.student
                                      and o.pet_id=w.equipped_pet_id)
            """).fetchone()[0]
            add(OK if bad_eq == 0 else BAD, "装备越权",
                "%d 人装备了没有的宠物" % bad_eq,
                "" if bad_eq == 0 else "出阵宠物丢失，学生界面会显示异常")

            # 图鉴 id 必须存在于 CATALOG
            try:
                from src import pet_catalog
                ids = {str(p.get("petId") or p.get("id")) for p in pet_catalog.CATALOG}
                owned = con.execute("select distinct pet_id from pet_owned").fetchall()
                unknown = [r[0] for r in owned if str(r[0]) not in ids]
                add(OK if not unknown else WARN, "图鉴对账",
                    "已拥有 %d 种" % len(owned) if not unknown
                    else "%d 个宠物 id 不在图鉴里：%s" % (len(unknown), unknown[:5]),
                    "" if not unknown else "可能是旧版留下的宠物，升级后会被忽略")
            except Exception as e:                       # noqa: BLE001
                add(WARN, "图鉴对账", "跳过（%s）" % e)

        if "pet_ledger" in tabs:
            dup = con.execute("""
                select count(*) from (
                  select ref_id from pet_ledger
                   where coalesce(ref_id,'')<>''
                   group by ref_id having count(*)>1)
            """).fetchone()[0]
            add(OK if dup == 0 else BAD, "流水去重",
                "重复单号 %d 个" % dup,
                "" if dup == 0 else "同一笔操作被记了两次，学生奖励会翻倍或多扣")

            n = con.execute("select count(*) from pet_ledger").fetchone()[0]
            add(OK, "积分流水", "%d 条" % n)

        if "shop_purchase" in tabs:
            cols = [r[1] for r in con.execute("pragma table_info(shop_purchase)")]
            # 5.8.5 起才有 paid 列；没有说明这台机器还没升级
            if "paid" not in cols:
                add(WARN, "兑换券表", "缺 paid 列（旧库）",
                    "升级到 5.8.5 以上会自动补；升级前兑换的券可能对不上账")
            stale = con.execute("""
                select count(*) from shop_purchase
                 where coalesce(used,0)=0
                   and created_at < strftime('%s','now')-86400
            """).fetchone()[0] if "used" in cols else 0
            add(OK if stale == 0 else WARN, "未兑现的券",
                "%d 张超过 24 小时没用" % stale,
                "" if stale == 0 else "学生说'兑换了没反应'，先查这些券")

        # ---------------- 最近有没有异常
        if "pet_config_log" in tabs:
            n = con.execute("select count(*) from pet_config_log").fetchone()[0]
            add(OK, "配置改动记录", "%d 条" % n)
    finally:
        con.close()


# --------------------------------------------------------------------- 学生机
def check_student(udir: Path):
    add(OK, "数据目录", str(udir))
    rec = udir / "records.db"
    add(OK if rec.exists() else WARN, "本地记录库",
        "%.2f MB" % (rec.stat().st_size / 1024 / 1024) if rec.exists() else "还没建库",
        "" if rec.exists() else "做一套题后会自动生成")

    # 教师机地址：monitor.json 里写死或用广播发现
    mon = udir / "monitor.json"
    host = ""
    if mon.exists():
        try:
            obj = json.loads(mon.read_text("utf-8"))
            host = str(obj.get("host") or "")
        except Exception:
            pass
    if host:
        ok = _port_open(host, 19100)
        add(OK if ok else WARN, "教师机 %s" % host,
            "19100 能连上" if ok else "19100 连不上",
            "" if ok else "老师机没开、IP 变了，或不在同一个网段")
    else:
        add(WARN, "教师机地址", "未配置（走广播发现）",
            "如果一直显示未连接，让老师在教师端把本机地址填进学生端")

    if rec.exists():
        con = _ro(rec)
        try:
            q = con.execute("pragma quick_check").fetchone()
            add(OK if q and q[0] == "ok" else BAD, "本地库完整性",
                q[0] if q else "无返回")
        except Exception as e:                          # noqa: BLE001
            add(WARN, "本地库完整性", "读不出来：%s" % e)
        finally:
            con.close()


# --------------------------------------------------------------------- 公共
def check_env():
    try:
        v, tv = _ver()
        add(OK, "程序版本", "学生端 %s / 教师端 %s" % (v, tv))
    except Exception as e:                              # noqa: BLE001
        add(WARN, "程序版本", "读不出来：%s" % e)
    add(OK, "系统", "%s / Python %s" % (platform.platform(), platform.python_version()))

    # 冻结版 sidecar 是否存在、版本对不对（体检 exe 自带精简环境，跳过）
    if getattr(sys, "frozen", False):
        add(OK, "运行形态", "自带运行库的体检 exe（不检查 sidecar）")
        return
    bins = list(ROOT.glob("desktop/src-tauri/binaries/xk-core*.exe"))
    if bins:
        add(OK, "内核文件", "、".join("%s %.1f MB" % (b.name, b.stat().st_size / 1024 / 1024)
                                     for b in bins))
    else:
        add(WARN, "内核文件", "当前目录找不到 sidecar",
            "如果你是在源码目录跑的体检，这条可以忽略")


def report_text(mode):
    lines = ["信考讲练 · 一键体检", "=" * 34,
             "时间：%s" % _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             "模式：%s" % {"teacher": "教师机", "student": "学生机",
                          "unknown": "未识别（没找到已安装的数据目录）"}[mode], ""]
    for lv, item, text, hint in _rows:
        lines.append("[%s] %-12s %s" % (lv, item, text))
        if hint:
            lines.append("        → %s" % hint)
    bad = sum(1 for r in _rows if r[0] == BAD)
    warn = sum(1 for r in _rows if r[0] == WARN)
    lines += ["", "-" * 34,
              "结论：%d 个问题、%d 个要注意、%d 项正常"
              % (bad, warn, len(_rows) - bad - warn)]
    if bad:
        lines.append("建议：先把数据目录整个复制一份留底，再把这份报告发给我。")
    elif warn:
        lines.append("建议：可以正常用，但上面带「要注意」的项留意一下。")
    else:
        lines.append("建议：一切正常，放心上课。")
    return "\n".join(lines), bad, warn


def _fix_console():
    """Windows 控制台默认 GBK，中文会乱码；把输出切成 UTF-8。"""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in ("stdout", "stderr"):
        try:
            getattr(sys, stream).reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    _fix_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["auto", "teacher", "student"], default="auto")
    ap.add_argument("--pack", action="store_true", help="打成 zip 放到桌面")
    ap.add_argument("--with-db", action="store_true", help="zip 里附带数据库副本（含姓名）")
    a = ap.parse_args()

    mode = a.mode if a.mode != "auto" else _which_mode()
    dirs = _user_dirs()
    check_env()
    if mode == "teacher":
        check_teacher(dirs["teacher"])
    elif mode == "student":
        check_student(dirs["student"])
    else:
        add(WARN, "模式识别", "没找到 XKTeacher / XKPractice 数据目录",
            "确认这台机器装过本程序，或用 --mode teacher|student 指定")

    text, bad, warn = report_text(mode)
    print(text)

    out_dir = Path(os.environ.get("USERPROFILE") or str(ROOT)) / "Desktop"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    txt = out_dir / ("体检报告-%s.txt" % stamp)
    txt.write_text(text, encoding="utf-8-sig")
    print("\n报告已保存：%s" % txt)

    if a.pack:
        zp = out_dir / ("体检包-%s.zip" % stamp)
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(txt, txt.name)
            for name in ("teacher.json", "monitor.json", "vdrive.json", "auth.key"):
                for m in ("teacher", "student"):
                    f = dirs[m] / name if dirs[m] else None
                    if f and f.exists() and name != "auth.key":
                        z.write(f, "%s-%s" % (m, name))
            if a.with_db:
                for m in ("teacher", "student"):
                    db = dirs[m] / ("teacher.db" if m == "teacher" else "records.db") if dirs[m] else None
                    if db and db.exists():
                        z.write(db, "%s-%s" % (m, db.name))
        print("已打包：%s" % zp)

    sys.exit(0 if bad == 0 and warn == 0 else (1 if bad else 2))


if __name__ == "__main__":
    main()
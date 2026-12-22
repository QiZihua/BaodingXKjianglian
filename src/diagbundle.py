# -*- coding: utf-8 -*-
"""运行诊断包（6.1）：把散在各处的现场信息打成一个 zip。

为什么不让老师自己去拷 kernel.log：
  · 日志有三个来源 —— 内核 kernel.log、外壳 %TEMP%\\xk-shell.log，
    还有一份「内核根本没起来时」只剩外壳日志的情况；
  · 光看日志看不出题库版本、端口占用、Office 位数，而这三样恰恰
    是「判分失败」「学生连不上」最常见的成因；
  · 外校老师不知道该发什么、发给谁，一句「把日志发我」往往换来一张截图。

包里装什么（全部是文本，不含数据库）：
  0-摘要.txt      日志里的 WARN / ERROR，**按错误签名去重**后按次数倒序，附一段栈
  1-环境.txt      版本、系统、Office、路径
  2-状态.txt      题库、端口、成绩库健康、网络
  3-内核日志.txt  当前 kernel.log（7.0.1 起不再带 .1 那份历史归档）
  4-外壳日志.txt  xk-shell.log
  5-怎么用.txt    这份是什么、里面没有什么、发给谁

★ 硬边界：不含 teacher.db / records.db，不含名单、成绩、学生作答文件。
  日志里可能出现个别学生姓名，属于排查必需，在 5-怎么用.txt 里写明。
"""
import platform
import re
import socket
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from . import support

# 日志里算「值得看」的行。
# ★ 不能只写 ERROR：uvicorn 的日志器名字就叫 uvicorn.error，
#   一条 INFO uvicorn.error 会被误当成错误，878 行「命中」里有 877 行是噪音。
_HOT = re.compile(
    r"(Traceback|\bERROR\b|\bCRITICAL\b|\bWARN(?:ING)?\b|错误|失败|异常|超时|拒绝|警告)")
_INFO = re.compile(r"\bINFO\b|\bDEBUG\b")
# 一条**日志行**自带的时间戳（`14:04:06` 或 `2026-12-21 14:04:06`）。
# 用来区分「新的一条日志」和「上一条的栈帧」—— 栈帧没有时间戳。
_TS_IN_LINE = re.compile(r"\d{2}:\d{2}:\d{2}")
# 纯栈帧行：不是"一条错误"，不能单独成一个签名（否则 Traceback 会排第一）。
_STACK_NOISE = re.compile(
    r"Traceback \(most recent call last\)|Exception Group Traceback|"
    r"^\[core\]\s*[|+]|^\[core\]\s*\^|During handling of the above|"
    r"The above exception was the direct cause|^\[core\]\s+File \"|^File \"")


def _safe(fn, default="—"):
    """每一项采集都独立兜底：某个模块坏了不能让整份包导不出来。"""
    try:
        v = fn()
        return v if v not in (None, "") else default
    except Exception as e:  # noqa: BLE001
        return "%s: %s" % (type(e).__name__, e)


def _user_dir() -> Path:
    from . import config
    return Path(config.user_dir())


def _kernel_logs() -> list[Path]:
    """只带**当前**的 kernel.log。

    ★ 7.0.1：以前连 ``kernel.log.1`` 一起打，于是一份 800KB 的包里 8600 行
      是十二天前那场 ``database is locked``（已经查清、已经修掉），
      真正的现场被淹在下面 —— 诊断包的体积和注意力都花在历史事故上。
    """
    p = _user_dir() / "kernel.log"
    return [p] if p.exists() else []


def _shell_log() -> Path | None:
    p = Path(tempfile.gettempdir()) / "xk-shell.log"
    return p if p.exists() else None


def _port_open(port: int, host="127.0.0.1") -> str:
    s = socket.socket()
    s.settimeout(0.35)
    try:
        s.connect((host, int(port)))
        return "已监听"
    except Exception:  # noqa: BLE001
        return "未监听"
    finally:
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass


def _app_name(role: str) -> str:
    """程序名按角色取，教师端不能被写成"信考讲练学生端"。"""
    try:
        if role == "teacher":
            from src.teacher import version as tversion
            return tversion.teacher_info().get("app") or ""
        from src import version as sversion
        return sversion.version_info().get("app") or ""
    except Exception:  # noqa: BLE001
        return ""


def collect(role: str) -> dict:
    """采集两段文本：环境 + 状态。role: teacher / student / offline。"""
    from src import version

    info = _safe(version.version_info, {})
    if not isinstance(info, dict):
        info = {}

    grade = "教师端" if role == "teacher" else ("离线版" if role == "offline" else "学生端")

    env = []
    env.append("角色：%s" % grade)
    env.append("产品版本：%s" % _safe(lambda: version.VERSION))
    env.append("内核版本：%s" % _safe(lambda: info.get("version")))
    # ★ 7.0.1：以前取 version_info()["app"]，学生端文案是"信考讲练学生端"，
    #   教师包的环境页于是写着「程序：信考讲练学生端」，看着像装错了软件。
    env.append("程序：%s" % _safe(lambda: _app_name(role)))
    env.append("系统：%s" % platform.platform())
    env.append("Python：%s" % sys.version.split()[0])
    env.append("Office：%s" % _safe(lambda: info.get("office")))
    env.append("数据目录：%s" % _safe(lambda: str(_user_dir())))
    env.append("外壳日志：%s" % _safe(lambda: str(_shell_log() or "（无）")))
    env.append("导出时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))

    st = []
    try:
        from core import state as kstate
        S = kstate.STATE
        st.append("题库状态：%s" % _safe(lambda: S.bank_status))
        st.append("题库名称：%s" % _safe(lambda: S.bank_name))
        st.append("题目总数：%s" % _safe(lambda: S.bank_total))
        st.append("题库路径：%s" % _safe(lambda: S.bank_path))
        st.append("题库说明：%s" % _safe(lambda: S.bank_message))
        st.append("加载耗时：%s ms" % _safe(lambda: S.bank_load_ms))
        st.append("启动耗时：%s ms" % _safe(lambda: S.boot_ms))
        st.append("开始时间：%s" % _safe(lambda: S.started_at))
    except Exception as e:  # noqa: BLE001
        st.append("内核状态：读取失败 %s: %s" % (type(e).__name__, e))

    # ★ 7.0 起没有内容分发：这两行以前恒为「（未取到）」/「未监听」，
    #   留在包里只会让人以为"内容服务挂了"。
    if role == "teacher":
        st.append("成绩服务 19100：%s" % _port_open(19100))

        def _db():
            from src.teacher import db as tdb
            h = tdb.shared_health()
            return ", ".join("%s=%s" % (k, v) for k, v in (h or {}).items())
        st.append("成绩库：%s" % _safe(_db))

        def _net():
            from core.routers.teacher import server_state
            s = server_state()
            s.pop("ips", None)
            return ", ".join("%s=%s" % (k, v) for k, v in (s or {}).items())
        st.append("课堂服务：%s" % _safe(_net))

        def _cls():
            from src.teacher import db as tdb
            return tdb.shared().data_inventory().get("totalRows")
        st.append("成绩库总行数：%s" % _safe(_cls))
    else:
        st.append("内容同步：%s" % _safe(_sync_state))

    return {"env": env, "state": st}


def _sync_state() -> str:
    """7.0 起没有内容同步，保留键位只为老包的格式兼容。"""
    return "无（题库随安装包自带）"


def _read_text(p: Path, limit: int = 400 * 1024) -> str:
    """读日志文本。

    ★ 外壳日志是 Rust 端直接 write 的，中文按系统 ANSI（GBK）落盘；
      内核日志是 Python utf-8。一份包里有两种编码，统一按「先 utf-8 后
      GBK」解 —— 否则外壳日志里的中文报错会变成一串 。
    """
    try:
        raw = p.read_bytes()
    except Exception as e:  # noqa: BLE001
        return "（读取失败：%s: %s）" % (type(e).__name__, e)
    text = None
    for enc in ("utf-8", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        # 一份文件里混着两种编码（Rust 写的是 utf-8，被重定向进来的
        # Python stderr 是 GBK），整体解不动就逐行解，逐行能救回大部分。
        out = []
        for ln in raw.splitlines():
            for enc in ("utf-8", "gbk"):
                try:
                    out.append(ln.decode(enc))
                    break
                except UnicodeDecodeError:
                    continue
            else:
                out.append(ln.decode("utf-8", "replace"))
        text = "\n".join(out)
    if len(text) > limit:
        text = text[-limit:]
    return text


def _stack_after(lines: list[str], i: int) -> list[str]:
    """报错行之后的栈，**只留读得懂的几行**。

    原始栈十几行里大半是 starlette / anyio 的中间件骨架，真正有用的是
    ① 落到 `core\\` / `src\\` 的那几帧（哪一行代码）；② 最后那行异常类型与消息
    （`ValidationError: 1 validation error for AssignStateData` 这种）。
    所以：先收 60 行原始栈，再只保留「本项目帧（最多 4 条）+ 最后一条带类型的异常行」。
    """
    raw = []
    for nxt in lines[i + 1:i + 61]:
        t = nxt.strip()
        if not t:
            break
        # 两种日志的前缀不同：外壳是 `[core]   File …`（不带时间戳），
        # 内核是 `  File …`。判据是「以 [core] 开头但不带时间戳」。
        cont = (
            (t.startswith("[core]") and not _TS_IN_LINE.search(t))
            or t.startswith("File ")
            or t.startswith("Traceback")
            or t.startswith("Exception Group")
            or t.startswith("During handling")
            or t.startswith("The above exception")
            or t.startswith("at ")
        )
        if not cont:
            break
        raw.append(t[:200])
    if not raw:
        return []
    bare = [re.sub(r"^\[core\]\s*[|+ ]*\s*", "", t) for t in raw]
    mine = [b for b in bare
            if "core\\" in b or "src\\" in b or "core/" in b or "src/" in b]
    seen, uniq = set(), []
    for b in mine:                    # 嵌套 traceback 会把同一帧重复两遍
        if b not in seen:
            seen.add(b)
            uniq.append(b)
    mine = uniq[:4]
    tail = ""
    for b in reversed(bare):
        if re.search(r"(Error|Exception|Group)\b.*:", b) and "File \"" not in b:
            tail = b
            break
    out = mine + ([tail] if tail else [])
    return out or bare[-2:]


def _digest() -> str:
    """把 WARN/ERROR 按「错误签名」聚合成一张清单。

    ★ 7.0.1：以前是「命中 301 行，取最近 200 行」—— 现场一个每 5 秒复发的
      500（`GET /api/assign`）就能把 200 行配额吃满，200 行长得一模一样，
      真正的其他错误被挤掉，等于没摘要。
    现在：先去重（同一条错误只算一次，记次数与首次/末次时间），按次数倒序；
    再给出现次数最多的那条附**一段完整栈**（栈帧里才有文件名与行号）。
    """
    sigs = {}          # 签名 -> {"n", "first", "last", "src", "hint", "block"}
    order = []
    for p in _kernel_logs() + ([_shell_log()] if _shell_log() else []):
        lines = _read_text(p).splitlines()
        for i, ln in enumerate(lines):
            if not _HOT.search(ln) or _INFO.search(ln):
                continue
            s = ln.strip()
            if not s:
                continue
            # 栈帧不能自己算一条"错误"：`Traceback (most recent call last):`
            # 本身没有信息，去重后还会排到第一名，把真正的错误挤下去。
            if _STACK_NOISE.search(s):
                continue
            sig = _signature(s)
            if sig not in sigs:
                block = _stack_after(lines, i)
                sigs[sig] = {"n": 0, "first": s[:160], "last": "", "src": p.name,
                             "hint": s[:160], "block": block}
                order.append(sig)
            rec = sigs[sig]
            rec["n"] += 1
            rec["last"] = s[:160]
    if not sigs:
        return "日志里没有 WARN / ERROR 记录。\n"
    total = sum(v["n"] for v in sigs.values())
    rows = sorted(order, key=lambda k: -sigs[k]["n"])
    out = ["日志里共 %d 行 WARN/ERROR，去重后 %d 类。按出现次数倒序：\n"
           % (total, len(rows))]
    for sig in rows:
        v = sigs[sig]
        out.append("· ×%d  [%s] %s" % (v["n"], v["src"], v["hint"]))
        if v["last"] and v["last"] != v["first"]:
            out.append("        最后一次：%s" % v["last"])
        if v["block"]:
            out.append("        栈：")
            out.extend("          " + b for b in v["block"])
    out.append("\n提示：×N 表示同一条错误复发了 N 次（每 5 秒一次通常是前端轮询）。")
    return "\n".join(out) + "\n"


def _signature(line: str) -> str:
    """把一行报错压成"签名"：去掉时间、PID、IP、题号、浮点数等易变部分。"""
    s = line
    s = re.sub(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?", "<ts>", s)
    s = re.sub(r"\b\d{1,2}:\d{2}:\d{2}\b", "<time>", s)
    s = re.sub(r"\b\d+\.\d+\b", "<f>", s)
    s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", s)
    s = re.sub(r"\b(?:pid|PID)[=: ]?\d+", "pid=<n>", s)
    s = re.sub(r"\b\d{4,}\b", "<n>", s)
    return s[:200]


def _howto(role: str) -> str:
    who = "教师端" if role == "teacher" else ("离线版" if role == "offline" else "学生端")
    return (
        "这份是什么\n"
        "----------\n"
        "%s的运行诊断包，由软件自己生成，用于排查故障。\n\n"
        "怎么看\n"
        "------\n"
        "先看 0-摘要.txt：里面是日志里的报错，**按同一条错误合并计数**，\n"
        "次数最多、重复最频的那条通常就是主因（附了一段栈，里面有文件名和行号）。\n"
        "如果 0-摘要.txt 是空的，说明日志里没记到错误，问题多半在环境（看 1-环境.txt 的 Office 版本位数）\n"
        "或网络（看 2-状态.txt 的端口与连接）。\n\n"
        "里面没有什么\n"
        "------------\n"
        "· 不含名单、成绩、学生作答文件；\n"
        "· 不含数据库文件（teacher.db / records.db）；\n"
        "· 日志里可能出现个别学生姓名（例如「31班 张三 上报失败」），\n"
        "  这是排查必需的定位信息，发给他人前请自行判断。\n\n"
        "发给谁\n"
        "------\n"
        "把整个 zip 发到：%s\n"
        % (who, support.DEV_EMAIL)
    )


def export(role: str, target_dir: str) -> dict:
    """生成 zip 到 target_dir，返回 {path, size, files}。"""
    d = Path(target_dir)
    if not d.exists() or not d.is_dir():
        raise ValueError("保存位置不存在")
    stamp = time.strftime("%Y-%m-%d-%H-%M")
    who = {"teacher": "教师端", "offline": "离线版"}.get(role, "学生端")
    name = "信考讲练-%s-诊断-%s.zip" % (who, stamp)
    target = d / name

    # 同名文件（同一分钟内连点两次）加序号，不覆盖上一份
    n = 2
    while target.exists():
        target = d / ("信考讲练-%s-诊断-%s(%d).zip" % (who, stamp, n))
        n += 1

    got = collect(role)
    files = []
    with zipfile.ZipFile(str(target), "w", zipfile.ZIP_DEFLATED) as z:
        def put(fname, text):
            z.writestr(fname, text)
            files.append(fname)

        put("0-摘要.txt", _digest())
        put("1-环境.txt", "\n".join(got["env"]) + "\n")
        put("2-状态.txt", "\n".join(got["state"]) + "\n")

        kparts = []
        for p in _kernel_logs():
            kparts.append("===== %s =====\n%s" % (p.name, _read_text(p)))
        put("3-内核日志.txt",
            "\n\n".join(kparts) if kparts else "（没有内核日志）\n")

        sp = _shell_log()
        put("4-外壳日志.txt", _read_text(sp) if sp else "（没有外壳日志）\n")
        put("5-怎么用.txt", _howto(role))

    return {"path": str(target), "size": target.stat().st_size,
            "files": files, "name": name}

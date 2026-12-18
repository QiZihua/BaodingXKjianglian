# -*- coding: utf-8 -*-
"""运行诊断包（6.1）：把散在各处的现场信息打成一个 zip。

为什么不让老师自己去拷 kernel.log：
  · 日志有三个来源 —— 内核 kernel.log、外壳 %TEMP%\\xk-shell.log，
    还有一份「内核根本没起来时」只剩外壳日志的情况；
  · 光看日志看不出题库版本、端口占用、Office 位数，而这三样恰恰
    是「判分失败」「学生连不上」最常见的成因；
  · 外校老师不知道该发什么、发给谁，一句「把日志发我」往往换来一张截图。

包里装什么（全部是文本，不含数据库）：
  0-摘要.txt      从日志里抽出来的 WARN / ERROR 行，对方先看这个
  1-环境.txt      版本、系统、Office、路径
  2-状态.txt      题库、内容版本、端口、成绩库健康、网络
  3-内核日志.txt  kernel.log + kernel.log.1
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
    d = _user_dir()
    return [p for p in (d / "kernel.log", d / "kernel.log.1") if p.exists()]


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


def _content_label_now() -> str:
    """本机这份题库的版本名。两端取法不同，取不到就空串。"""
    try:
        from core import state as kstate
        svc = getattr(kstate.STATE, "content_service", None)
        if svc is not None:
            lab = str(svc.info().get("label") or "")
            if lab:
                return lab
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import content_sync
        return content_sync.local_label()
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
    env.append("程序：%s" % _safe(lambda: info.get("app")))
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

    st.append("内容版本：%s" % _safe(lambda: _content_label_now() or "（未取到）"))

    if role == "teacher":
        st.append("成绩服务 19100：%s" % _port_open(19100))
        st.append("内容分发 19101：%s" % _port_open(19101))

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
    try:
        from . import content_sync
        s = content_sync.status()
        if isinstance(s, dict):
            return ", ".join("%s=%s" % (k, v) for k, v in s.items())
        return str(s)
    except Exception as e:  # noqa: BLE001
        return "读取失败 %s: %s" % (type(e).__name__, e)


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


def _digest() -> str:
    """从两份日志里抽 WARN/ERROR 行，最多 200 行。"""
    lines = []
    for p in _kernel_logs() + ([_shell_log()] if _shell_log() else []):
        for ln in _read_text(p).splitlines():
            if not _HOT.search(ln) or _INFO.search(ln):
                continue
            lines.append("[%s] %s" % (p.name, ln.strip()[:300]))
    if not lines:
        return "日志里没有 WARN / ERROR 记录。\n"
    tail = lines[-200:]
    head = ("共命中 %d 行，下面是最近 %d 行。\n"
            "如果第一行就是启动失败，基本可以定位在「内核没起来」。\n\n"
            % (len(lines), len(tail)))
    return head + "\n".join(tail) + "\n"


def _howto(role: str) -> str:
    who = "教师端" if role == "teacher" else ("离线版" if role == "offline" else "学生端")
    return (
        "这份是什么\n"
        "----------\n"
        "%s的运行诊断包，由软件自己生成，用于排查故障。\n\n"
        "怎么看\n"
        "------\n"
        "先看 0-摘要.txt：里面是从日志里抽出来的报错行。\n"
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

# -*- coding: utf-8 -*-
"""轻量文件日志（2026-11-12 加固）。

Tauri 壳的 release 是 GUI 子系统，stdout / stderr 没人接收 —— 原来那些
``print`` / ``traceback.print_exc`` 在机房现场等于没写。成绩上报链路上的
关键异常必须落盘，否则「两端都显示在线、成绩却没到」完全无从查起。

输出到用户数据目录的 ``kernel.log``（教师端 XKTeacher / 学生端 XKPractice），
超过 512KB 轮转成 ``kernel.log.1``，避免长期占磁盘。
"""
import threading
import time

_LOCK = threading.Lock()
_MAX_BYTES = 512 * 1024


def log_path():
    try:
        from . import config
        return config.user_dir() / "kernel.log"
    except Exception:
        import tempfile
        from pathlib import Path
        return Path(tempfile.gettempdir()) / "xk_kernel.log"


def log(tag, msg=""):
    """写一行日志；任何异常都静默吞掉（日志绝不能影响业务）。"""
    try:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > _MAX_BYTES:
            try:
                p.replace(p.with_suffix(".log.1"))
            except Exception:
                pass
        line = "%s [%s] %s\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), tag, str(msg)[:800])
        with _LOCK:
            with open(p, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass

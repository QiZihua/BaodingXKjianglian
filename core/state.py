# -*- coding: utf-8 -*-
"""内核运行时状态（进程内单例）。

只在启动时写一次，请求里只读 —— 不引入锁，也不需要锁。
"""
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

# ★ 2026-11-13：产品版本与内核 API 版本拆成两条线。
#   · XK_API_VERSION  = 内核 API 契约版本（恒 5.2.0 系，由 build.rs 从
#     package.json 注入），供 /health.api_version、XKREADY.api 使用；
#   · XK_APP_VERSION  = 产品显示版本（双端 5.2.0 / 离线版 1.1.2），只管界面。
#   离线版若把 API 版本也改成 1.0.0，未来任何版本门控都会把它误判成旧内核。
#   单独跑内核（python -m core.main）时两个变量都没有，用同一个兜底值。
def _default_api_version():
    """冻结内核读不到构建期 env 时，从版本单一真源取真实版本号。

    旧兜底常量 5.2.0 让安装包文件名/NSIS 元数据已经是新版本，
    「关于」页和 /health 却仍显示 5.2.0，用户以为版本没更新。
    """
    try:
        from src.version import VERSION
        return str(VERSION)
    except Exception:
        return "5.2.0"


API_VERSION = (os.environ.get("XK_API_VERSION")
               or os.environ.get("XK_APP_VERSION")
               or _default_api_version())


@dataclass
class KernelState:
    mode: str = "student"
    # 离线版（--offline）：不启动教师机发现/教室呼叫轮询、不上报成绩、
    # 成绩库落到独立的 XKPracticeOffline 目录。
    offline: bool = False
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # 题库
    bank_loaded: bool = False
    bank_status: str = "empty"      # ok / empty / error
    bank_message: str = ""
    bank_name: str = ""
    bank_path: str = ""
    bank_total: int = 0
    bank_stats: dict = field(default_factory=dict)
    bank_load_ms: int = 0
    # ★ 5.10：内容同步句柄。学生端是 ContentSync（开机整包拉题库），
    #   教师端是 ContentService（把题库发给学生）。两者都为 None 时
    #   表示这个模式不参与同步（讲题 / 离线版）。
    content_sync: object = None
    content_service: object = None
    # ★ 6.4.1：学生端程序自更新（向教师端问更新包）。仅学生模式有值。
    app_update: object = None
    # 启动耗时（供 /health 观察）
    boot_ms: int = 0
    _t0: float = field(default_factory=time.time)

    @property
    def kernel_version(self) -> str:
        from src import version
        return version.VERSION


STATE = KernelState()


def load_bank() -> None:
    """启动时加载题库（同步，实测 0.2s 内）。

    ★ 失败不能拖垮进程：题库坏了也要能把「为什么坏」通过 /health 告诉前端，
      否则界面只会白屏。3.x 的 autoload 返回 (status, message, stats)，
      这里原样保留。
    """
    t0 = time.time()
    from src import bank, config

    try:
        status, message, _stats = bank.autoload()
        counts = bank.stats()
        b = config.current_bank()
        STATE.bank_loaded = status == "ok"
        STATE.bank_status = status if status in ("ok", "empty") else "error"
        STATE.bank_message = message or ""
        STATE.bank_name = (config.bank_meta(b).get("name") if b else "") or (b.name if b else "")
        STATE.bank_path = str(b) if b else ""
        STATE.bank_stats = counts
        STATE.bank_total = sum(counts.values())
    except Exception as e:                       # noqa: BLE001 —— 兜住一切，保证进程活着
        STATE.bank_loaded = False
        STATE.bank_status = "error"
        STATE.bank_message = "%s: %s" % (type(e).__name__, e)
        STATE.bank_stats = {}
        STATE.bank_total = 0
    finally:
        STATE.bank_load_ms = int((time.time() - t0) * 1000)
        STATE.boot_ms = int((time.time() - STATE._t0) * 1000)


def drive_info() -> dict:
    """练习盘状态（只读，绝不在这里挂载）。"""
    try:
        from src import vdrive
        d = vdrive.drive()
    except Exception:
        d = None
    return {"mounted": bool(d), "letter": d or "", "path": (d + "\\") if d else ""}

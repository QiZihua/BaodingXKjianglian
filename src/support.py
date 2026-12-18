# -*- coding: utf-8 -*-
"""开发者联系方式 + 学生端「导出运行日志」的邮箱门禁（6.1）。

★ 定位：这是**防误触**，不是安全机制。
  邮箱写在客户端里，反编译就能看到；它挡住的是「好奇点一下」的学生，
  不是有心人。所以配套有一条硬要求 —— 学生端界面里不再显示完整邮箱，
  否则这层门禁等于把答案写在了门上。

规则：
  · 连错 3 次锁 1 分钟；
  · 输错次数落在本机（XKPractice/diag_guard.json），**重启不清零**，
    只有输对一次才归零 —— 学生反复重启软件也绕不过去。
"""
import json
import time
from pathlib import Path

DEV_EMAIL = "liyang_lssz@outlook.com"
MAX_FAILS = 3       # 连错几次开始锁
LOCK_SECONDS = 60   # 锁多久


def _path() -> Path:
    try:
        from . import config
        return config.user_dir() / "diag_guard.json"
    except Exception:  # noqa: BLE001
        import tempfile
        return Path(tempfile.gettempdir()) / "xk_diag_guard.json"


def load() -> dict:
    """读本机的失败计数。文件坏了就当没锁，绝不因为一个 json 卡住导出。"""
    try:
        p = _path()
        if p.exists():
            d = json.loads(p.read_text("utf-8"))
            if isinstance(d, dict):
                return {
                    "fails": max(0, int(d.get("fails") or 0)),
                    "locked_until": max(0, int(d.get("locked_until") or 0)),
                }
    except Exception:  # noqa: BLE001
        pass
    return {"fails": 0, "locked_until": 0}


def save(d: dict) -> None:
    try:
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
    except Exception:  # noqa: BLE001
        pass


def status() -> dict:
    """当前门禁状态：是否被锁、还要等几秒、还能试几次。"""
    d = load()
    now = int(time.time())
    remain = max(0, int(d.get("locked_until") or 0) - now)
    fails = int(d.get("fails") or 0)
    return {
        "locked": remain > 0,
        "remain": remain,
        "fails": fails,
        "left": max(0, MAX_FAILS - fails),
    }


def verify(text: str) -> dict:
    """校验邮箱。返回 status() 同形，另加 ok / error。

    error:
      ""         通过
      BAD_EMAIL  不对，还能再试
      LOCKED     锁着，看 remain 秒
    """
    d = load()
    now = int(time.time())
    if int(d.get("locked_until") or 0) > now:
        s = status()
        s["ok"] = False
        s["error"] = "LOCKED"
        return s

    if str(text or "").strip().lower() == DEV_EMAIL.lower():
        save({"fails": 0, "locked_until": 0})
        return {"ok": True, "locked": False, "remain": 0, "fails": 0,
                "left": MAX_FAILS, "error": ""}

    fails = int(d.get("fails") or 0) + 1
    locked_until = 0
    if fails >= MAX_FAILS:
        # 满 3 次：上锁并清零，解锁后重新给 3 次机会
        locked_until = now + LOCK_SECONDS
        fails = 0
    save({"fails": fails, "locked_until": locked_until})

    s = status()
    s["ok"] = False
    s["error"] = "LOCKED" if locked_until else "BAD_EMAIL"
    return s
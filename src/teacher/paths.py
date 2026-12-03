# -*- coding: utf-8 -*-
"""教师端**专属**的数据目录 —— 与学生端彻底隔离。

为什么不用 src.config.user_dir()：那个固定指向
``%LOCALAPPDATA%\\XKPractice``，正是学生端 records.db / 题库缓存的所在。
教师端若共用，同一台机器上（例如老师自己既要监控又要试做）两边会互相覆盖，
"全部重做"还可能把教师端收到的成绩一起清掉。

因此教师端一律走 ``%LOCALAPPDATA%\\XKTeacher``，井水不犯河水。
本模块只依赖标准库，不 import 学生端的 config，保持教师端可独立打包。
"""
import os
import tempfile
from pathlib import Path

from .. import util

APP_DIRNAME = "XKTeacher"


def user_dir() -> Path:
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    p = Path(root) / APP_DIRNAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    """教师机成绩库（收到的判分结果）。"""
    return user_dir() / "teacher.db"


def settings_path() -> Path:
    return user_dir() / "teacher.json"


def load_settings() -> dict:
    f = settings_path()
    return util.load_json(f) if f.exists() else {}


def save_settings(**kv) -> dict:
    obj = load_settings()
    obj.update(kv)
    util.save_json(settings_path(), obj)
    return obj


# ---------------- 归档的默认存放位置 ----------------
# 老师归档时每次都能改位置，改过的记下来当下次的默认值；
# 导入窗口直接列这个文件夹里的存档，老师点一下就能导回来。
ARCHIVE_KEY = "archive_dir"


def archive_dir() -> Path:
    """归档默认存放目录（首次是 %LOCALAPPDATA%\\XKTeacher\\归档）。"""
    try:
        d = (load_settings().get(ARCHIVE_KEY) or "").strip()
        if d:
            p = Path(d)
            p.mkdir(parents=True, exist_ok=True)
            return p
    except Exception:
        pass
    p = user_dir() / "归档"
    p.mkdir(parents=True, exist_ok=True)
    return p


def set_archive_dir(d) -> Path:
    p = Path(str(d))
    p.mkdir(parents=True, exist_ok=True)
    save_settings(**{ARCHIVE_KEY: str(p)})
    return p


def safe_name(name: str) -> str:
    """归档名 → 合法文件名（去掉 / \\ : * ? " < > | 这些不能用的字符）。"""
    bad = '/\\:*?"<>|\r\n\t'
    out = "".join(("" if ch in bad else ch) for ch in (name or "").strip())
    out = out.strip().strip(".")
    return out or "归档"

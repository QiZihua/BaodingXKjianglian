# -*- coding: utf-8 -*-
"""两端共用的小工具（学生端 / 教师端都会 import）。

放这里而不是某一端内部，是为了不破坏"两端各自独立打包"：
本模块**只许 import 标准库**，绝不能 import ``src.version``、
``src.teacher.*`` 或任何 tkinter 相关模块 —— 否则另一端的东西
会被 PyInstaller 静态分析拖进对方的 exe。
"""
import json
from pathlib import Path


def fmt_sec(sec):
    """秒 → 界面文案：'3 分 25 秒' / '1 分整' / '48 秒' / '不到 1 秒'。

    两端统一用这一份口径：排名、学生详情、错题统计、学生端判分弹窗
    显示的是同一套说法，免得同一段用时在两个窗口里长得不一样。

    ``None`` 表示没在计时（或该条记录没记用时），显示占位符。
    """
    if sec is None:
        return "—"
    sec = int(round(sec))
    if sec < 1:
        return "不到 1 秒"
    if sec < 60:
        return "%d 秒" % sec
    m, s = divmod(sec, 60)
    return ("%d 分 %d 秒" % (m, s)) if s else "%d 分整" % m


def load_json(path, default=None):
    """读 JSON 文件；缺失 / 空 / 坏内容一律返回 default（默认空字典）。

    设置与缓存类文件容易被手工改坏、或写到一半断电，这里统一兜住，
    让程序按"没配置过"继续跑，而不是启动即崩。
    """
    if default is None:
        default = {}
    try:
        txt = Path(path).read_text(encoding="utf-8")
        return json.loads(txt) if txt.strip() else default
    except Exception:
        return default


def save_json(path, obj):
    """写 JSON 文件（UTF-8、中文不转义、缩进 2），自动建父目录。"""
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        return True
    except Exception:
        return False

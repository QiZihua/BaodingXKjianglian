# -*- coding: utf-8 -*-
"""TeacherDB · session 域。

由 src/teacher/db.py 拆分而来；首个参数 _db 是 TeacherDB 实例。
"""
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

from .base import CALL_KEEP, INDEXES, SCHEMA, UNSORTED_SUB, _DAY, _day_range


__all__ = ("session", "session_start", "session_end", "group_race", "set_group_race", "group_mode", "set_group_mode")


def session(_db):
    """当前课堂状态：{"started_at":..., "label":...}，空 = 未上课。"""
    try:
        d = json.loads(_db.get_flag("session") or "{}")
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def session_start(_db, klass="", label="", seats=None, mixed=False):
    """上课：开一堂新课（清空上堂扣分，重新从每组 10 分开始）。

    ★ 4.2.3 起上课要**选班级**：这一堂课教师端就只处理这个班 ——
      下发只发给这个班的学生、课堂状态围绕这个班转。klass 可为空
      （= 不限定，老用法），但推荐课堂里都选上。

    ★ 6.2.2 两种授课模式：
      · 单班授课（mixed=False）：klass 必填，本堂口径 = 该班 + 上课之后；
      · 混班练习（mixed=True）：klass 留空、``mixed: True``。不锁班级，
        学生按各自班级 + 姓名登记与记成绩；本堂口径 = 所有班 + 上课之后。
        （``classroom_scope()`` 对空 klass 返回 ``(None, since)``，_parts /
        roster / students / unsigned_seats 在 sk=None 时天然就是"不限班"。）

    ★ 4.3.3 ``seats`` 是本堂机号范围（如 "1-56"），用来兜住「学生端
      根本没开 / 没登记 / 断网」的机位 —— 那些机位连 seen 都没有，
      光靠成绩表永远发现不了。达标线每堂课回到「自动跟随下发题数」。
    """
    d = {"started_at": int(time.time()),
         "klass": str(klass or "").strip()[:40],
         "label": str(label or "").strip()[:40]}
    if mixed:
        d["klass"] = ""
        d["mixed"] = True
    _db.set_flag("session", json.dumps(d, ensure_ascii=False))
    # ★ 4.3.2：把这次选的班级记进班级簿。下课归档会清空 reports/seen，
    #   不记下来的话，下一堂课「上课」弹窗的班级下拉又是空的。
    #   混班（klass 空）不是班级名，不记进班级簿。
    if d["klass"]:
        _db.remember_klass(d["klass"])
    if seats is not None:
        _db.set_seats(seats)
    _db.set_goal(None)             # 新的一堂课回到自动
    _db.clear_deductions()
    # 新的一堂课，积分从 0 重新攒（老师没按下课直接点上课时也不串堂）
    _db.clear_points()
    return d


def session_end(_db):
    """下课：把本堂扣分按班级导出成 JSON，然后清空（返回导出结果）。

    ★ 4.2.3 下课 = 本堂课**整周期收尾**：除了原有的扣分导出 + 成绩归档，
      调用方（teacher 路由）还会把下发 / 小组竞赛 / 分组全部清掉，
      教师端回到"等下一次上课选班"的初始状态。
    """
    info = _db.session()
    arr = _db.deductions()
    _db.set_flag("session", json.dumps({}, ensure_ascii=False))
    _db.clear_deductions()
    return info, arr


def group_race(_db):
    """「小组竞赛」是否开启（课堂可选功能，默认关）。"""
    return (_db.get_flag("group_race") or "").strip() == "on"


def set_group_race(_db, on):
    _db.set_flag("group_race", "on" if on else "off")


def group_mode(_db):
    """「分组模式」总开关（课堂可选功能，默认关）。

    ★ 两级语义：分组模式开 = 分组布局可用（L1）；
      再点「开始竞赛」= 学生端右栏进实时榜（L2）。两者都存 flags，
      下课 / 换班随小组竞赛一起清掉。
    """
    return (_db.get_flag("group_mode") or "").strip() == "on"


def set_group_mode(_db, on):
    _db.set_flag("group_mode", "on" if on else "off")

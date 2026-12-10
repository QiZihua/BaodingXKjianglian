# -*- coding: utf-8 -*-
"""教师端路由 · 学生页布局 / 设置域。

由 core/routers/teacher.py 拆分而来；路径与行为保持不变。
"""
import json
import os
import re
import time
from pathlib import Path

from fastapi import Body
from fastapi.responses import JSONResponse

from ... import events as kevents
from ...schemas import (
    SessionActionBody,
    SessionPreflightOk,
    SessionStartOk,
    TeacherLayoutData,
    TeacherStudentsOk,
)
from ..teacher import _fail, _filter, _flag, db, router, server_state
# ★ 不要在模块顶层导入 src.teacher.typed_flags：学生端冻结内核明确排除了
#   src.teacher，而 core.routers.teacher 会被 app.py / pets.py 一起导入。
#   顶层 import 会让学生端内核一启动就 ModuleNotFoundError → 前端显示「演示数据」。
#   改到函数内惰性导入，教师端行为不变。


# ---------------- 学生页布局（槽位顺序 / 分组，跨重启保留） ----------------
_LAYOUT_FLAG = "students_layout"
_LAYOUT_MAX = 400          # 顺序最多记 400 个键（一个班远小于这个数）
_LAYOUT_GROUPS_MAX = 200   # 组数上限（防前端异常把库撑爆）


def _clean_layout(raw) -> dict | None:
    """把前端交上来的布局洗成稳定形状，脏东西一律丢掉。

    ★ 只做**形状**校验，不重算业务口径：顺序和分组是老师的手工意志，
      内核不该替他改（重排会让"我刚拖好的一格又跳回去"）。
    """
    if not isinstance(raw, dict):
        return None
    order = [k[:120] for k in (raw.get("order") or []) if isinstance(k, str)][:_LAYOUT_MAX]
    groups = []
    for g in (raw.get("groups") or [])[:_LAYOUT_GROUPS_MAX]:
        if not isinstance(g, dict):
            continue
        members = [k[:120] for k in (g.get("members") or []) if isinstance(k, str)][:200]
        groups.append({
            "id": str(g.get("id") or ""),
            "members": members,
            "manual": bool(g.get("manual")),
        })
    try:
        group_size = int(raw.get("groupSize") or 6)
    except Exception:                            # noqa: BLE001
        group_size = 6
    group_size = max(1, min(50, group_size))
    return {
        # ★ 5.5.0：列表视图已下线，只剩 网格 / 分组；旧库里残留的 "table" 落回网格。
        "view": raw.get("view") if raw.get("view") in ("grid", "group") else "grid",
        "order": order,
        "groupSize": group_size,
        "assignMode": "sequential" if raw.get("assignMode") == "sequential" else "snake",
        "groups": groups,
        # ★ 这个字段**不随下课清**（见 session.py 的 keep_pref），是老师的课堂偏好。
        "autoRace": bool(raw.get("autoRace")),
    }


def keep_pref() -> dict:
    """下课/开课时调用：**清掉本堂的分组与卡片顺序，保留界面偏好**。

    ★ 为什么需要它：``session_end`` 原来直接 ``set_flag("students_layout","{}")``
      把整份布局清空，连带"上次看的视图"一起没了 —— 于是老师每次打开都要重新
      点一次「分组」，``view`` 字段自己的注释「回来接着看，不用每次点分组」
      形同虚设。5.5.0 起改成两层：
        · 偏好层（view / groupSize / assignMode / autoRace）→ **永久保留**
        · 本堂层（order / groups）→ 照旧清空（上一班的分组对新班本来就无效）

    返回保留下来的偏好，调用方据此恢复竞赛开关：
        d.set_group_race(pref["autoRace"]); d.set_group_mode(pref["autoRace"])
    """
    from src.teacher.typed_flags import get_model
    d = db()
    try:
        m = get_model(d, _LAYOUT_FLAG, TeacherLayoutData)
    except Exception:                            # noqa: BLE001
        m = None
    if m is None:
        return {"view": "grid", "groupSize": 6, "assignMode": "snake", "autoRace": False}
    pref = {
        "view": m.view if m.view in ("grid", "group") else "grid",
        "groupSize": max(1, min(50, int(getattr(m, "groupSize", 6) or 6))),
        "assignMode": "sequential" if getattr(m, "assignMode", "") == "sequential" else "snake",
        "autoRace": bool(getattr(m, "autoRace", False)),
    }
    try:
        d.set_flag(_LAYOUT_FLAG, json.dumps({
            **pref, "order": [], "groups": [],
        }, ensure_ascii=False))
    except Exception:                            # noqa: BLE001
        pass
    return pref


@router.get("/layout", response_model=None)
def layout_get() -> dict:
    """学生页布局：卡片拖拽后的槽位顺序、分组参数、手动分好的组。

    存在 flags 表里（name=``students_layout``，与「禁止请教」同一张表），
    所以**跨重启、跨进程**都在 —— 老师按座位摆好的卡片、分好的组，
    第二天开机还认得；换一台教师机则是新的布局（本地存档，不上云）。
    """
    from src.teacher.typed_flags import get_model
    model = get_model(db(), _LAYOUT_FLAG, TeacherLayoutData)
    data = model.model_dump() if model is not None else None
    return {"ok": True, "data": {"layout": data}}


@router.post("/layout", response_model=None)
def layout_set(body: dict) -> dict:
    """保存学生页布局。``layout`` 传空 = 清除（回到全自动排序/分组）。"""
    if not isinstance(body, dict):
        body = {}
    # ★ 只有**根本没写 layout 这个键**时才当成"平铺写法"（直接传 order/groups）。
    #   不能写成 `layout is None`：显式清除传的正是 {"layout": null}，
    #   那样会被平铺兜底当成一份空布局，结果"点了清除却清不掉"。
    layout = body.get("layout") if "layout" in body else body
    if not layout:
        try:
            db().set_flag(_LAYOUT_FLAG, "")
        except Exception:                    # noqa: BLE001
            pass
        return {"ok": True, "data": {"layout": None}}

    clean = _clean_layout(layout)
    if clean is None:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "LAYOUT_INVALID",
                                   "message": "布局格式不对：需要 order / groups 这些字段。"}})
    try:
        from src.teacher.typed_flags import set_model
        model = TeacherLayoutData.model_validate(clean)
        set_model(db(), _LAYOUT_FLAG, model)
    except Exception as e:                   # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "LAYOUT_SAVE_FAILED",
                                   "message": "保存布局失败：%s" % e}})
    return {"ok": True, "data": {"layout": model.model_dump()}}


@router.get("/settings", response_model=None)
def settings() -> dict:
    """教师端设置页要显示的内容（功能 / 网络 / 使用方法 / 致谢 / 免责）。

    文案真源是 ``src/teacher/version.py``（与 3.x 同一份），这里只补网络信息
    与归档目录。★ 2026-11 用户要求下线演示浮窗，原「键鼠浮窗」的默认值
    与保存接口一起删掉了。
    """
    # ★ 用**教师端**的文案（src/teacher/version.py），不是学生端的：
    #   学生端 version_info() 的 app 叫"信考讲练学生端"、使用方法里还写着
    #   学生端版本号 —— 摆到教师端界面上会让老师以为装错了软件。
    from src.teacher import version as tversion
    info = tversion.teacher_info()
    try:
        from src.teacher import paths as tpaths
        st = tpaths.load_settings()
    except Exception:
        st = {}
    try:
        archive_dir = str(tpaths.archive_dir())
    except Exception:
        archive_dir = ""
    return {"ok": True, "data": {
        "app": info["app"],
        "version": info["version"],
        # 配套的学生端版本号（老师据此确认全班都是同一版）
        "student": info.get("student") or "",
        "features": info["features"],
        "usage": info["usage"],
        "thanks": info["thanks"],
        "disclaimer": info["disclaimer"],
        "contact": info["contact"],
        "office": info["office"],
        "net": server_state(),
        "archiveDir": archive_dir,
    }}

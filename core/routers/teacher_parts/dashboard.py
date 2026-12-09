# -*- coding: utf-8 -*-
"""教师端路由 · 首屏聚合（P0-4）。

把 TeacherMain 每轮并发拉的 6 个接口合成 1 个请求。原接口全部保留，
旧前端 / 浏览器调试脚本照常可用；这里只给新前端一条更省的路。
"""
from ...schemas import TeacherDashboardOk
from ..teacher import router


def _data(resp) -> dict:
    """从既有 ``{ok, data}`` 信封里取 data；异常时给空对象。"""
    if isinstance(resp, dict):
        val = resp.get("data")
        return val if isinstance(val, dict) else {}
    return {}


@router.get("/dashboard", response_model=TeacherDashboardOk)
def dashboard(klass: str | None = None, day: str | None = None,
              demo: bool = False, within: int | None = None) -> dict:
    """教师主界面一次轮询的聚合数据。

    单项失败就地降级为空，不让一个子接口把整屏拖没 —— 与原来前端
    ``Promise.all`` 的容错口径一致（只有 assign 特意容错）。
    """
    from .assign import assign_get
    from .group import net
    from .overview import ban_help_state, calls, overview, students

    try:
        ov = _data(overview(klass, day, demo))
    except Exception:
        ov = {}
    try:
        st = _data(students(klass, day, within, demo))
    except Exception:
        st = {}
    try:
        cs = _data(calls(klass))
    except Exception:
        cs = {}
    try:
        nt = _data(net())
    except Exception:
        nt = {}
    try:
        bh = _data(ban_help_state())
    except Exception:
        bh = {}
    try:
        as_payload = _data(assign_get())
    except Exception:
        as_payload = {}

    assign = as_payload.get("assign")
    if not isinstance(assign, dict) or not assign.get("ids"):
        assign = None
    return {
        "ok": True,
        "data": {
            "overview": ov,
            "students": st,
            "calls": cs,
            "net": nt,
            "banHelp": bh,
            "assign": assign,
            "serverNow": float(as_payload.get("server_now") or 0),
        },
    }

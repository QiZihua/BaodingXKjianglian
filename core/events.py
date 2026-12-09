# -*- coding: utf-8 -*-
"""内核事件广播（WebSocket 推送）。

4.0 之前，前端想知道"有什么变了"只能**轮询**（``/api/teacher/calls``、
``/api/calls`` …）。60 台机器的教室里，一节课轮询几百次不为过，但：

  · 老师点名的**延迟**全靠轮询间隔（2.5 秒）撑着 —— 老师点了名，
    学生那边最��� 2.5 秒才看到，面子上过不去；
  · 教师端界面每次轮询都要重新查一遍统计（overview/rank/wrong），
    60 人的班级一次查询不便宜。

所以内核加一个 WebSocket：``/ws/events``。有变化就推，前端收到就刷新。

★ **轮询必须保留**（不是被 WS 取代，而是并存）：
  · 3.x 的学生端只会轮询（``src/netproto``），两端混跑必须通；
  · WS 会断（内核重启、网络抖动、代理掐断），前端要能自愈回轮询；
  · 浏览器开发态（vite 代理）默认也没 WS。

线程模型
--------
  · FastAPI 的事件循环跑在**主线程**；
  · 教师端 TCP 服务（``src/teacher/server.py``）跑在**它自己的 asyncio 线程**；
  · 学生端的教室呼叫轮询跑在**普通后台线程**。
所以对外提供两个入口：
  · ``broadcast()``  —— 同循环内直接 await；
  · ``notify_threadsafe()`` —— 跨线程用 ``run_coroutine_threadsafe`` 投递。
"""
import asyncio
import json
import logging
import threading

log = logging.getLogger("xk.core")

_clients = set()
_lock = threading.Lock()
_loop = None


def set_loop(loop) -> None:
    """记下 FastAPI 的事件循环（跨线程投递时要用）。"""
    global _loop
    _loop = loop


def get_loop():
    return _loop


# 5.2.1 P0-4：事件自带「变更域」，前端可只刷相关卡片，不必每条都整屏拉。
# 追加字段，不改 type/kind 等既有语义，学生端旧代码忽略即可（无需升版）。
_CHANGED_BY_TYPE = {
    "teacher_changed": ("students", "overview", "calls"),
    "teacher_changed:report": ("students", "overview"),
    "teacher_changed:ping": ("students",),
    "teacher_changed:bye": ("students",),
    "teacher_changed:help": ("calls", "students"),
    "teacher_changed:call_ack": ("calls",),
    "teacher_changed:assign_autoclear": ("assign", "students"),
    "teacher_changed:data_maintenance": (
        "students", "overview", "calls", "assign", "roster", "wrong", "learn", "progress"),
    "score": ("students", "overview"),
    "roster": ("students",),
    "calls": ("calls", "students"),
    "assign": ("assign", "students"),
    "goal": ("students",),
    "group_mode": ("students",),
    "race": ("students",),
}


def with_changed(payload: dict) -> dict:
    """给事件补上 ``changed`` 域列表；已有显式值时不覆盖。"""
    if not isinstance(payload, dict):
        return payload
    t = payload.get("type")
    key = t
    if t == "teacher_changed":
        kind = str(payload.get("kind") or "")
        key = "teacher_changed:" + kind if kind else t
    domains = _CHANGED_BY_TYPE.get(key) or _CHANGED_BY_TYPE.get(t)
    if domains and not payload.get("changed"):
        out = dict(payload)
        out["changed"] = list(domains)
        return out
    return payload


def register(ws) -> None:
    with _lock:
        _clients.add(ws)


def unregister(ws) -> None:
    with _lock:
        _clients.discard(ws)


def client_count() -> int:
    with _lock:
        return len(_clients)


async def broadcast(payload: dict) -> int:
    """把一条事件推给所有已连接的前端；返回成功推送的条数。

    推失败的连接直接踢掉（前端会自己重连并退回轮询）。
    """
    payload = with_changed(payload)
    if not _clients:
        return 0
    try:
        msg = json.dumps(payload, ensure_ascii=False)
    except Exception:
        return 0
    with _lock:
        targets = list(_clients)
    dead = []
    ok = 0
    for ws in targets:
        try:
            await ws.send_text(msg)
            ok += 1
        except Exception:
            dead.append(ws)
    if dead:
        with _lock:
            for ws in dead:
                _clients.discard(ws)
    return ok


def notify_threadsafe(payload: dict) -> bool:
    """从**别的线程**推事件（教师端 TCP 服务线程、学生端轮询线程）。

    返回 True = 已投递；False = 没有事件循环 / 投递失败（前端会退回轮询）。
    """
    payload = with_changed(payload)
    loop = _loop
    if loop is None:
        return False
    try:
        fut = asyncio.run_coroutine_threadsafe(broadcast(payload), loop)
    except Exception:
        return False

    def _done(f):
        try:
            f.exception()
        except Exception:
            pass

    fut.add_done_callback(_done)
    return True


# ---------------------------------------------------------------------------
# 高频事件合并窗口（4.3.3 交互层优化）
#
# 56 个学生陆续上报时，内核可能在一瞬间连发多条 ``score`` / ``roster`` 事件。
# 每条都立刻广播会给所有前端带来风暴。这里把高频事件在 **200ms** 内合并成
# 一条（同 type 以最后一条为准），低频的开关 / 状态类事件（group_mode / race /
# goal / call / assign …）则立即推送、绝不合并。
# ---------------------------------------------------------------------------
_COALESCE = {"score", "roster"}
_pending: dict = {}
_flush_timer = None
_pending_lock = threading.Lock()


def _schedule_flush(loop) -> None:
    global _flush_timer
    _flush_timer = loop.call_later(0.2, lambda: asyncio.ensure_future(_flush()))


async def _flush() -> None:
    global _pending, _flush_timer
    _flush_timer = None
    batch = dict(_pending)
    _pending.clear()
    for p in batch.values():
        await broadcast(p)


def emit(payload: dict) -> None:
    """统一事件出口：高频事件合并，其余立即推。线程安全，可在任意线程调用。

    前端收到后按 type 决定「增量直达」还是「防抖按需拉」。
    """
    payload = with_changed(payload)
    t = payload.get("type") if isinstance(payload, dict) else None
    if t not in _COALESCE:
        notify_threadsafe(payload)
        return
    with _pending_lock:
        _pending[t] = payload
        if _flush_timer is not None:
            return
        loop = _loop
    if loop is None:
        notify_threadsafe(payload)
        return
    try:
        loop.call_soon_threadsafe(_schedule_flush, loop)
    except Exception:
        notify_threadsafe(payload)

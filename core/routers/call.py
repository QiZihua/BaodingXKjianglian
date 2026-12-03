# -*- coding: utf-8 -*-
"""教室呼叫：老师点名 / 指导 / 回复 的接收与回执（A22 / A23）。

3.x 里这一段横跨 Qt 界面层与网络层：

    · src/reporter.py 的 ``start_call_watch`` —— 学生端每 2.5 秒**出站**轮询
      一次教师端（两个方向的消息都从学生端发起，学生机不开监听端口，
      机房防火墙拦不进来，见 src/netproto.py 的模块注释）；
    · src/ui_qt/callwin.py —— 收到后弹出一个置顶小窗（Qt.Tool +
      WindowStaysOnTopHint），学生点「知道了 / 我已完成」再回一条 ``call_ack``。

4.0 的界面是 WebView，浏览器里跑不了那套 socket 轮询，所以整体搬到内核：

    · **内核**（本模块）：接住教师端推来的呼叫、维护未处理队列、发回执；
    · **前端**：轮询 ``GET /api/calls`` 拿队列，显示成**第三个原生窗口**
      （置顶、不占任务栏），点按钮 POST ``/api/calls/ack``。

★ 为什么必须独立成窗，而不是主界面里的模态框：
  学生做操作题时 Office 盖住了主界面，主窗口里的弹窗他根本看不见 ——
  3.x 的 callwin 正是顶层置顶窗口，4.0 要保持同样的可见性。

**回执的可靠性**（比 3.x 更严一档）：
  3.x 的 ``reporter.ack_call`` 是"发一次就不管"，断网就丢了，老师那边永远
  看不到"他知道了"。4.0 这里把回执**先落盘**再发，发不出去就留在待发队列，
  等下次连上教师端时补发（验收要点：断网时本地记待发，恢复后补发）。
"""
import json
import threading
import time
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..schemas import ApiOk, CallAckBody, CallAckResult, CallItem, CallList

router = APIRouter(prefix="/api", tags=["call"])


@router.get("/race")
def race_state():
    """小组竞赛面板（右栏）：由 reporter 在每次轮询时从教师端取回。

    关着的时候返回 ``{"on": false}``，前端据此把右栏整块收起。

    ★ 4.3.1 顺带带回 ``points``（本堂积分）：学生端状态栏常驻一颗粉色
      五角星。搭同一趟 5 秒轮询，不另开接口、不额外加定时器。
    """
    try:
        from src import reporter
        return {"ok": True, "data": {
            "race": reporter.race_info(),
            "points": reporter.points_info(),
        }}
    except Exception:
        return {"ok": True, "data": {"race": {"on": False}, "points": 0}}

# 呼叫队列里的一条（与 3.x 的 callwin._cards 对应）
_ITEM_KEYS = ("id", "kind", "text", "qid", "ts")

_LOCK = threading.Lock()
_ITEMS = []          # 未被老师「结束呼叫」清掉的呼叫，按到达顺序
_SEEN = set()        # 已入队的 call id（去重：网络重发不能弹两次）
_CLOSE_SEQ = 0       # 老师每次「结束呼叫」+1，前端据此清空并关窗

# ---------------------------------------------------------------- 待发回执
_PEND = []          # 发不出去的回执，等连上教师端后补发
_PEND_FILE = "pending_acks.json"


def _pend_path() -> Path:
    """待发回执的落盘位置（放用户数据目录，不放临时目录）。"""
    try:
        from src import config
        return config.user_dir() / _PEND_FILE
    except Exception:
        import tempfile
        return Path(tempfile.gettempdir()) / ("xk_" + _PEND_FILE)


def _load_pend() -> None:
    """启动时把上次没发出去的回执读回来。"""
    global _PEND
    try:
        p = _pend_path()
        if not p.exists():
            return
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            _PEND = [d for d in data if isinstance(d, dict) and d.get("id")]
    except Exception:
        _PEND = []


def _save_pend() -> None:
    try:
        _pend_path().write_text(
            json.dumps(_PEND, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _pend(cid: int, done: bool) -> None:
    """记一条待发回执（先落盘，再等补发）。"""
    with _LOCK:
        for d in _PEND:
            if int(d.get("id") or 0) == int(cid):
                d["done"] = bool(done)
                _save_pend()
                return
        _PEND.append({"id": int(cid), "done": bool(done),
                      "at": int(time.time())})
        _save_pend()


def _drop_pend(cid: int) -> None:
    with _LOCK:
        n = len(_PEND)
        _PEND[:] = [d for d in _PEND if int(d.get("id") or 0) != int(cid)]
        if len(_PEND) != n:
            _save_pend()


# ---------------------------------------------------------------- 发回执
def _send_ack(cid: int, done: bool) -> bool:
    """把回执发给教师端；成功返回 True。

    自己拼协议包而不复用 ``reporter.ack_call``：那个是"发一次就不管"，
    拿不到成功与否，就没法判断要不要进待发队列。
    """
    try:
        from src import netproto, reporter
        target = reporter.resolve()
        if not target:
            return False
        payload = {
            "type": "call_ack", "magic": netproto.MAGIC,
            "klass": reporter.klass(), "student": reporter.student_name(),
            "host": reporter.host_name(), "ts": int(time.time()),
            "id": int(cid), "done": bool(done),
        }
        rep = netproto.send_report(target[0], payload, port=target[1])
        return bool(rep and rep.get("type") == "ack")
    except Exception:
        return False


def flush_pending() -> int:
    """补发待发回执；成功几条返回几条。

    在**每次成功轮询**之后调（教师端在线时才可能发得出去）。
    """
    with _LOCK:
        pend = list(_PEND)
    if not pend:
        return 0
    ok = 0
    for d in pend:
        cid = int(d.get("id") or 0)
        if not cid:
            continue
        if _send_ack(cid, bool(d.get("done"))):
            _drop_pend(cid)
            ok += 1
    return ok


# ---------------------------------------------------------------- 接收
def on_calls(calls) -> None:
    """教师端推来的呼叫（reporter 的后台线程里回调，注意线程安全）。

    kind 的含义（与 3.x callwin._KIND 一一对应）：
        ask   老师点名提问 —— **必操作**，不能自己关，等老师「结束呼叫」
        note  老师的指导   —— 同上
        reply 老师的回复   —— 看完点「知道了」就能关
        close 这次呼叫已结束 —— 清掉所有卡片并关窗
        help  求助已登记（教师端确认收到了你的求助）
    """
    global _CLOSE_SEQ
    if not calls:
        return
    try:
        from src import netproto
        close_kind = netproto.CALL_CLOSE
    except Exception:
        close_kind = "close"

    for call in calls:
        if not isinstance(call, dict):
            continue
        try:
            cid = int(call.get("id") or 0)
        except Exception:
            cid = 0
        kind = str(call.get("kind") or "note")

        if kind == close_kind:
            # 老师结束这次呼叫：清掉所有卡片（3.x 的 _clear_cards）
            with _LOCK:
                _ITEMS.clear()
                _CLOSE_SEQ += 1
            continue

        if cid and cid in _SEEN:
            continue                      # 同一条别弹两次
        if cid:
            _SEEN.add(cid)
        item = {
            "id": cid,
            "kind": kind,
            "text": str(call.get("text") or ""),
            "qid": str(call.get("qid") or ""),
            "ts": int(call.get("ts") or time.time()),
            "acked": False,
            "done": False,
        }
        with _LOCK:
            _ITEMS.append(item)

    # ★ 有新呼叫 → 立刻推给本机前端（E07：不用等 2 秒轮询才发现老师点了名）。
    #   on_calls 跑在 reporter 的后台线程里，所以用 notify_threadsafe 投递。
    try:
        from .. import events as kevents
        kevents.notify_threadsafe({"type": "calls", "n": len(calls)})
    except Exception:
        pass


def _snapshot() -> dict:
    with _LOCK:
        items = [dict(i) for i in _ITEMS]
        seq = _CLOSE_SEQ
    return {
        "items": items,
        "closeSeq": seq,
        "pending": len([i for i in items if not i.get("acked")]),
    }


# ---------------------------------------------------------------- 接口
@router.get("/calls", response_model=ApiOk)
def list_calls() -> dict:
    """当前未处理的呼叫（前端每 2 秒拉一次，与 3.x 的 2.5 秒轮询同频）。"""
    return {"ok": True, "data": CallList(**_snapshot()).model_dump()}


@router.post("/calls/ack", response_model=ApiOk)
def ack_call(body: CallAckBody) -> dict:
    """学生回执：「知道了」(done=false) / 「我已完成」(done=true)。

    先在本地把卡片标成已回执（界面立刻变），再发给教师端；
    **发不出去就落盘进待发队列**，等下次连上教师端自动补发。
    """
    cid = int(body.id or 0)
    if not cid:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": {
                "code": "BAD_ID", "message": "回执缺少呼叫编号。"}},
        )

    with _LOCK:
        hit = None
        for it in _ITEMS:
            if int(it.get("id") or 0) == cid:
                it["acked"] = True
                it["done"] = bool(body.done)
                hit = dict(it)
                break

    sent = _send_ack(cid, bool(body.done))
    if not sent:
        _pend(cid, bool(body.done))

    return {"ok": True, "data": CallAckResult(
        id=cid,
        done=bool(body.done),
        sent=sent,
        queued=not sent,
        message="已回执老师。" if sent else "已记下回执，连上教师端后自动补发。",
    ).model_dump()}


def start() -> None:
    """启动时把上次的待发回执读回来。"""
    _load_pend()

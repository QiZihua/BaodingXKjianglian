# -*- coding: utf-8 -*-
"""下发题目（老师讲完一题，让全班就做这一题）。

3.x 的完整链路（src/teacher/teach.py + src/ui_qt/mainwin.py）：

    讲题窗口勾题 →「下发本题给全班」
        → 回环 TCP（127.0.0.1:19100）发 ``assign_set``
        → 教师端 ``db.assign_set()`` 存进 assign 表
    学生端每次轮询，``poll_ack`` 里带回 ``assign``（含这位同学的做对进度）
        → 题目栏**只显示**这批题
    「结束下发」→ ``assign_clear`` → 学生端恢复普通题目列表。

★ 4.0 的教师端侧（存储 + 分发）**原样保留**：
  ``src/teacher/server.py`` 里的 ``assign_set`` / ``assign_clear`` 处理，
  以及 ``poll_ack`` 里带的 ``assign``（含 done/total 进度）都在。
  断掉的是**两端**：
    · 讲题端 / 教师端没有下发的入口；
    · 学生端内核 ``on_assign=None``，压根不去领取。
  本模块把这两端接回去。

★ 为什么下发走**回环网络**而不是直接写库：
  讲题端是**独立进程**（3.x 就是 ``teacher_main.py --teach``，4.0 是
  ``xk-teach.exe``），它的 assign 表在**教师端**那个库里，不在自己这儿。
  回环连教师端的 TCP 服务端，与 3.x 完全一致，协议也一致（3.x 学生端能混跑）。
"""
import threading
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from src import netproto

from .. import state as kstate
from ..schemas import (
    ApiError,
    ApiFail,
    ApiOk,
    AssignSetBody,
    AssignSetOk,
    AssignStateOk,
)

router = APIRouter(prefix="/api", tags=["assign"])

# 学生端内核保存"老师当前下发的题"。
# 由教室呼叫轮询的 on_assign 回调写入（core/routers/profile.py）。
_CURRENT = {"ids": [], "done": 0, "total": 0, "ts": 0,
            "duration_sec": 0, "deadline_ts": 0.0, "auto_sec": 0,
            "on_expire": "none", "server_now": 0.0}
_lock = threading.Lock()


def set_current(assign, server_now: float = 0.0) -> None:
    """轮询回调写入：老师下发的题（None = 没有下发 / 已全部做对）。

    ``server_now`` 是**教师机**的时间（由 poll_ack 带回），学生端界面的倒计时
    用它算时钟偏移；不传就退回 0，前端会退化成用本机时间。
    """
    ids, done, total, ts = [], 0, 0, 0
    if isinstance(assign, dict):
        try:
            ids = [int(x) for x in (assign.get("ids") or []) if str(x).strip().isdigit()]
        except Exception:
            ids = []
        try:
            done = int(assign.get("done") or 0)
            total = int(assign.get("total") or 0)
        except Exception:
            done = total = 0
        try:
            ts = int(assign.get("ts") or 0)
        except Exception:
            ts = 0
    dur = dl = auto = 0
    on_expire = "none"
    if isinstance(assign, dict):
        try:
            dur = int(assign.get("duration_sec") or 0)
            auto = int(assign.get("auto_sec") or 0)
            dl = float(assign.get("deadline_ts") or 0)
        except (TypeError, ValueError):
            dur = auto = 0
            dl = 0.0
        on_expire = str(assign.get("on_expire") or "none")
    with _lock:
        _CURRENT.update({"ids": ids, "done": done, "total": total, "ts": ts,
                         "duration_sec": dur, "deadline_ts": dl,
                         "auto_sec": auto, "on_expire": on_expire,
                         "server_now": float(server_now or 0)})


def current() -> dict:
    with _lock:
        return dict(_CURRENT)


def _teacher_port() -> int:
    """教师端 TCP 端口（讲题端要连它）。

    三档：环境变量 → 教师端写进自己设置文件的端口 → 协议默认。
    （下发给的是**本机**教师端，所以固定走回环，不做 UDP 发现 ——
      广播探测得先知道端口才能发到对的地方，属于鸡生蛋。）
    """
    import os
    try:
        v = int(os.environ.get("XK_TEACHER_PORT") or 0)
        if v:
            return v
    except Exception:
        pass
    # 教师端内核启动时把实际端口写进了自己的设置文件
    try:
        from src.teacher import paths as tpaths
        v = int((tpaths.load_settings() or {}).get("port") or 0)
        if v:
            return v
    except Exception:
        pass
    return netproto.DEFAULT_PORT


def _send_to_teacher(payload: dict) -> dict:
    """把一条消息发给本机的教师端 TCP 服务端。"""
    rep = netproto.send_report("127.0.0.1", payload,
                                port=_teacher_port(), timeout=2.0)
    return rep if isinstance(rep, dict) else {}


# ---------------------------------------------------------------- 接口
@router.get("/assign", response_model=AssignStateOk)
def assign_get() -> dict:
    """老师当前下发的题（学生端用）。

    ``ids`` 为空 = 没有下发（题目栏显示普通列表）。

    ★ 4.2.2 教师模式直读 assign 表：讲题页（教师端里的页面 / 弹出窗口）
      也读这个接口。以前它只读 ``_CURRENT``（学生视角的内存副本，由教室
      呼叫轮询写入），而教师内核不跑那条轮询 → 讲题窗口里永远是空的：
      下发后毫无反馈、「结束下发」按钮永远灰着（死按钮）。
      教师模式下直接读**真源**（教师端 assign 表），讲题视角与学生视角
      从此看同一份状态。``done``/``total`` 是**按学生个人**的进度，对教师
      无意义，固定回 0/len(ids)（前端讲题横幅只看 ids）。
    """
    if kstate.STATE.mode == "teacher":
        try:
            from . import teacher as teacher_router
            a = teacher_router.db().assign_get()
        except Exception:                             # noqa: BLE001
            a = None
        if a and a.get("ids"):
            ids = [int(x) for x in a["ids"] if str(x).strip().isdigit()]
            return {"ok": True, "data": {"ids": ids, "done": 0,
                                          "total": len(ids),
                                          "ts": a.get("ts") or 0,
                                          "klass": a.get("klass") or "",
                                          # ★ 5.1.1 讲题页自己的倒计时也读同一条截止时刻
                                          "duration_sec": int(a.get("duration_sec") or 0),
                                          "deadline_ts": float(a.get("deadline_ts") or 0),
                                          "auto_sec": int(a.get("auto_sec") or 0),
                                          "on_expire": a.get("on_expire") or "none",
                                          "server_now": time.time()}}
        return {"ok": True, "data": {"ids": [], "done": 0, "total": 0, "ts": 0,
                                      "klass": "", "duration_sec": 0,
                                      "deadline_ts": 0, "auto_sec": 0,
                                      "on_expire": "none"}}
    return {"ok": True, "data": current()}


@router.post("/assign/set", response_model=AssignSetOk)
def assign_set(model: AssignSetBody) -> dict:
    """下发这批题给全班（讲题端 / 教师端用）。

    3.x 的 ``assign_current``：一道题也行，几道题也行（可勾整组科目）。
    """
    body = model.model_dump()
    ids = body.get("ids")
    if not isinstance(ids, list):
        return JSONResponse(
            status_code=400,
            content=ApiFail(error=ApiError(
                code="BAD_IDS", message="没有要下发的题目。")).model_dump())
    clean = []
    for x in ids:
        try:
            clean.append(int(x))
        except Exception:
            continue
    klass = str(body.get("klass") or "")
    # ★ 5.1.1 计时：duration 缺省 = 按题型自动；显式 0 = 不计时
    raw_dur = body.get("duration")
    duration = None
    if raw_dur is not None and str(raw_dur).strip() != "":
        try:
            duration = max(0, int(float(raw_dur)))
        except (TypeError, ValueError):
            duration = None
    if not clean:
        return JSONResponse(
            status_code=400,
            content=ApiFail(error=ApiError(
                code="NO_IDS", message="请先勾选要下发的题。")).model_dump())

    # 教师端本机：直接写自己的库（更快，也不绕网络）
    # ★ 4.0 把讲题**合并进教师端**了 —— 讲题窗口与教师端是**同一个进程**，
    #   所以这里直接写库即可（不需要再绕回环 TCP）。
    if kstate.STATE.mode == "teacher":
        from . import teacher as teacher_router
        d = teacher_router.db()
        # ★ 6.2.2 下发门禁：必须先「上课」并选定模式（单班授课 / 混班练习）。
        #   没上课时 classroom_scope 是空的，成绩会落进"不属于任何一堂课"的
        #   真空区（下课归档打包不到、课中统计也看不见）——直接拦住。
        _sess = d.session() or {}
        if not int(_sess.get("started_at") or 0):
            return JSONResponse(
                status_code=400,
                content=ApiFail(error=ApiError(
                    code="NO_SESSION",
                    message="还没开始上课：请先在顶栏点「上课」，"
                            "选择「单班授课」或「混班练习」，再下发题目。")).model_dump())
        # ★ 4.2.3 上课时选了班 → 下发自动带上这个班（分发只发给本班学生）。
        #   混班练习会话 klass 为空 → 保持"全部班级"= 全体混班学生。
        if not klass:
            try:
                klass = str(_sess.get("klass") or "")
            except Exception:                             # noqa: BLE001
                klass = ""
        auto_sec = 0
        try:
            from src import bank
            auto_sec, _op, _ch = bank.time_plan(clean, d.timer_presets())
        except Exception:
            auto_sec = 0
        try:
            saved = d.assign_set(
                clean, klass,
                duration if duration is not None else auto_sec,
                auto_sec=auto_sec,
            )
        except Exception as e:                       # noqa: BLE001
            return JSONResponse(
                status_code=400,
                content=ApiFail(error=ApiError(
                    code="ASSIGN_FAILED",
                    message="下发失败：%s" % e)).model_dump())
        msg = "已下发 %d 道题" % len(saved)
        # 班级名可能自带「班」字，避免拼出「初二3班 班」。
        k = klass if klass.endswith(("班", "年级")) else klass + " 班"
        msg += "（%s）" % k if klass else "（全部班级）"
        msg += "：学生各自做完各自恢复，全班做完自动结束。"
        cur = d.assign_get() or {}
        # ★ 5.1.2：讲题页这条路（/api/assign/set，UI 实际用的就是它）原来**不发事件**，
        #   顶栏胶囊和学生端都要等轮询。5.0.8 只给 /teacher/assign 补了事件，
        #   而那条路径没有调用方 —— 等于没修。这里补上。
        try:
            from .. import events as kevents
            kevents.notify_threadsafe({
                "type": "assign", "ids": saved, "klass": klass,
                "duration_sec": int(cur.get("duration_sec") or 0),
                "deadline_ts": float(cur.get("deadline_ts") or 0),
                "auto_sec": int(cur.get("auto_sec") or 0),
                "on_expire": cur.get("on_expire") or "none",
                "server_now": time.time(),
                "assign": cur,
            })
        except Exception:
            pass
        return {"ok": True, "data": {"ids": saved, "klass": klass, "message": msg,
                                     "duration_sec": int(cur.get("duration_sec") or 0),
                                     "deadline_ts": float(cur.get("deadline_ts") or 0),
                                     "auto_sec": int(cur.get("auto_sec") or 0),
                                     "assign_ts": float(cur.get("ts") or 0),
                                     "server_now": time.time()}}

    # 讲题端（独立进程）：回环发给本机的教师端
    rep = _send_to_teacher({"type": "assign_set", "magic": netproto.MAGIC,
                             "ids": clean, "klass": klass,
                             **({"duration": duration} if duration is not None else {})})
    if not rep.get("ok"):
        return JSONResponse(
            status_code=400,
            content=ApiFail(error=ApiError(
                code="NO_TEACHER",
                message="没能连上教师端服务。\n\n"
                        "请先打开教师端主界面（它在后台负责把题目发给学生），"
                        "再点「下发本题给全班」。")).model_dump())
    return {"ok": True, "data": {"ids": clean, "klass": klass,
                                 "message": "已下发 %d 道题" % len(clean),
                                 "duration_sec": int(rep.get("duration_sec") or 0),
                                 "deadline_ts": float(rep.get("deadline_ts") or 0),
                                 "auto_sec": int(rep.get("auto_sec") or 0),
                                 "assign_ts": float(rep.get("assign_ts") or 0),
                                 "server_now": float(rep.get("server_now") or 0)}}


@router.post("/assign/clear", response_model=ApiOk)
def assign_clear() -> dict:
    """结束下发：学生端下次轮询就恢复普通题目列表。"""
    if kstate.STATE.mode == "teacher":
        from . import teacher as teacher_router
        try:
            teacher_router.db().assign_clear()
        except Exception as e:                       # noqa: BLE001
            return JSONResponse(
                status_code=400,
                content=ApiFail(error=ApiError(
                    code="ASSIGN_FAILED",
                    message="结束下发失败：%s" % e)).model_dump())
        # ★ 5.1.2：清下发同样要广播，否则顶栏胶囊和倒计时要等下一轮轮询才消失
        try:
            from .. import events as kevents
            kevents.notify_threadsafe({
                "type": "assign", "ids": [], "klass": "",
                "duration_sec": 0, "deadline_ts": 0, "auto_sec": 0,
                "on_expire": "none", "server_now": time.time(),
                "assign": {"ids": [], "done": 0, "total": 0, "ts": 0},
            })
        except Exception:
            pass
        return {"ok": True, "data": {"message": "已结束下发，学生端题目栏恢复成普通样式"}}

    rep = _send_to_teacher({"type": "assign_clear", "magic": netproto.MAGIC})
    if not rep.get("ok"):
        return JSONResponse(
            status_code=400,
            content=ApiFail(error=ApiError(
                code="NO_TEACHER",
                message="没能连上教师端服务（教师端没开？）。")).model_dump())
    return {"ok": True, "data": {"message": "已结束下发，学生端题目栏恢复成普通样式"}}

# -*- coding: utf-8 -*-
"""身份登记 / 求指教 / 关于。

3.x 里这三件事都写在 Qt 界面里，直接调 `src.reporter`（后台线程发 UDP 广播
+ TCP 短连接）。4.0 的界面是 WebView，**不能**在浏览器里跑那套网络代码，
所以整体搬到内核，界面只发请求。

搬过来的三件事（文案与 3.x 一字不差，见 docs/4.0/03-文案基线.md）：

    · 启动时登记「班级 + 姓名」（两项必填；同机位每节课换人，不沿用上一位）；
    · 顶栏双击班级姓名可改（改了人还顺手清掉上一位的成绩记录）；
    · 「求指教」举手 / 撤回；老师开了「禁止请教」时按钮禁用并给原因；
    · 「设置」窗口 → 4.0 改叫「关于」（功能 / 使用方法 / 致谢 / 免责声明）。

**红线**（沿用 reporter 的设计）：教师端连不上时，除「求指教」外的接口
必须**立刻返回、不阻塞**——学生端不能因为老师没开机而卡住。

唯一例外是「求指教」：它必须等一个真实的发送结果，学生才知道到底有没有
发出去（3.x 用 done 回调异步通知，这里改成同步等，带超时）。
"""
import os
import threading

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .. import state as kstate
from ..schemas import (AboutData, ApiError, ApiFail, ApiOk, HelpBody,
                       HelpStateData, ProfileBody, ProfileData, ProfileSave)

router = APIRouter(prefix="/api", tags=["profile"])

# 求指教的本地状态。reporter 内部也有一份（_help_open / _ban_help），
# 这里再存一份，是为了让「刚点完按钮」这一瞬间的界面反馈不用等网络往返。
_HELP = {"on": False, "ban": False, "at": 0.0}
_watch_started = False


def _fail(code: str, message: str, status: int = 400) -> JSONResponse:
    """统一错误信封。code 让前端知道该清空哪个输入框。"""
    return JSONResponse(
        status_code=status,
        content=ApiFail(error=ApiError(code=code, message=message)).model_dump(),
    )


# ---------------------------------------------------------------- 教室呼叫轮询
def _on_help(st: str) -> None:
    """老师端的应答里带着当前求助状态（open / closed）。"""
    _HELP["on"] = (st == "open")
    # 这个回调**每次成功轮询**都会跑一次 —— 正好当"教师端现在在线"的信号，
    # 趁机把之前发不出去的回执补发出去（断网时本地记待发，恢复后补发）。
    try:
        from . import call as call_router
        call_router.flush_pending()
    except Exception:
        pass


def _on_ban(on: bool) -> None:
    """老师开了「禁止请教」→ 求指教按钮要禁用并说明原因。"""
    _HELP["ban"] = bool(on)


def _on_assign(assign, server_now=None) -> None:
    """老师下发的题目（3.x 的 on_assign 回调，之前传的是 None → 白丢一个功能）。

    3.x 的语义：
      · 有 ids → 学生端题目栏**只显示**这批题（老师讲完当堂要做的）；
      · None  → 没有下发，或这批题这位同学已经全部做满分了 → 恢复普通列表。
    """
    try:
        from . import assign as assign_router
        assign_router.set_current(assign, server_now or 0)
    except Exception:
        return
    # 推给前端：题目栏立刻变成"只显示下发的题"，不用等下一次拉取
    try:
        from .. import events as kevents
        cur = assign_router.current()
        kevents.notify_threadsafe({"type": "assign", "assign": cur})
    except Exception:
        pass


def start_watch() -> None:
    """启动教室呼叫轮询。

    这个线程是 3.x ``reporter.start_call_watch`` 的 4.0 版：学生端**只做出站
    短连接**（不开监听端口，机房防火墙拦不进来），每 2.5 秒取一次。

    三个回调各管一件事：
        on_calls —— 老师点名 / 指导 / 回复 → 交给 core.routers.call 处理
        on_help  —— 求助状态回执（open / handled）
        on_ban   —— 老师是否开了「禁止请教」
    """
    global _watch_started
    if _watch_started:
        return
    # ★ 没登记班级姓名就不连教师端（见 src/reporter.has_identity）：
    #   登记那一刻本模块会再调一次 start_watch，那时才真正开始轮询。
    try:
        from src import reporter as _rep
        if not _rep.has_identity():
            return
    except Exception:
        pass
    _watch_started = True
    try:
        from src import reporter
        # ★ 相对导入要用 `from . import call`（profile.py 本身就在 routers 包里），
        #   写成 `from .routers import call` 会抛 ImportError 被下面的 except 吞掉，
        #   结果就是**轮询线程根本没起来** —— 老师点名学生端一点反应都没有。
        from . import call as call_router
        # ★ on_assign 之前是 None —— 老师「下发本题给全班」后学生端压根不领取，
        #   题目栏还是普通列表。现在接回去了（3.x 同一口径）。
        # ★ 5.4.0：不再传 on_content —— 题库热更新随内容服务下线，
        #   学生端题库来自本机安装目录，不跟教师端版本。
        reporter.start_call_watch(call_router.on_calls, on_help=_on_help,
                                 on_assign=_on_assign, on_ban=_on_ban)
    except Exception:
        # 兜住一切，但**要说出来**：静默失败会让人以为"老师那边没发"
        import logging
        logging.getLogger("xk.core").warning(
            "教室呼叫轮询启动失败，求指教与老师呼叫将不可用", exc_info=True)


def _status() -> dict:
    """教师机连接状态（3.x reporter.status_text 的同一口径）。"""
    try:
        from src import reporter
        text = reporter.status_text()
    except Exception:
        text = "未找到教师机（单机模式，做题不受影响）"
    return {
        "status": text,
        "connected": text.startswith("已连接"),
        "ban": bool(_HELP["ban"]),
    }


# ---------------------------------------------------------------- 身份
@router.get("/profile", response_model=ApiOk)
def profile() -> dict:
    """当前登记的身份（班级 / 姓名）+ 教师机连接设置。"""
    try:
        from src import reporter
        s = reporter.load()
    except Exception:
        s = {}
    klass = (s.get("klass") or "").strip()
    student = (s.get("student") or "").strip()
    st = _status()
    try:
        from src import netproto
        port = int(s.get("port") or 0) or netproto.DEFAULT_PORT
    except Exception:
        port = 0
    return {"ok": True, "data": ProfileData(
        klass=klass,
        student=student,
        has_identity=bool(klass and student),
        enabled=bool(s.get("enabled", True)),
        teacher_status=st["status"],
        teacher_connected=st["connected"],
        host=(s.get("host") or "").strip(),
        port=port,
    ).model_dump()}


def _seat_info_from_rep(rep: dict | None) -> dict:
    """从教师端 roster_check_ack 取「我的机号」（P2-2：名单优先，IP 兜底）。

    旧内核没有这两个字段时返回空值，学生端按老文案显示即可，不会挡登记。
    """
    rep = rep if isinstance(rep, dict) else {}
    src = str(rep.get("seatSource") or "").strip()
    if src not in ("roster", "ip"):
        src = ""
    try:
        no = int(rep.get("seatNo") or 0)
    except (TypeError, ValueError):
        no = 0
    if not 1 <= no <= 99:
        no = 0
        src = ""
    return {"seatNo": no or None, "seatSource": src}


def _roster_gate(k: str, n: str, extra: dict | None = None):
    """名单闸门：这次登记要不要放行。

    ``extra`` 传入字典时顺带写入 P2-2 机号信息；不改返回值，老调用点不受影响。

    返回 ``(allowed, status, message)``：
      ok         在名单里
      no_roster  该班还没有名单（老师没导入）→ **自动降级放行**
      unknown    有名单但没这个人 → 严格模式下拒绝
      unreachable 连不上教师机 → **自动降级放行**
      offline    离线版 → 不校验（它本来就没有教师端）

    ★ 降级必须是"自动 + 可见"：教师端已经导入过名单却连不上，说明是网络问题，
      不能让全班堵在登记页；但 student 端要把"这次没验"明确显示出来。
    """
    if os.environ.get("XK_OFFLINE") == "1":
        return True, "offline", ""
    from src import reporter
    try:
        rep = reporter.roster_lookup(k, n)
    except Exception:
        rep = None
    if not rep:
        return True, "unreachable", "暂时连不上教师机"
    if extra is not None:
        extra.update(_seat_info_from_rep(rep))
    status = str(rep.get("status") or "unknown")
    strict = bool(rep.get("strict", True))
    cur = str(rep.get("current") or "").strip()
    if status == "ok":
        return True, "ok", ""
    if status == "wrong_class":
        # ★ 5.0.5：正在上课时，"填的班级"必须等于"这堂课上的班级"。
        #   这一条与名单无关：教室不对，人就不该进来（严格模式下直接拒）。
        msg = ("现在上的是 %s 班的课，你填的是 %s 班。请改班级，或举手问老师。"
               % (cur or "？", k or "？"))
        if strict:
            return False, "wrong_class", msg
        return True, "wrong_class", msg + "（老师已关闭严格校验，先放行）"
    if status == "wrong_seat":
        # ★ 5.0.7：座位由老师指定 → 坐错机器就回自己座位（不是"申请换座"，
        #   学生无权自己决定坐哪儿）。取不到自己座位时给一句可执行的下一步。
        seat = str(rep.get("seat") or "").strip()
        occ = str(rep.get("occupant") or "").strip()
        mine = str(rep.get("mine") or "").strip()
        msg = ("%s 号机是 %s 的位置。" % (seat, occ)) if occ else \
            ("这台是 %s 号机，不是你的座位。" % seat)
        msg += ("你的座位是 %s 号，请到 %s 号机登记。" % (mine, mine)) if mine else \
            "请举手让老师给你指定座位。"
        if strict:
            return False, "wrong_seat", msg
        return True, "wrong_seat", msg + "（老师已关闭严格校验，先放行）"
    if status == "no_roster":
        return True, "no_roster", "这个班还没导入名单"
    if status == "unknown":
        if strict:
            return False, "unknown", "%s 班的名单里没有「%s」" % (k, n)
        return True, "unknown", "不在名单里（老师已关闭严格校验）"
    return True, status, ""


@router.post("/profile/check", response_model=ApiOk)
def check_profile(body: ProfileBody) -> dict:
    """登记弹窗的**边填边验**接口：只校验、不保存。

    前端在姓名输入停止 300ms 后调它，拿到 allowed/status 决定按钮能不能点。
    ★ 慢就慢在这儿：要等一次教师机往返（局域网 <10ms，连不上则按超时降级）。
    """
    from src import validate
    ok, k, n, tip = validate.check_identity(body.klass, body.student)
    if not ok:
        return {"ok": True, "data": {"allowed": False, "status": "invalid",
                                      "message": tip or "班级/姓名不合规"}}
    seat_info = {}
    allowed, status, message = _roster_gate(k, n, seat_info)
    return {"ok": True, "data": {"allowed": allowed, "status": status,
                                  "message": message, "klass": k, "student": n,
                                  **seat_info}}


@router.post("/profile", response_model=ApiOk)
def save_profile(body: ProfileBody) -> dict:
    """登记 / 修改班级与姓名，并可顺带设置教师机地址与上报开关。

    3.x 的口径（src/ui_qt/mainwin.py ask_identity）：
    · 两项都必填，班级纯数字、姓名纯汉字（src/validate.py 统一校验）；
    · 换了人就把上一位的成绩记录清掉，不额外弹窗问；
    · 保存后顺手 ping 一下教师端（后台，失败无所谓）。

    教师机地址（3.x 的「设置 → 网络设置」搬过来的）：留空 = 自动发现；
    手填后立即生效（set_target 会清掉自动发现的缓存）。
    """
    from src import reporter, store, validate

    if not (body.klass or "").strip() or not (body.student or "").strip():
        return _fail("EMPTY", "班级和姓名都要填。")

    ok, k, n, tip = validate.check_identity(body.klass, body.student)
    if not ok:
        # check_identity 只回一句提示，这里按"先班级后姓名"复判一次，
        # 好让前端知道该清空哪个输入框（3.x 分别弹「班级不合规」「姓名不合规」）
        ok2, kk = validate.check_class(body.klass)
        if not ok2:
            return _fail("CLASS_INVALID", kk)
        return _fail("NAME_INVALID", tip)

    # ★ 5.0.5 名单闸门：格式合规之后再对名单。同一个人原样保存不重复校验
    #   （否则老师中途导入名单、把某人漏了，他连"再点一次确定"都做不到）。
    prev0 = reporter.load()
    same_person = ((prev0.get("klass") or "").strip() == k
                   and (prev0.get("student") or "").strip() == n)
    allowed, status, why = _roster_gate(k, n)
    if not allowed:
        # ★ 同一个身份"原样再保存"时放行，是为了避免老师中途导入名单漏了他、
        #   他连再点一次确定都做不到。但**班级与当前课堂不符不在此列** ——
        #   那正是要拦的场景，同一身份反复保存也必须挡住（否则一直在错班里）。
        # 这两类是"位置/教室不对"，不是"名单漂移"，不享受同人豁免：
        # 只要人坐错了地方，反复保存也要挡住，否则一直在错的位置上课。
        if same_person and status not in ("wrong_class", "wrong_seat"):
            pass
        else:
            code = {"wrong_class": "WRONG_CLASS",
                    "wrong_seat": "WRONG_SEAT"}.get(status, "NOT_IN_ROSTER")
            return _fail(code, why or ("信息与名单/座位不符"))

    prev = reporter.load()
    prev_k = (prev.get("klass") or "").strip()
    prev_n = (prev.get("student") or "").strip()
    changed = False
    cleared = 0
    try:
        changed = bool(store.count()) and (k != prev_k or n != prev_n)
    except Exception:
        changed = False
    # ★ 2026-11-13：同机位换人要把上一位的计时起点一起清掉。
    #   不能只看 store.count()——上一位可能「打开过题但没判分」，
    #   成绩库是空的、Timer 里却留着起点，下一位一判分就继承虚高用时。
    if k != prev_k or n != prev_n:
        try:
            from core.services.exam import _timer
            _timer().clear_all()
        except Exception:
            pass
    if changed:
        try:
            cleared = int(store.clear_all() or 0)
        except Exception:
            cleared = 0
    reporter.save(klass=k, student=n, enabled=True)

    # 教师机地址 / 上报开关（留空 = 不改）
    if body.host is not None or body.port is not None or body.enabled is not None:
        host = (body.host or "").strip() if body.host is not None else (prev.get("host") or "")
        port = body.port if body.port is not None else prev.get("port")
        enabled = body.enabled if body.enabled is not None else bool(prev.get("enabled", True))
        reporter.save(host=host, port=port, enabled=bool(enabled))
        try:
            # 手填地址立即生效：清掉自动发现的缓存，下次发包直接打这个 IP。
            # ★ 端口必须一起传 —— set_target 只给 IP 时会用协议默认端口（19100）
            #   覆盖掉用户填的端口，教师端不在默认端口上就再也连不上。
            reporter.set_target(host, port) if host else reporter.set_target("")
        except Exception:
            pass

    try:
        reporter.ping()          # 顺带报个到（后台线程，失败无所谓）
    except Exception:
        pass
    # ★ 登记完成 = 从这一秒起才连教师端（4.0 的新口径）：
    #   原来学生端一启动就 ping/poll，未登记时用 Windows 用户名顶上，
    #   教师端会先出现一张"hpp"卡片，登记后又有「22 张三」——同一台机器两张卡。
    #   现在：登记前一个包都不发；登记后立刻开始发现教师机 + 呼叫轮询。
    try:
        reporter.start_auto()
    except Exception:
        pass
    try:
        start_watch()
    except Exception:
        pass
    message = ("已登记：%s %s（换了学生，已清空上一位的成绩记录）" % (k, n)
               if changed else "已登记：%s %s" % (k, n))
    return {"ok": True, "data": ProfileSave(
        klass=k, student=n, changed=changed, cleared=cleared,
        message=message).model_dump()}


# ---------------------------------------------------------------- 求指教
@router.get("/help", response_model=ApiOk)
def help_state() -> dict:
    """当前求助状态（按钮显示成「求指教」还是「已求助（点击取消）」）。"""
    start_watch()
    st = _status()
    data = HelpStateData(
        on=bool(_HELP["on"]),
        ban=bool(st["ban"]),
        status=st["status"],
        connected=bool(st["connected"]),
        message="",
    ).model_dump()
    # ★ 2026-11-12 加固：把「成绩送达」状态一起给界面。
    #   原来界面每 5 秒只问连接状态，poll 通了就显示已连接，成绩丢没丢没人知道。
    try:
        from src import reporter
        data.update(reporter.report_status())
    except Exception:
        pass
    return {"ok": True, "data": data}


@router.post("/help", response_model=ApiOk)
def help_request(body: HelpBody) -> dict:
    """「求指教」举手（on=True）/ 撤回（on=False）。

    on=True 时会**等**一个真实的发送结果（最多 5 秒）：学生点了"发送请教"
    之后必须知道到底有没有发出去，不能举着手等一节课。
    """
    from src import reporter

    start_watch()
    if not body.on:
        try:
            reporter.help_request(False)
        except Exception:
            pass
        _HELP["on"] = False
        st = _status()
        return {"ok": True, "data": HelpStateData(
            on=False, ban=bool(st["ban"]), status=st["status"],
            connected=bool(st["connected"]),
            message="已取消求助。").model_dump()}

    ev = threading.Event()
    box = {"ok": False}

    def _done(ok: bool) -> None:
        box["ok"] = bool(ok)
        ev.set()

    try:
        reporter.help_request(True, done=_done, qid=body.qid or 0,
                              qtext=body.text or "")
    except Exception as e:                       # noqa: BLE001 —— 兜住一切，别把界面带崩
        return _fail("HELP_FAILED", "求助未发出：%s" % e, status=200)

    ev.wait(5.0)
    sent = bool(box["ok"])
    _HELP["on"] = sent
    st = _status()
    if sent:
        msg = ("已向老师请教 %s，请稍候…" % (body.text or "")) if body.text \
            else "已向老师请教，请稍候…"
    else:
        msg = "求助未发出：没连上教师端（点顶部那行连接状态可手填教师机 IP）。"
    return {"ok": True, "data": HelpStateData(
        on=sent, ban=bool(st["ban"]), status=st["status"],
        connected=bool(st["connected"]), message=msg).model_dump()}


# ---------------------------------------------------------------- 关于
def _content_label() -> str:
    """本机这一份题库的版本名（形如 12-17 17:03）。

    两端取法不同：教师端问内容服务，学生端读开机同步落盘的
    content_version.json。取不到就返回空串，「关于」窗口自己退回显示指纹。
    """
    svc = getattr(kstate.STATE, "content_service", None)
    if svc is not None:
        try:
            lab = str(svc.info().get("label") or "")
            if lab:
                return lab
        except Exception:  # noqa: BLE001
            pass
    try:
        from src import content_sync
        return content_sync.local_label()
    except Exception:  # noqa: BLE001
        return ""


@router.get("/about", response_model=ApiOk)
def about() -> dict:
    """「关于」窗口的内容（4.0 里由「设置」改名而来）。

    正文沿用 3.x 的产品信息（src/version.py 是单一真源，两端共用），
    末尾补一段 4.0 的差异说明——3.x 的使用说明里有几处提到了 4.0 已经
    改掉的东西（练习盘 Z:、全部重做、设置窗口）。
    """
    from src import version

    info = version.version_info()
    offline = kstate.STATE.offline
    changes = (
        "【离线版说明】\n"
        "· 不登记班级姓名，不联网、不连接教师机；\n"
        "· 成绩只保存在本机 XKPracticeOffline 目录，与联网学生端互不影响；\n"
        "· 需要把练习结果带到学校时，用「导出成绩」生成 .json 交给老师导入。"
        if offline else
        "【4.0 变化】\n"
        "· 原来的「设置」窗口改叫「关于」，并去掉「使用方法」一页"
        "（现在只有 功能 / 致谢 / 免责声明）；\n"
        "· 「素材自检」「使用助手」本版本不再提供；\n"
        "· 练习盘（Z:）暂未启用，素材直接在本机工作目录打开，操作与判分不受影响；\n"
        "· 「全部重做」按题改为「重置本题」，换人请在左下角双击班级姓名重新登记。")
    return {"ok": True, "data": AboutData(
        app="信考练习离线版" if offline else info["app"],
        version=(os.environ.get("XK_APP_VERSION") or kstate.API_VERSION) if offline else kstate.API_VERSION,
        kernel_version=info["version"],
        api_version=kstate.API_VERSION,
        contact=info["contact"],
        office=info["office"],
        disclaimer=version.OFFLINE_DISCLAIMER if offline else info["disclaimer"],
        usage=info["usage"],
        features=version.OFFLINE_FEATURES if offline else info["features"],
        thanks=info["thanks"],
        changes=changes,
        bank_name=kstate.STATE.bank_name,
        bank_total=kstate.STATE.bank_total,
        content_label=_content_label(),
    ).model_dump()}


# ---------------------------------------------------------------- 运行诊断包
def _role() -> str:
    """这个内核是哪一端。教师端 / 学生端 / 离线版。"""
    if str(getattr(kstate.STATE, "mode", "")) == "teacher":
        return "teacher"
    if bool(getattr(kstate.STATE, "offline", False)):
        return "offline"
    return "student"


@router.get("/diag/guard")
def diag_guard() -> dict:
    """学生端导出日志的门禁状态（进弹窗时先问一次，好显示还剩几次）。"""
    from src import support
    return {"ok": True, "data": support.status()}


@router.post("/diag/export")
def diag_export(body: dict) -> dict:
    """把运行环境、状态与两份日志打成一个 zip（6.1）。

    ★ 学生端要过邮箱门禁；教师端与离线版不过 ——
      课堂学生端是「乱点」的发生地，而离线版是个人在家用，
      要求邮箱等于把唯一能求助的出口也堵上了。
    """
    from src import diagbundle, support

    d = body or {}
    target = str(d.get("dir") or "").strip()
    if not target:
        return _fail("NO_DIR", "先选一个保存位置")

    role = _role()
    if role == "student":
        g = support.verify(str(d.get("email") or ""))
        if not g.get("ok"):
            if g.get("error") == "LOCKED":
                return _fail("LOCKED", "输错次数太多，请 %d 秒后再试"
                             % int(g.get("remain") or 0))
            return _fail("BAD_EMAIL", "邮箱不对，还可以再试 %d 次"
                         % int(g.get("left") or 0))

    try:
        out = diagbundle.export(role, target)
    except ValueError as e:
        return _fail("BAD_DIR", str(e))
    except Exception as e:  # noqa: BLE001
        return _fail("EXPORT_FAILED", "%s: %s" % (type(e).__name__, e))
    return {"ok": True, "data": out}

# -*- coding: utf-8 -*-
"""学生端：把判分结果报给教师端（B 方案 · 结果汇总）+ 教室呼叫。

**本模块的设计红线：学生端绝不因教师端而变慢或卡死。**
具体做法，五条：
1. 判定结果的上报、教室呼叫的轮询/求助，全部走**后台线程**，UI 线程一次都不等网络；
2. 所有 socket 都有短超时（见 netproto.TIMEOUT / POLL_TIMEOUT），教师机不开就立刻放弃；
3. 教师机地址只解析一次并缓存，广播找不到就用手填 IP；都找不到 →
   标记"未连接"，之后每次判分只做一次极短的失败探测，不做重试风暴；
4. 任何异常都被吞掉并转成"未连接"状态，绝不冒泡到判分流程；
5. **教室呼叫也全是学生端出站**（轮询），学生机不开监听端口 ——
   机房里"入站被防火墙拦"是头号故障，出站则从来是通的。

学生在家连不上教师端时，本模块**什么都不做**（按要求：不留存、不补报），
练习、判分、彩蛋、成绩记录全部与原来完全一致。
"""
import json
import os
import threading
import time
import uuid
from pathlib import Path

from . import auth_session, config, diaglog, netproto, util

_SETTINGS = "monitor.json"
_lock = threading.Lock()
# 已解析到的教师端地址；None = 还没找过，False = 找过但没找到
_target = None
_last_try = 0.0
_RETRY_GAP = 30.0      # 找过一次失败后，至少隔这么久再广播一次
_searching = False     # 正在查找（供界面显示"正在查找…"，不阻塞）
_auto_started = False  # 后台自动查找线程是否已起
_AUTO_GAP = 8.0        # 找不到时的重试间隔（秒）
_AUTO_KEEP = 60.0      # 已连上时的保活间隔（秒）

# ★ 最近一次**真正收到教师端回复**的时间（2026-11 机房反馈：
#   "教师端关了再开，学生端一直显示未联机"）。
#   之前 `status_text()` 只要地址缓存还在就说"已连接"——教师端关掉一小时、
#   甚至教师机换了台机器，学生端都还挂着"已连接"；反过来界面只在启动时读一次
#   状态，教师端后来开机了也不刷新，就一直"未连接"。
#   现在统一按"最近 20 秒内有没有真的收到回包"判定（呼叫轮询每 2.5 秒一次，
#   正常在线时这个值会一直被刷新）。
_last_ok = 0.0
ONLINE_HOLD = 20.0     # 秒：超过这么久没回包就算掉线

# ---- 教室呼叫（学生端侧）----
_watch_started = False   # 呼叫轮询线程是否已起
_help_open = False       # 本机当前是否处于"已求助"状态（供界面按钮显示）
_ban_help = False        # 老师是否开了「禁止请教」
_race = {"on": False}    # 小组竞赛面板（老师开开关后每次轮询带回来）
_points = 0              # 本堂积分：每轮下发题全部满分 +1（4.3.1）
_pet = {}                # 5.3.1 宠物钱包（poll_ack 带回）
_pet_celebrations = []   # 5.3.1 最近全班祝贺
_pet_seen = 0            # 已消费的祝贺最大 id
_task_settles = []       # ★ 5.8.7 待播报的任务结算（完成/截止）
_feature_cache = {}      # ★ 5.8.4：任务/商店/羁绊只读快照（2 秒 TTL，见 feature_info）
_feature_ts = 0.0
_last_poll = 0.0         # 最近一次成功轮询的时间（诊断用）
_last_help_sent = 0.0    # 最近一次发出求助的时间（诊断用）
_cver = ""               # ★ 5.10 本机开机同步到的题库版本
_cver_ts = 0.0           #    上次读文件的时间（30 秒缓存，别每 2.5 秒读盘）

# ---- 成绩待发队列（2026-11-12 机房故障加固）--------------------------
# 原来「一次判分只发一次、失败静默放弃」：教师机瞬时忙 / 1.5s 超时 / 写库
# 报错，成绩就永久丢了，而 2.5 秒的 poll_ack 照样把两端状态灯点绿。
# 现在先落盘再发，只有收到业务 ack 才删；连上后由轮询顺手补发。
_PEND = []
_PEND_LOCK = threading.Lock()
_PEND_FILE = "pending_reports.json"
_last_report_ok = 0.0    # 最近一次成绩确认送达
_last_report_fail = 0.0  # 最近一次成绩发送失败

# ---- P0-3：教师端下发的会话票据 --------------------------------------
# 票据随 roster_check_ack / poll_ack 下发，学生端用它给 report / pet_op
# 签名。票据本身也会写进待发队列的报文里，重启后补发仍能验签。
_session = {}


def _remember_session(rep):
    """从轮询/登记回包里取出会话票据并缓存。"""
    global _session
    if not isinstance(rep, dict):
        return
    sess = rep.get("session")
    if not isinstance(sess, dict):
        return
    if not sess.get("ticket") or not sess.get("salt"):
        return
    _session = {"ticket": sess["ticket"], "salt": sess["salt"],
                "exp": int(sess.get("exp") or 0)}


def _attach_auth(payload, fields_fn):
    """给写操作附上票据与报文摘要；没有票据就保持旧版报文形状（灰度）。"""
    if not _session.get("ticket") or not _session.get("salt"):
        return payload
    payload["ticket"] = _session["ticket"]
    payload["sig"] = auth_session.sign(_session["salt"], fields_fn(payload))
    return payload


def _pend_path():
    try:
        return config.user_dir() / _PEND_FILE
    except Exception:
        import tempfile
        return Path(tempfile.gettempdir()) / ("xk_" + _PEND_FILE)


def _pend_load():
    """启动时把上次没发出去的成绩读回来（跨重启不丢）。"""
    global _PEND
    try:
        p = _pend_path()
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                _PEND = [d for d in data
                         if isinstance(d, dict) and d.get("rid")]
    except Exception:
        _PEND = []


def _pend_save():
    try:
        _pend_path().write_text(
            json.dumps(_PEND[-200:], ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _pend_add(payload):
    with _PEND_LOCK:
        if any(d.get("rid") == payload.get("rid") for d in _PEND):
            return
        _PEND.append(payload)
        if len(_PEND) > 200:          # 极端情况下别把磁盘写爆
            del _PEND[:-200]
        _pend_save()


def _pend_drop(rid):
    with _PEND_LOCK:
        n = len(_PEND)
        _PEND[:] = [d for d in _PEND if d.get("rid") != rid]
        if len(_PEND) != n:
            _pend_save()


def _pend_snapshot():
    with _PEND_LOCK:
        return list(_PEND)


def report_status():
    """给界面/诊断用：还有几条没送达、最近一次成功/失败时间。"""
    return {"pending": len(_pend_snapshot()),
            "last_ok": int(_last_report_ok or 0),
            "last_fail": int(_last_report_fail or 0)}


def settings_path():
    return config.user_dir() / _SETTINGS


def load():
    """读本机监控设置；不存在或损坏都返回默认值。"""
    f = settings_path()
    return util.load_json(f) if f.exists() else {}


def save(**kv):
    """合并写入监控设置。"""
    obj = load()
    obj.update(kv)
    util.save_json(settings_path(), obj)
    return obj


def klass():
    """班级（学生端启动时弹窗填写，存 monitor.json 的 klass 字段）。"""
    return (load().get("klass") or "").strip()


def student_name():
    """上报用的学生标识：设置里的姓名 → Windows 登录用户名 → 计算机名。"""
    s = load()
    v = (s.get("student") or "").strip()
    if v:
        return v
    for env in ("USERNAME", "USER"):
        v = os.environ.get(env, "").strip()
        if v:
            return v
    try:
        import socket
        return socket.gethostname()
    except Exception:
        return "未知"


def host_name():
    """机器名/座位号（教师端用来区分同一姓名在不同机位的情况）。"""
    try:
        import socket
        return socket.gethostname()
    except Exception:
        return ""


def enabled():
    """是否启用上报。默认开启（机房里教师端在就自动生效）。"""
    return bool(load().get("enabled", True))


def preset():
    """程序目录里的 ``teacher.json``（可选，机房批量部署用）。

    为什么需要它：机房装了极域/红蜘蛛等电子教室软件时，学生机的**UDP 广播
    可能被限制**（电子教室有"限制网络/只允许与教师端通信"的功能），广播发现
    会失效。这时最靠谱的办法是由老师把教师机地址**直接发到学生机上**——
    用电子教室自带的"文件分发"把一份 teacher.json 发到每台学生机的安装目录即可。

    格式：``{"host": "192.168.1.10", "port": 19100}``
    """
    import sys
    from pathlib import Path
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    f = base / "teacher.json"
    return util.load_json(f) if f.exists() else {}


def manual_host():
    """手填的教师机 IP（广播找不到时的兜底）。

    优先级：**程序目录 teacher.json（老师批量下发）> 本机设置里手填的**。
    """
    v = (preset().get("host") or "").strip()
    if v:
        return v
    return (load().get("host") or "").strip()


def teacher_port():
    """教师端端口：teacher.json → 本机设置 → 协议默认。

    注意别叫 ``port()``：``resolve()`` 里会写 ``port = ...`` 局部变量，
    同名会让这一行变成 UnboundLocalError。
    """
    for v in (preset().get("port"), load().get("port")):
        try:
            if v:
                return int(v)
        except Exception:
            continue
    return netproto.DEFAULT_PORT


def set_target(host, port=None):
    """手动指定教师机（同时清掉自动发现的缓存）。"""
    global _target, _last_ok
    with _lock:
        _target = (host.strip(), port or netproto.DEFAULT_PORT) if host else None
        _last_ok = 0.0          # 换了地址，"上次成功"就不再作数
    if host:
        save(host=host.strip(), port=port or netproto.DEFAULT_PORT)


def last_host():
    """上次成功连上的教师机 IP（机房教师机 IP 通常固定，记住它比每回广播可靠）。"""
    return (load().get("last_host") or "").strip()


def _remember(got):
    """连上了就记住地址，下次启动先直连它（不依赖广播）。"""
    if got:
        try:
            save(last_host=got[0], port=got[1])
        except Exception:
            pass


def resolve(force=False):
    """解析教师端地址 (ip, port)；解析不到返回 None。

    顺序：**手填 IP → 上次连过的教师机 → UDP 广播**。

    为什么"上次连过"排在广播前面：广播依赖默认路由挑网卡，机房机器常因
    虚拟网卡/多网卡发错网，且容易被防火墙拦；而教师机 IP 在机房里基本固定，
    直连一次只要几十毫秒，命中率远高于广播。手填是老师明确指定的，最优先。

    网络动作都在**锁外**做：整段探测最长可到 1～2 秒，持锁会把判分线程卡住。

    ★★ 手填 IP 时**不走 30 秒退避**（2026-11 修）：
      原来探测失败会把 ``_target`` 置成 False，紧接着的 30 秒里
      ``resolve()`` 直接返回 None —— 教室呼叫的轮询线程（每 2.5 秒问一次
      "老师有没有找我"）整整 30 秒收不到任何东西，老师点名 students 端
      完全没反应。教师机正忙着写 60 个人的成绩时，一次 ping 超时就会触发。
      用户手填了 IP 就等于明确指定，探测失败也要继续试（只是慢一点）。
    """
    global _target, _last_try, _searching, _last_ok
    manual = manual_host()
    with _lock:
        if _target and not force:
            return _target
        now = time.time()
        if (not force and _target is False and now - _last_try < _RETRY_GAP
                and not manual):
            return None
        _last_try = now
        _searching = True
    try:
        got = None
        port = teacher_port()
        # 1) 手填 IP（老师明确指定）—— 用正常超时（1.5s），不是探测用的
        #    短超时（0.4s）：教师机正在写库时一次 ping 会被 0.4 秒掐掉，
        #    白白把"连上了"判成"没连上"。
        if manual and netproto.probe(manual, port, timeout=netproto.TIMEOUT):
            got = (manual, port)
        # 2) 上次连过的教师机
        if not got:
            lh = last_host()
            if lh and netproto.probe(lh, port, timeout=netproto.TIMEOUT):
                got = (lh, port)
        # 3) UDP 广播（多网卡逐个发，见 netproto._broadcast_targets）
        if not got:
            got = netproto.discover()
        if got:
            mark_ok()               # 探测到教师端 = 真的在线
        with _lock:
            _target = got or False
            if not got:
                _last_ok = 0.0      # 找不到就别再挂着"已连接"
        _remember(got)
        return got
    finally:
        with _lock:
            _searching = False


def roster_lookup(klass_name, student, timeout=0.8):
    """问教师机：这个人在这班的名单里吗？

    返回教师端的应答 dict（``{"status": "ok|unknown|no_roster", "strict": bool}``），
    **连不上就返回 None** —— 调用方据此走"降级放行"，绝不能让登记卡在这儿。

    为什么不复用 resolve() 的完整发现流程：那个最长要等一轮 UDP 广播（1.2s），
    而这里是被输入防抖触发的。优先用已经解析好的 _target；没有才现找一次。
    """
    global _target
    t = _target if isinstance(_target, tuple) else None
    if not t:
        got = resolve()
        t = got if isinstance(got, tuple) else None
    if not t:
        return None
    try:
        rep = netproto.send_report(
            t[0],
            {"type": "roster_check", "magic": netproto.MAGIC,
             "klass": str(klass_name or "").strip(),
             "student": str(student or "").strip()},
            port=t[1], timeout=timeout)
    except Exception:
        return None
    if isinstance(rep, dict):
        _remember_session(rep)
    return rep if isinstance(rep, dict) else None


def has_identity():
    """学生是否**已登记**班级 + 姓名。

    ★ 4.0 起"登记后才连教师端"（2026-11 机房实测的重复卡片问题）：
      学生端一启动就 ping/poll，此时还没登记，``student_name()`` 会退回
      Windows 用户名（如 ``hpp``）→ 教师端先记下一张无名卡片；学生登记完
      又出现一张「22 张三」—— 同一台机器两张卡同时"在线"，老师以为多了台机器。
      3.x 是在教师端做同机去重的补丁，4.0 从源头解决：没登记就**根本不连**。
    """
    try:
        return bool(klass() and (load().get("student") or "").strip())
    except Exception:
        return False


def start_auto():
    """启动后台**持续**查找教师机。这是学生端的默认行为，不用点按钮。

    · 找不到 → 每 8 秒重试一次（广播或直连上次地址），教师端后来才开也能自动连上；
    · 已连上 → 每 60 秒探一次保活，教师端重启/换 IP 后能自动重连。

    全程后台线程 + 短超时，不影响做题与判分。重复调用只会起一个线程。
    ★ 没登记班级姓名时**不起线程**（见 has_identity）：登记完成由
      core/routers/profile.py 再调一次。
    """
    global _auto_started
    if not has_identity():
        return
    with _lock:
        if _auto_started:
            return
        _auto_started = True

    def _loop():
        while True:
            try:
                got = resolve(force=True)
                time.sleep(_AUTO_KEEP if got else _AUTO_GAP)
            except Exception:
                time.sleep(_AUTO_GAP)

    threading.Thread(target=_loop, daemon=True, name="xk-find-teacher").start()


def is_searching():
    with _lock:
        return _searching


def status_text(probe=False):
    """显示连接状态。

    **默认不发广播**：本函数会被界面（关于窗口/设置）直接调用，
    若每次都真去探测，界面会卡住一个广播超时那么久。故默认只读缓存；
    需要真的联网探测时显式传 ``probe=True``（对应"立即查找"按钮）。
    """
    if not enabled():
        return "未启用上报"
    if probe:
        t = resolve(force=True)
    else:
        t = _target or None
        if t is False:
            t = None
    if not t:
        if is_searching():
            return "正在查找教师机…"
        return "未找到教师机（单机模式，做题不受影响）"
    # ★ 有地址 ≠ 在线：地址是缓存的，教师端可能早就关了。
    #   真正作数的是"最近 Online_HOLD 秒内有没有收到回包"
    #   （呼叫轮询 2.5 秒一次，在线时这个时间戳一直在刷新）。
    if _last_ok and (time.time() - _last_ok) <= ONLINE_HOLD:
        return "已连接教师机 %s" % t[0]
    return "教师机未响应（正在重连…）"


def report(qid, subject, score, total, detail=None):
    """上报一次判分结果。**立即返回**，实际发送在后台线程。

    ``detail`` 用判分时存的那个字典（含 failed_ops / failed_items / qtitle / seconds）。

    ``failed_items`` 是**带小题号**的结构化错误（新字段），教师端据此做
    「题目 → 小题 → 考点」三级薄弱考点排行；``failed_ops`` 是扁平算子名，
    保留给旧版教师端。``qtitle`` 是题面短标题，让老师知道是哪道题。
    """
    if not enabled():
        return
    # ★ 未登记班级姓名不上报（见 has_identity）：老师那边按"人"统计，
    #   拿 Windows 用户名充数只会生成一张假的"未登记学生"。
    if not has_identity():
        return
    detail = detail or {}
    payload = {
        "type": "report",
        "magic": netproto.MAGIC,
        "klass": klass(),
        "student": student_name(),
        "host": host_name(),
        "qid": qid,
        "subject": subject,
        "score": score,
        "total": total,
        "seconds": detail.get("seconds"),
        "failed_ops": detail.get("failed_ops") or [],
        "failed_items": detail.get("failed_items") or [],
        "qtitle": (detail.get("qtitle") or "").strip(),
        # 用过提示卡：教师端据此不给彩蛋星（与学生端不弹彩蛋窗同口径）
        "used_hint": bool(detail.get("used_hint")),
        "ts": int(time.time()),
        # 幂等键：补发时教师端据此去重（旧教师端不认这个字段，忽略即可）。
        "rid": "%s-%s-%d-%s" % (host_name(), qid, int(time.time()),
                                uuid.uuid4().hex[:8]),
    }
    _attach_auth(payload, auth_session.report_fields)
    # ★ 先落盘再发：判分本机照常出分，但成绩不会因为一次网络抖动永久丢失。
    _pend_add(payload)
    threading.Thread(target=_send, args=(payload,),
                     daemon=True, name="xk-report").start()


def _ensure_auth(payload, t):
    """后台补发时若还没有票据，先借一次轮询拿到，再给报文签名。"""
    if payload.get("type") != "report" or payload.get("ticket"):
        return
    try:
        rep = netproto.send_report(
            t[0], _me("poll"), port=t[1], timeout=netproto.POLL_TIMEOUT)
        _remember_session(rep)
        _attach_auth(payload, auth_session.report_fields)
        _pend_save()          # 把补签结果同步到待发队列文件
    except Exception:
        pass


def _ack_ok(rep, rid):
    """是否算「成绩已入库」。

    兼容旧教师端：升级前只回 {"type":"ack"} 不带 rid，那种也算成功（只是
    没有去重能力）；新教师端回带同值 rid 的 ack，或写库失败时回 error。
    """
    if not isinstance(rep, dict) or rep.get("type") != "ack":
        return False
    ack_rid = rep.get("rid")
    return not rid or not ack_rid or ack_rid == rid


def _send(payload):
    """后台发送一次；只有业务 ack 才算送达，否则保留待发队列并留日志。"""
    global _last_report_ok, _last_report_fail
    rid = str(payload.get("rid") or "")
    try:
        t = resolve()
        if not t:
            return
        _ensure_auth(payload, t)
        rep = netproto.send_report(t[0], payload, port=t[1])
        if _ack_ok(rep, rid):
            mark_ok()          # 真收到回包才算"在线"（见 _last_ok）
            _last_report_ok = time.time()
            if rid:
                _pend_drop(rid)
            return
        _last_report_fail = time.time()
        diaglog.log("report_failed", "rid=%s reply=%r" % (rid, rep))
    except Exception as e:
        _last_report_fail = time.time()
        diaglog.log("report_exception", "rid=%s err=%r" % (rid, e))


def flush_pending_reports(limit=5):
    """补发待发成绩；每次成功轮询后调，返回本次补发成功的条数。

    一次最多 limit 条，避免刚恢复连接时几十条一起挤过去。
    """
    pend = _pend_snapshot()
    if not pend:
        return 0
    ok = 0
    for payload in pend[:limit]:
        rid = str(payload.get("rid") or "")
        try:
            t = resolve()
            if not t:
                break
            _ensure_auth(payload, t)
            rep = netproto.send_report(t[0], payload, port=t[1])
            if not _ack_ok(rep, rid):
                break                 # 教师端还在忙，下轮再试
            _pend_drop(rid)
            mark_ok()
            ok += 1
        except Exception:
            break
    return ok


def mark_ok():
    """记一笔"刚刚收到教师端回包"。状态栏据此判在线，见 :data:`ONLINE_HOLD`。"""
    global _last_ok
    _last_ok = time.time()


def goodbye():
    """关软件前告诉教师端「我下线了」。

    ★ 为什么必须有（2026-11 机房反馈："学生端关了，教师端的卡片还一直显示在线"）：
      教师端的在线判据是 ``last_seen`` 在 15 分钟内（``ONLINE_WINDOW``）——
      这是为了扛住网络抖动。但学生**正常关机/关软件**时，如果不打声招呼，
      卡片就要再挂 15 分钟才变离线，老师会以为学生还在。
      发一条 ``bye``，教师端立刻把这个人标离线（学生端崩溃/被强杀时仍按 15 分钟窗口）。
    ★ 短超时（0.8s）+ 全程吞异常：关机路径上不能因为教师机没开就卡住退出。
    """
    try:
        if not enabled() or not has_identity():
            return
        t = resolve()
        if not t:
            return
        netproto.send_report(t[0], _me("bye"), port=t[1], timeout=0.8)
    except Exception:
        pass


def ping():
    """向教师端打一次招呼（用于"这个学生在不在线"的探测）。后台执行。

    ★ 未登记班级姓名时不发（见 has_identity）：否则教师端会按 Windows
      用户名先记一张"无名卡片"，登记完又出现一张，同一台机器两张卡在线。
    """
    if not enabled() or not has_identity():
        return
    payload = {"type": "ping", "magic": netproto.MAGIC,
               "klass": klass(), "student": student_name(), "host": host_name(),
               "ts": int(time.time())}
    threading.Thread(target=_send, args=(payload,),
                     daemon=True, name="xk-ping").start()


# ==========================================================================
# 教室呼叫（学生端）
# ==========================================================================
def content_version() -> str:
    """本机开机同步到的题库版本（30 秒缓存；没同步过返回空串）。"""
    global _cver, _cver_ts
    now = time.time()
    if _cver_ts and now - _cver_ts < 30:
        return _cver
    try:
        from src import content_sync
        _cver = content_sync.local_version()
    except Exception:            # noqa: BLE001
        _cver = ""
    _cver_ts = now
    return _cver


def _me(kind):
    """教室呼叫类消息的公共字段（身份三件套，教师端靠它认人）。

    ★ 5.10：带上本机同步到的题库版本。教师端拿它和本堂课钉住的版本比对，
    看板就能列出"还跑着旧题库"的机号 —— 不用学生自己说、也不用老师逐台查。
    """
    return {"type": kind, "magic": netproto.MAGIC,
            "klass": klass(), "student": student_name(),
            "host": host_name(), "ts": int(time.time()),
            "content_version": content_version()}


def start_call_watch(on_calls, on_help=None, on_assign=None, on_ban=None,
                     on_content=None):
    """启动后台轮询：老师有没有点我的名 / 有没有给我发指导 / 有没有下发题目。

    学生端**只做出站短连接**（见 netproto 模块注释），所以这里不需要开端口、
    也不需要教师端能反向连过来。老师点了名，学生端在 :data:`netproto.POLL_GAP`
    秒内收到并回调。

    ``on_calls`` / ``on_help`` / ``on_assign`` / ``on_ban`` / ``on_content``
    都在**后台线程**里被调用，界面层自己负责切回主线程。
    回调抛异常不影响轮询继续。

    ``on_assign(assign)`` 的 ``assign`` 是老师下发的题目：
    ``{"ids": [...], "done": n, "total": m}``；``None`` 表示没有下发
    （或这批题已经全部满分做完了 —— 此时学生端恢复普通题目列表）。

    ``on_ban(on)``：老师是否开了「禁止请教」（此时求指教按钮应禁用）。

    ``on_content(version)``：教师端内容包版本**变了**才回调（题库热更新）。
    学生端据此重拉索引 —— 否则新加的题、删掉的题在已运行的学生端上永远
    看不到（学生机常整节课不关机）。

    轮询用 ``resolve()``（读缓存）而不是 ``force=True``：地址由
    :func:`start_auto` 那个线程负责找，这里只是搭车，别重复广播。
    """
    global _watch_started
    with _lock:
        if _watch_started:
            return
        _watch_started = True
    _pend_load()          # 上次没发出去的成绩，重启后继续补

    def _loop():
        global _last_poll, _help_open, _ban_help, _points, _pet, _pet_celebrations, _pet_seen
        global _task_settles
        while True:
            try:
                if enabled():
                    t = resolve()
                    if t:
                        payload = _me("poll")
                        payload["pet_after"] = _pet_seen
                        rep = netproto.send_report(
                            t[0], payload, port=t[1],
                            timeout=netproto.POLL_TIMEOUT)
                        if isinstance(rep, dict) and rep.get("type") == "poll_ack":
                            _last_poll = time.time()
                            _remember_session(rep)   # P0-3：每轮换一张新票据
                            mark_ok()          # 轮询成功 = 教师端在线（状态栏的心跳）
                            # 连上了就顺手把之前没送达的成绩补发（每轮最多 5 条）
                            try:
                                flush_pending_reports()
                            except Exception:
                                pass
                            calls = rep.get("calls") or []
                            if calls and on_calls:
                                on_calls(calls)
                            st = rep.get("help") or ""
                            _help_open = (st == "open")
                            if on_help:
                                on_help(st)
                            if on_assign is not None:
                                # 每次轮询都回一次（下发状态可能刚被老师改掉），
                                # 界面自己比对新旧、没变就不重画。
                                # ★ 5.1.1：把教师机的当前时间一起带出去，
                                #   学生端倒计时靠它算时钟偏移
                                on_assign(rep.get("assign"),
                                          rep.get("server_now"))
                            rc = rep.get("race")
                            if isinstance(rc, dict):
                                global _race
                                _race = rc
                            try:
                                _points = max(0, int(rep.get("points") or 0))
                            except Exception:
                                _points = 0
                            # 5.3.1：宠物钱包 + 全班祝贺走同一趟轮询，不加端口
                            pv = rep.get("pet")
                            if isinstance(pv, dict):
                                _pet = pv
                            ce = rep.get("pet_celebrations") or []
                            if isinstance(ce, list) and ce:
                                _pet_celebrations = ce
                                try:
                                    _pet_seen = max(_pet_seen,
                                                    max(int(x.get("id") or 0) for x in ce))
                                except Exception:
                                    pass
                            # ★ 5.8.7：本轮任务的结算播报（完成 / 截止）。
                            #   教师端"取走即置已播"，这里只负责攒住，
                            #   等界面来收（界面可能还没起来，不能直接丢）。
                            ts_notice = rep.get("task_settle") or []
                            if isinstance(ts_notice, list) and ts_notice:
                                _task_settles.extend(
                                    [x for x in ts_notice if isinstance(x, dict)])
                            ban = bool(rep.get("ban_help"))
                            if ban != _ban_help:
                                _ban_help = ban
                                if on_ban:
                                    on_ban(ban)
                            # 内容包版本：每次都交给上层判断（它自己比对，
                            # 相同就零成本返回）。不能只在"变了"时回调 ——
                            # 上一次重拉如果因为教师端正在构建而失败，就再也
                            # 没有第二次机会了。
                            cv = str(rep.get("content_version") or "")
                            if cv and on_content:
                                try:
                                    on_content(cv)
                                except Exception:
                                    pass
            except Exception:
                pass
            time.sleep(netproto.POLL_GAP)

    threading.Thread(target=_loop, daemon=True, name="xk-call-watch").start()


def race_info():
    """小组竞赛面板数据（名次 + 本组错题）；老师没开时 on=False。"""
    return dict(_race or {"on": False})


def points_info():
    """本堂积分（满分完成下发题的轮数）；没上课 / 下课归档后是 0。"""
    return int(_points or 0)


def pet_info():
    """5.3.1 宠物钱包 + 已拥有宠物（教师端权威，随轮询带回）。"""
    out = dict(_pet or {})
    out.setdefault("wallet", {"points": 0, "shards": 0, "eggs": 0,
                              "drawCount": 0, "pityCount": 0,
                              "equippedPetId": ""})
    out.setdefault("owned", [])
    out.setdefault("config", {})
    return out


def pet_celebrations():
    """最近一次轮询带回的全班祝贺（10 秒由前端计时）。"""
    return list(_pet_celebrations or [])


def task_settles():
    """取走待播报的任务结算（★ 5.8.7）。

    取一次就清空：同一条结算只弹一次窗。教师端那边已经置 seen，
    所以即便这里丢了（进程被杀），也不会再来一遍 —— 宁可少弹不可重弹。
    """
    global _task_settles
    with _lock:
        out = list(_task_settles)
        _task_settles = []
    return out


def pet_op(action, **kwargs):
    """学生端宠物操作 → 教师端 TCP 小信令；同步等回包。

    与 call_ack 同通道，不新增端口；教师机不在线时立刻返回 offline，
    前端保留本地状态并提示，不会卡住做题界面。
    """
    if not enabled():
        return {"ok": False, "error": "OFFLINE"}
    try:
        t = resolve()
        if not t:
            return {"ok": False, "error": "OFFLINE"}
        payload = _me("pet_op")
        payload["action"] = str(action or "")
        for k, v in kwargs.items():
            if v is not None:
                payload[k] = v
        _attach_auth(payload, auth_session.pet_fields)
        # ★ 5.8.4（S9）：扣费类操作给更长超时。教师机在写库（一把锁）时 2 秒
        # 很容易不够——回包丢了学生会看到失败、再点一次就扣两次。读操作仍 2 秒，
        # 保证不在线时界面不被拖住。
        slow = ("draw", "buy", "shop_use", "train", "upgrade", "open_egg", "inherit")
        rep = netproto.send_report(t[0], payload, port=t[1],
                                   timeout=(6.0 if action in slow else 2.0))
        if isinstance(rep, dict) and rep.get("type") == "pet_ack":
            result = rep.get("result") or {}
            pv = rep.get("pet")
            if isinstance(pv, dict):
                global _pet
                _pet = pv
            # 写操作成功 → 作废只读快照（商品剩余次数 / 待用清单都变了）
            if isinstance(result, dict) and result.get("ok") \
                    and action != "feature_state":
                global _feature_ts
                _feature_ts = 0.0
            return result if isinstance(result, dict) else {"ok": True}
        if isinstance(rep, dict) and rep.get("type") == "error":
            return {"ok": False, "error": rep.get("reason") or "REMOTE"}
    except Exception:
        pass
    return {"ok": False, "error": "OFFLINE"}


def feature_info(ttl=2.0):
    """任务 / 商店 / 羁绊只读快照（★ 5.8.4 修复 S12）。

    以前 ``core/routers/pets.py::_feature_state`` 里 ``getattr(reporter,
    "feature_info")`` 永远取不到东西，于是每次 GET 商店 / 任务 / 羁绊都同步
    走一趟 TCP（超时 2 秒）—— 学生连点几个页签就把做题界面卡住。
    这里做 2 秒 TTL 的进程内缓存：一次页面渲染只发一次请求；
    兑换 / 使用 / 领奖后清缓存（见 :func:`pet_op`），不会读到过期余额。
    """
    global _feature_cache, _feature_ts
    now = time.time()
    if _feature_cache and now - _feature_ts < ttl:
        return dict(_feature_cache)
    res = pet_op("feature_state")
    if isinstance(res, dict) and res.get("ok"):
        data = res.get("data") or res.get("features") or res
        if isinstance(data, dict):
            _feature_cache = data
            _feature_ts = now
            return dict(data)
    return dict(_feature_cache) if _feature_cache else {}


def ban_help():
    """本机当前是否被老师禁止请教（供界面禁用求指教按钮）。"""
    return bool(_ban_help)


def help_request(on=True, done=None, qid="", qtext=""):
    """学生端点「求指教」（on=True）或撤回（on=False）。

    ``qid`` / ``qtext`` 是学生请教的题目（编号 + 标题），教师端据此在卡片上
    挂铃铛、处理时能看到他在哪道题卡住。撤回时不带。

    后台发送，``done(ok)`` 也在**后台线程**回调（界面用 ``after`` 切回去）。
    连不上教师端时 ``ok=False`` —— 界面据此把按钮复原并提示"没连上教师端"，
    免得学生举着手等一节课。
    """
    if not enabled():
        if done:
            try:
                done(False)
            except Exception:
                pass
        return
    payload = _me("help")
    payload["on"] = bool(on)
    if on:
        payload["qid"] = str(qid or "")
        payload["text"] = str(qtext or "")

    def _work():
        global _last_help_sent
        ok = False
        try:
            t = resolve()
            if t:
                rep = netproto.send_report(t[0], payload, port=t[1])
                ok = bool(rep and rep.get("type") == "ack")
                if ok:
                    mark_ok()
                if ok and on:
                    _last_help_sent = time.time()
        except Exception:
            ok = False
        if done:
            try:
                done(ok)
            except Exception:
                pass

    threading.Thread(target=_work, daemon=True, name="xk-help").start()


def ack_call(cid, done=False):
    """给老师的呼叫回执：``done=False`` = 我知道了，``True`` = 我已完成。

    后台发送；失败也无所谓 —— 这条只是让老师看到进度，
    呼叫本身在老师那边已经标成"已送达"，不会因此反复弹窗。
    """
    payload = _me("call_ack")
    try:
        payload["id"] = int(cid)
    except Exception:
        return
    payload["done"] = bool(done)
    threading.Thread(target=_send, args=(payload,),
                     daemon=True, name="xk-callack").start()


def help_open():
    """本机当前是否处于"已求助"状态（供界面按钮显示）。"""
    return bool(_help_open)


def poll_once(timeout=None):
    """手动轮询一次，返回 ``poll_ack`` 字典（取不到返回 None）。

    **同步**调用，会阻塞一个超时（默认 1.2 秒）—— 调用方自己保证不在 UI 线程上
    直接等（后台线程 / "立即检查"这类明确的一次性动作）。常驻轮询走
    :func:`start_call_watch`，不要用它。
    """
    if not enabled():
        return None
    try:
        t = resolve()
        if not t:
            return None
        rep = netproto.send_report(t[0], _me("poll"), port=t[1],
                                   timeout=timeout or netproto.POLL_TIMEOUT)
        if isinstance(rep, dict) and rep.get("type") == "poll_ack":
            _remember_session(rep)
            return rep
    except Exception:
        pass
    return None


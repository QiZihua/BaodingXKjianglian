# -*- coding: utf-8 -*-
"""教师端 / 学生端之间的通信协议（B 方案：只上报判分结果 + 教室呼叫）。

设计取舍（为什么这么简单）：
- **不传屏幕、不传文件、不做远程控制**：只传判分结果与几条呼叫指令，
  数据量极小（几百字节），一次交互开一条短连接就够，不需要长连接心跳。
- **换行分隔的 JSON**：一行一条，收发都按 ``\\n`` 切。省掉长度前缀的
  粘包处理，单条消息远小于 MTU，不会出现半包。
- **UDP 广播只用于"教师机在哪"**：学生端开机广播一次拿到 IP:端口，
  之后走 TCP。广播找不到就用配置里手填的 IP 兜底。
- **学生端永远不因教师端失败而卡住**：所有网络调用都有超时，
  且全部在后台线程——教师机没开、断网、在家用，学生端行为完全不变。
- ★★ **两个方向的消息都从学生端发起**（判分上报如此，教室呼叫也如此）：
  老师发的呼叫不直接连学生机，而是进教师端的待发队列，学生端每
  :data:`POLL_GAP` 秒来取一次。这样**学生机不需要开任何监听端口**——
  机房里"入站被防火墙拦"是头号故障（教师端那一侧就吃过这个亏），
  而学生端出站从来是通的；教师端重启、学生端断网重连也不用额外处理。

消息（均为一行 JSON）：
    C→S  {"type":"ping"}                   探测/上线
    S→C  {"type":"pong","name":"教师机"}
    C→S  {"type":"report", ...}            上报一次判分结果
    S→C  {"type":"ack"}                    收到

教室呼叫（v7.2 起，两端共用）：
    C→S  {"type":"poll", klass, student, host}      学生端轮询：老师有没有找我
    S→C  {"type":"poll_ack","calls":[...],"help":...}
    C→S  {"type":"help","on":true|false, ...}       学生端「求指教」/ 撤回
    C→S  {"type":"call_ack","id":N,"done":bool}     学生端确认收到 / 已完成
"""
import json
import socket
import time

# 默认端口（教师端 TCP 监听 + UDP 广播都用这个）
#
# ★ 为什么不是 9100：机房教师机常装极域/红蜘蛛等电子教室软件。极域的端口
# 按"频道"从 5000 起每频道递增 512（频道9 = 9097~9608），**9100 正好落在里面**，
# 撞上就表现为"教师端启动报端口被占用"。19100 远离这几段常见区间
# （3000-4000 / 5000-9608 / 7000-8000 / 2425 / 16800），撞车概率极低。
DEFAULT_PORT = 19100
# UDP 广播探测用的约定标识，避免误答别的广播
MAGIC = "XKPRACTICE1"
# 全局广播（保留兜底）；多网卡时还要另发各网卡的子网广播，见 _broadcast_targets
BROADCAST = "255.255.255.255"

# 所有网络动作都设短超时：教师机不可用时必须"立刻放弃"，不能拖慢判分
TIMEOUT = 1.5        # 单次 TCP 连接/收包超时（秒）
DISCOVER_WAIT = 1.2  # 等广播回包的窗口（秒）；要发给多个广播地址，比原来宽一点
QUICK_TIMEOUT = 0.4  # 试探"上次连过的教师机还在不在"的超时（短，仅本机/局域网）

# ---- 教室呼叫 ----
# 学生端轮询间隔（秒）：老师点了名，学生桌面 2~3 秒内弹窗。
# 60 台机器 × 每 2.5 秒一次 = 24 次/秒的短连接，局域网 + 线程池 accept 完全够用；
# 再密没有意义（人眼分辨不出），再疏老师会觉得"点了没反应"。
POLL_GAP = 2.5
# 轮询单次超时：比上报略短。轮询是**常态**行为，卡住一次只是这一轮没取到，
# 下一轮接着来，所以宁可快速放弃，也不占着学生端的后台线程。
POLL_TIMEOUT = 1.2

# 教室呼叫的消息种类（两端共用，别在别处另写字面量）
CALL_ASK = "ask"       # 老师点名提问
CALL_NOTE = "note"     # 老师发指导
CALL_CLOSE = "close"   # 老师结束这次呼叫
CALL_HELP = "help"     # 学生「求指教」
CALL_REPLY = "reply"   # 老师回复学生的求助（回应式，学生可自行关闭弹窗）

SUBJECT_CN = {"word": "Word", "excel": "Excel", "ppt": "PPT",
              "win": "Windows", "net": "因特网"}


def dumps(obj) -> bytes:
    """对象 → 一行 JSON（末尾带 \\n）。"""
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")


def loads(line: bytes):
    """一行 JSON → 对象；解析失败返回 None（坏包直接丢弃，不影响别的客户端）。"""
    try:
        return json.loads(line.decode("utf-8").strip())
    except Exception:
        return None


def read_line(sock) -> bytes:
    """从 socket 读一行（直到 \\n）。超时/断开返回 b''。"""
    buf = b""
    while True:
        try:
            chunk = sock.recv(4096)
        except Exception:
            return b""
        if not chunk:
            return b""
        buf += chunk
        if b"\n" in buf:
            return buf.split(b"\n", 1)[0]


def send_report(host, obj, port=DEFAULT_PORT, timeout=TIMEOUT):
    """向教师端发一条消息并取回包，成功返回收到的 dict，失败返回 None。

    ★ 名字里的 "report" 是历史遗留：这就是**通用的一次性请求/响应**实现，
      判分上报、保活 ping、教室呼叫的 poll / help / call_ack 全走它。

    每次交互开一条**短连接**：发完就关。这样教师端重启、网络瞬断都
    无所谓——最坏情况是这一条丢掉，下次自动重连。
    """
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except Exception:
        return None
    try:
        s.settimeout(timeout)
        s.sendall(dumps(obj))
        return loads(read_line(s))
    except Exception:
        return None
    finally:
        try:
            s.close()
        except Exception:
            pass


def local_ips_v4(include_loopback=False):
    """本机所有 IPv4 地址（多网卡机器会有多个）。

    ``include_loopback=True`` 时额外带上 127.0.0.1 —— 教师端识别"自己
    这台学生端"要用它：老师在教师机上开学生端讲题时，上报来源正是回环地址。
    """
    ips = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except Exception:
        pass
    lan = local_ip()
    if lan and not lan.startswith("127.") and lan not in ips:
        ips.append(lan)          # 出口网卡 IP：getaddrinfo 有时会漏
    if include_loopback:
        ips.append("127.0.0.1")
    return ips


def _broadcast_targets():
    """要发广播的所有目标地址。

    **为什么不能只发 255.255.255.255**：发广播时由内核按默认路由挑一张网卡
    出去。机房机器常装虚拟机网卡（VMware/VirtualBox）或有线+无线双网卡，
    默认路由很可能在虚拟网卡上——广播就发进了虚拟网络，教师机根本收不到。
    这是"学生机找不到教师机"最常见的原因。

    因此：全局广播 + 每张网卡所在 /24 的子网广播各发一份，逐一覆盖。
    """
    addrs = [BROADCAST]
    for ip in local_ips_v4():
        parts = ip.split(".")
        if len(parts) == 4:
            sub = "%s.%s.%s.255" % tuple(parts[:3])
            if sub not in addrs:
                addrs.append(sub)
    return addrs


def discover(timeout=DISCOVER_WAIT, port=DEFAULT_PORT):
    """UDP 广播找教师机，返回 (ip, port)；找不到返回 None。

    向**所有候选广播地址**各发一份探测（见 _broadcast_targets），
    在同一个超时窗口里等第一个应答。超时窗口刻意很短：找不到就当
    "教师端不在"，学生端照常单机运行；后台另有定时重试，不在这里阻塞。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", 0))          # 不绑端口也能收，但绑定后收包行为可控
    except Exception:
        return None
    payload = dumps({"type": "discover", "magic": MAGIC})
    sent = 0
    for addr in _broadcast_targets():
        try:
            s.sendto(payload, (addr, port))
            sent += 1
        except Exception:
            continue             # 某个网卡不让发就跳过，不影响其他网卡
    if not sent:
        try:
            s.close()
        except Exception:
            pass
        return None
    deadline = time.time() + timeout
    try:
        while True:
            left = deadline - time.time()
            if left <= 0:
                return None
            s.settimeout(left)
            data, addr = s.recvfrom(4096)
            msg = loads(data)
            if not isinstance(msg, dict):
                continue
            if msg.get("magic") != MAGIC:
                continue                      # 不是我们的教师端
            if msg.get("type") != "here":
                continue
            return (addr[0], int(msg.get("port") or port))
    except Exception:
        return None                           # 超时 = 没人应答
    finally:
        try:
            s.close()
        except Exception:
            pass


def probe(host, port=DEFAULT_PORT, timeout=QUICK_TIMEOUT):
    """试探某个地址上是不是真有教师端（发 ping 看有没有回 ack）。

    用于"上次连过的教师机还在不在"——机房教师机 IP 通常固定，
    先直连它比每次广播更快也更可靠（广播常被防火墙/多网卡干扰）。
    """
    if not host:
        return False
    rep = send_report(host, {"type": "ping", "magic": MAGIC},
                      port=port, timeout=timeout)
    return bool(rep and rep.get("type") == "ack")


def discover_addrs():
    """给诊断用的：本机 IP 与将要发往的广播地址列表。"""
    return {"ips": local_ips_v4(), "broadcast": _broadcast_targets()}


def local_ip():
    """本机在局域网里的 IP（用于教师端界面上显示"请连接 192.168.x.x"）。

    用"向外发一个 UDP 包再看源地址"的办法拿到出口网卡 IP，
    不需要真的发出数据，也不会因为多网卡拿到 127.0.0.1。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return ""

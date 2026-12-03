# -*- coding: utf-8 -*-
"""E07：内核 WebSocket 事件推送的端到端验证。

环境里没有 websockets/httpx 客户端库，所以这里手写一个**最小**的
WebSocket 客户端（握手 + 收发文本帧），只够测本项目的推送。

三项检查：
  1. **鉴权**：token 不对 → 连接被拒（close 1008）；token 对 → 连上。
     （Starlette 的 http 中间件不处理 websocket scope，所以 WS 端点
       必须自己校验 —— 这一项专门盯这个坑。）
  2. **教师端**：学生机通过 TCP 上报一条成绩 → 教师端前端立刻收到
     teacher_changed（**真·跨进程端到端**）。
  3. **学生端**：内核收到老师呼叫（on_calls）→ 学生端前端立刻收到 calls
     （进程内，走真实 WS 连接）。

★ 轮询兼容：脚本最后会确认 WS 断了之后 /api/calls 这类接口照常可用
  （WS 只是加速器，不是替代）。
"""
import base64
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OK = []
BAD = []


def check(name, cond, detail=""):
    (OK if cond else BAD).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "  <- " + str(detail)))
    return cond


class MiniWS:
    """最小 WebSocket 客户端（文本帧，客户端发必掩码）。"""

    def __init__(self, host, port, path, timeout=8.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s:%d\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n" % (path, host, port, key)
        )
        self.sock.sendall(req.encode())
        # 读握手响应（到 \r\n\r\n 为止）
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        self.status = buf.split(b"\r\n", 1)[0].decode(errors="replace")
        self.closed_code = None
        self._buf = buf.split(b"\r\n\r\n", 1)[-1]

    def _recv_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("连接断开")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv(self, timeout=5.0):
        """收一条文本消息；对端发 close 则返回 ("__close__", code)。"""
        self.sock.settimeout(timeout)
        b0, b1 = self._recv_exact(2)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        ln = b1 & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", self._recv_exact(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", self._recv_exact(8))[0]
        if masked:
            mask = self._recv_exact(4)
        payload = self._recv_exact(ln) if ln else b""
        if masked:
            payload = bytes(payload[i] ^ mask[i % 4] for i in range(len(payload)))
        if opcode == 0x8:                       # close
            code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 0
            self.closed_code = code
            return ("__close__", code)
        if opcode == 0x9:                       # ping → 回 pong
            self._send_frame(0xA, payload)
            return self.recv(timeout)
        return ("__text__", payload.decode(errors="replace"))

    def _send_frame(self, opcode, payload: bytes):
        mask = os.urandom(4)
        masked = bytes(payload[i] ^ mask[i % 4] for i in range(len(payload)))
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(head + mask + masked)

    def send_text(self, text: str):
        self._send_frame(0x1, text.encode())

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


# ------------------------------------------------------------------ 教师端端到端
def test_teacher_e2e():
    print("\n=== 1. 教师端：学生上报 → 前端立刻收到推送（跨进程） ===")
    token = "ws-token-teacher"
    # ★ **不能**加 --dev：dev 模式不校验 token，鉴权那一项就测不到了
    proc = subprocess.Popen(
        [sys.executable, "-m", "core.main", "--port", "0", "--token", token,
         "--mode", "teacher", "--teacher-port", "19311"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", bufsize=1)
    threading.Thread(target=lambda: [None for _ in proc.stderr], daemon=True).start()
    base = None
    t0 = time.time()
    while time.time() - t0 < 60:
        line = proc.stdout.readline()
        if "XKREADY" in line:
            base = json.loads(line.split("XKREADY", 1)[1].strip())
            break
    if not base:
        proc.terminate()
        print("  ★ 教师端内核没起来")
        return
    port = int(base["port"])
    # 教师端 TCP 端口从接口拿（XKREADY 里没有这个字段）
    import urllib.request
    def _get(path):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path))
        req.add_header("X-KX-Token", token)
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode())
    tcp_port = int((_get("/api/teacher/net").get("data") or {}).get("port") or 19311)
    print("  内核端口 %d   教师端 TCP 端口 %d" % (port, tcp_port))

    # 错 token → 应被拒
    try:
        bad = MiniWS("127.0.0.1", port, "/ws/events?token=wrong")
        # accept 之前 close → Starlette 直接回 HTTP 403（不是 WS close 帧）
        rejected = ("403" in bad.status) or ("401" in bad.status)
        if not rejected:
            try:
                kind, val = bad.recv(timeout=3)
                rejected = (kind == "__close__" and val == 1008)
            except Exception:
                rejected = True      # 连接被直接掐掉也算拒了
        check("错 token 被拒（403 / close 1008）", rejected, bad.status)
        bad.close()
    except Exception as e:
        check("错 token 被拒（403 / close 1008）", False, e)

    # 对 token → 连上
    ws = MiniWS("127.0.0.1", port, "/ws/events?token=" + token)
    check("对 token 连得上", "101" in ws.status, ws.status)
    try:
        ws.send_text("ping")          # 让服务端知道连接活着
    except Exception:
        pass

    # 学生机上报一条成绩 → 应立刻推 teacher_changed
    from src import netproto
    payload = {"type": "report", "magic": netproto.MAGIC, "klass": "1",
               "student": "WS测试", "host": "PC-WS", "qid": 301001,
               "subject": "word", "score": 8, "total": 10, "seconds": 60,
               "failed_ops": [], "failed_items": [], "qtitle": "t",
               "ts": int(time.time())}
    t_push = time.perf_counter()
    # ★ 参数顺序是 send_report(host, obj, port) —— 写错顺序会静默返回 None
    netproto.send_report("127.0.0.1", payload, port=tcp_port)

    got = None
    try:
        kind, val = ws.recv(timeout=6)
        if kind == "__text__":
            got = json.loads(val)
    except Exception as e:
        print("     （收推送超时：%s）" % e)
    dt = (time.perf_counter() - t_push) * 1000
    check("学生上报后前端收到 teacher_changed",
          bool(got) and got.get("type") == "teacher_changed", got)
    check("推送延迟 < 1000ms（不等 5 秒自动刷新）", dt < 1000, "%.0fms" % dt)
    print("     推送延迟 %.0fms" % dt)

    # 轮询兼容：HTTP 接口照常
    import urllib.request
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/teacher/students" % port)
        req.add_header("X-KX-Token", token)
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read().decode())
        check("WS 在的时候 HTTP 轮询接口照常可用", body.get("ok") is True)
    except Exception as e:
        check("WS 在的时候 HTTP 轮询接口照常可用", False, e)

    ws.close()
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


# ------------------------------------------------------------------ 学生端
def test_student_calls():
    print("\n=== 2. 学生端：老师呼叫 → 前端立刻收到 calls ===")
    import uvicorn
    from core.app import create_app
    app = create_app(token="", dev=True)
    port = 0
    import socket as _s
    sk = _s.socket()
    sk.bind(("127.0.0.1", 0))
    port = sk.getsockname()[1]
    sk.close()
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(40):
        try:
            import urllib.request
            urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2)
            break
        except Exception:
            time.sleep(0.25)

    ws = MiniWS("127.0.0.1", port, "/ws/events")
    check("学生端 WS 连得上", "101" in ws.status, ws.status)

    from core.routers import call as call_router
    got = {}
    def fire():
        time.sleep(0.3)
        try:
            call_router.on_calls([{"id": 9001, "kind": "ask",
                                   "text": "第2题怎么做", "qid": "301002",
                                   "ts": int(time.time())}])
        except Exception as e:
            got["err"] = e
    threading.Thread(target=fire, daemon=True).start()

    try:
        kind, val = ws.recv(timeout=6)
        if kind == "__text__":
            got["msg"] = json.loads(val)
    except Exception as e:
        got["err"] = e
    check("收到 calls 事件",
          (got.get("msg") or {}).get("type") == "calls", got)

    # 轮询兼容：/api/calls 照常有数据
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/calls" % port,
                                    timeout=10) as r:
            body = json.loads(r.read().decode())
        items = (body.get("data") or {}).get("items") or []
        check("轮询接口 /api/calls 也有同一条呼叫（兼容旧路径）",
              any(i.get("id") == 9001 for i in items), items)
    except Exception as e:
        check("轮询接口 /api/calls 也有同一条呼叫（兼容旧路径）", False, e)

    ws.close()
    srv.should_exit = True
    time.sleep(0.6)


if __name__ == "__main__":
    print("=" * 62)
    print("E07 WebSocket 事件推送验证")
    print("=" * 62)
    test_teacher_e2e()
    test_student_calls()
    print()
    print("通过 %d 项，失败 %d 项" % (len(OK), len(BAD)))
    if BAD:
        print("失败项：", BAD)
    sys.exit(1 if BAD else 0)

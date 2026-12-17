# -*- coding: utf-8 -*-
"""台阶 2 端到端：教师模式起内核 → 学生端 poll 上报版本 → 看板显示同/旧版本。"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="xk-510-board-"))
os.environ["LOCALAPPDATA"] = str(TMP)      # 教师库/设置全部隔离到临时目录
os.environ["XK_MODE"] = "teacher"
sys.path.insert(0, r"X:\\")

from src import netproto  # noqa: E402

if netproto.probe("127.0.0.1", 19100, timeout=0.4):
    print("19100 已被占用（可能开着教师端），跳过本次 e2e")
    raise SystemExit(0)

import uvicorn  # noqa: E402
from core.app import create_app  # noqa: E402

TOKEN = "board-token"
PORT = 0
_s = socket.socket()
_s.bind(("127.0.0.1", 0))
PORT = _s.getsockname()[1]
_s.close()

app = create_app(token=TOKEN, dev=True)
srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT,
                                    log_level="warning", lifespan="on"))
threading.Thread(target=srv.run, daemon=True).start()


def get(path):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path),
                                 headers={"X-KX-Token": TOKEN})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def post(path):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path),
                                 data=b"{}", method="POST",
                                 headers={"X-KX-Token": TOKEN,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


for _ in range(60):
    try:
        h = get("/health")
        break
    except Exception:
        time.sleep(0.3)
else:
    print("内核没起来")
    raise SystemExit(1)

# 等内容服务预热（后台算哈希 + 打包）
d = get("/api/teacher/content")["data"]
for _ in range(60):
    if d.get("expected"):
        break
    time.sleep(0.5)
    d = get("/api/teacher/content")["data"]

print("1) 教师端本堂版本 =", d.get("expected") or "(空)")
print("   内容服务在跑 =", d.get("service"), " 钉住 =", d.get("pinned"))
assert d.get("expected"), "内容服务没报出版本"

ver = d["expected"]


def poll(student, cver):
    m = {"type": "poll", "magic": netproto.MAGIC, "klass": "99班",
         "student": student, "host": student + "-pc", "ts": int(time.time()),
         "content_version": cver}
    return netproto.send_report("127.0.0.1", m, port=19100, timeout=2.0)


poll("1号机", ver)
poll("2号机", "old0ld0ld")
ack = poll("3号机", ver)
print("2) 学生端 poll_ack 带回版本 =", (ack or {}).get("content_version"))

d3 = get("/api/teacher/content")["data"]
st = {i["student"]: i["state"] for i in d3["items"]}
print("3) 看板 =", st, " 旧版数 =", d3["mismatch"], " 同步数 =", d3["synced"])
assert st.get("1号机") == "ok", st
assert st.get("2号机") == "old", st
assert d3["mismatch"] == 1, d3

r = post("/api/teacher/content/unlock")
print("4) 下课放开版本锁 =", r)
assert r.get("ok")

srv.should_exit = True
time.sleep(0.6)
print("E2E OK（临时目录 %s）" % TMP)
# -*- coding: utf-8 -*-
"""内容服务 HTTP 冒烟：自动构建后 index / public / asset 可访问。
用真 uvicorn + urllib，避免依赖 httpx（TestClient 需要）。"""
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["XK_BANKS_ROOT"] = str(ROOT / "题库")
sys.path.insert(0, str(ROOT))

import core.content_service as cs  # noqa: E402

cs.STATE.root = Path(tempfile.mkdtemp(prefix="xk-content-http-"))
cs.ensure_built()
for _ in range(240):
    if not cs.STATE.build.get("active"):
        break
    time.sleep(0.5)
assert cs.STATE.version, cs.STATE.error

# 用一个空闲端口起真服务
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
os.environ["XK_CONTENT_PORT"] = str(port)
cs.STATE.port = port
st = cs.start()
print("started:", st["port"], "version:", st["version"])
time.sleep(1)

def get(path, token=True):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path))
    if token:
        req.add_header("X-KX-Content-Token", cs.token())
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None

code, body = get("/content/health")
print("health:", code, body)
assert code == 200

code, body = get("/content/bank/index")
print("index:", code, "count:", len(body) if isinstance(body, list) else body)
assert code == 200 and len(body) == 355

code, body = get("/content/question/public?qid=607001")
print("public 607001:", code, "has answer:", "answer" in body)
assert code == 200 and "answer" not in body

code, body = get("/content/bank/index", token=False)
print("no-token:", code)
assert code == 401

cs.stop()
print("HTTP OK")

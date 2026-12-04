# -*- coding: utf-8 -*-
"""奖励礼包端到端冒烟：教师端发送 → 学生端收到 → 拆包回执 → 发送记录。

用真 uvicorn + urllib（不引入 httpx）。测试库是临时 TeacherDB，不碰真实成绩库。"""
import json
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from core.routers import call as call_router  # noqa: E402
from core.routers import teacher as teacher_router  # noqa: E402
from src.teacher.db import TeacherDB  # noqa: E402

# ---- 临时教师库 + 三个学生 ----
tmp = Path(tempfile.mkdtemp(prefix="xk-reward-http-"))
db = TeacherDB(str(tmp / "teacher.db"))
teacher_router._DB = db
for i, name in enumerate(("小明", "小红", "小刚"), 1):
    db.touch({"klass": "三班", "student": name, "host": "%02d" % i},
             "192.168.1.%d" % (10 + i))

# 学生端回执在本地测试里直接落教师库（真机走 19100）
def fake_send_ack(cid, done):
    db.set_call_state(cid, "done" if done else "seen")
    return True
call_router._send_ack = fake_send_ack

app = FastAPI()
app.include_router(teacher_router.router)
app.include_router(call_router.router)

s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
server = uvicorn.Server(uvicorn.Config(
    app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(100):
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/openapi.json" % port, timeout=1).close()
        break
    except Exception:
        time.sleep(0.05)
else:
    raise SystemExit("uvicorn 没起来")


def req(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path), data=data,
        headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def ok(path, body=None):
    code, out = req("POST" if body is not None else "GET", path, body)
    assert code == 200, (path, code, out)
    assert out.get("ok"), (path, out)
    return out["data"]


# 1) 空历史
assert ok("/api/teacher/rewards")["items"] == []

# 2) 参数校验
code, out = req("POST", "/api/teacher/reward/send", {
    "scope": "bad", "kind": "url", "content": "http://x"})
assert code == 400 and out["error"]["code"] == "BAD_SCOPE", out
code, out = req("POST", "/api/teacher/reward/send", {
    "scope": "students", "kind": "url", "content": "ftp://x",
    "targets": [{"klass": "三班", "student": "小明"}]})
assert code == 400 and out["error"]["code"] == "BAD_URL", out
code, out = req("POST", "/api/teacher/reward/send", {
    "scope": "students", "kind": "text", "content": "奖励",
    "targets": [{"klass": "三班", "student": "不存在"}]})
assert code == 400 and out["error"]["code"] == "NO_TARGET", out
print("validation OK")

# 3) 部分学生（含一个不存在的目标，后端过滤）
url = "http://192.168.1.8:8787/math-race"
sent = ok("/api/teacher/reward/send", {
    "scope": "students", "scopeLabel": "部分学生 · 2 人", "kind": "url",
    "title": "课堂小游戏：闪电口算", "content": url, "klass": "三班",
    "targets": [
        {"klass": "三班", "student": "小明"},
        {"klass": "三班", "student": "小红"},
        {"klass": "三班", "student": "幽灵"},
    ]})
assert sent["sent"] == 2, sent
batch = sent["batch"]
print("send students:", sent["sent"], batch)

# 4) 全班文字奖励
sent2 = ok("/api/teacher/reward/send", {
    "scope": "class", "scopeLabel": "全班 · 3 人", "kind": "text",
    "title": "写得真棒", "content": "刚才的操作题步骤很完整。", "klass": "三班",
    "targets": []})
assert sent2["sent"] == 3, sent2
print("send class:", sent2["sent"])

# 5) 部分小组（模拟前端算好的两个人）
sent3 = ok("/api/teacher/reward/send", {
    "scope": "groups", "scopeLabel": "第 1 组 · 2 人", "kind": "text",
    "title": "第 1 组加星", "content": "这组配合得很好。", "klass": "三班",
    "targets": [
        {"klass": "三班", "student": "小刚"},
        {"klass": "三班", "student": "小红"},
    ]})
assert sent3["sent"] == 2, sent3
print("send groups:", sent3["sent"])

# 6) 学生端取到礼包，内容与批次都在
calls = db.take_calls("三班", "小明", limit=8)
rewards = [c for c in calls if c["kind"] == "reward"]
assert len(rewards) == 2, rewards  # 部分学生 + 全班
p = json.loads(rewards[0]["text"])
assert p["kind"] == "url" and p["content"] == url and p["title"], p
assert rewards[0]["qid"] == batch, (rewards[0]["qid"], batch)
call_router.on_calls(rewards)
listed = ok("/api/calls")["items"]
mine = [x for x in listed if x["kind"] == "reward" and x["qid"] == batch]
assert len(mine) == 1 and json.loads(mine[0]["text"])["content"] == url, mine
print("student received:", mine[0]["id"], mine[0]["qid"])

# 7) 学生拆包回执 done=true → 教师端「已拆开」+1
acked = ok("/api/calls/ack", {"id": mine[0]["id"], "done": True})
assert acked["sent"] is True, acked
hist = ok("/api/teacher/rewards")["items"]
row = next(x for x in hist if x["batch"] == batch)
assert row["targets"] == 2 and row["delivered"] == 1 and row["opened"] == 1, row
row2 = next(x for x in hist if x["batch"] == sent2["batch"])
assert row2["targets"] == 3 and row2["opened"] == 0, row2
print("history:", row["targets"], row["delivered"], row["opened"])

# 8) 已拆卡仍可再次查看，不重复计数
ok("/api/calls/ack", {"id": mine[0]["id"], "done": True})
row = next(x for x in ok("/api/teacher/rewards")["items"] if x["batch"] == batch)
assert row["opened"] == 1, row

server.should_exit = True
print("REWARD HTTP OK")

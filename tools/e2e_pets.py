# -*- coding: utf-8 -*-
"""双端联调冒烟：真起教师内核 + 学生内核，走真实 HTTP/TCP 跑宠物主链路。

与 tools/test_*.py 的区别：那些是直调数据层的单测；这里把两个内核当黑盒，
验证「学生端 HTTP → 学生内核 → TCP 信令 → 教师内核 → SQLite」整条链路，
包括鉴权、身份认人、错误文案、幂等、下课自动结算。

用法（项目根目录）：

    .venv\\Scripts\\python.exe tools\\e2e_pets.py

全部通过输出 ``E2E OK``；任何一步不符预期抛 AssertionError 并打印细节。
两个内核都跑在临时数据目录里，不碰真实数据。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

KLASS = "八1班"
NAME = "张三"
SEAT = "12"


def unwrap(obj):
    """内核统一返回 {"ok":true,"data":{...}}，这里把内层拿出来断言。"""
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict):
        return obj["data"]
    return obj


def wait_wallet(student, want_points=None, timeout=12.0):
    """学生端首屏读的是轮询缓存，等它把教师端数据拉回来（最多 timeout 秒）。"""
    end = time.time() + timeout
    last = {}
    while time.time() < end:
        code, pet = student.get("/api/student/pet")
        if code == 200:
            data = unwrap(pet)
            last = data.get("wallet") or {}
            if want_points is None or last.get("points") == want_points:
                return data, last
        time.sleep(0.4)
    return unwrap(pet), last


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Core:
    """一个内核进程 + 它的 HTTP 端口和 token。"""

    def __init__(self, mode: str, localappdata: Path, port: int, token: str):
        self.mode, self.port, self.token = mode, port, token
        env = dict(os.environ)
        env["LOCALAPPDATA"] = str(localappdata)
        env["XK_MODE"] = mode
        env["PYTHONIOENCODING"] = "utf-8"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "core.main", "--mode", mode,
             "--port", str(port), "--token", token],
            cwd=str(ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=0x00000200,  # CREATE_NEW_PROCESS_GROUP
        )

    def ready(self, timeout=40.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                return False
            try:
                code, _ = self.get("/health", timeout=1.0)
                if code == 200:
                    return True
            except Exception:
                pass
            time.sleep(0.3)
        return False

    def call(self, method: str, path: str, body: dict | None = None,
             timeout=10.0) -> tuple[int, dict]:
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("X-KX-Token", self.token)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8") or "{}"
                return r.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8") or "{}"
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"raw": raw}

    def get(self, path: str, timeout=10.0):
        return self.call("GET", path, None, timeout)

    def post(self, path: str, body: dict | None = None, timeout=15.0):
        return self.call("POST", path, body or {}, timeout)

    def stop(self):
        try:
            self.proc.kill()
        except Exception:
            pass


def seed_teacher(data_dir: Path):
    """用数据层直接铺底：名单、上课、一条已达成未领的任务、一次丢钱包的余额。"""
    from src.teacher.db import TeacherDB
    d = TeacherDB(data_dir / "XKTeacher" / "teacher.db")
    d.roster_add(KLASS, NAME, SEAT)
    d.session_start(KLASS)
    t = d.task_create(KLASS, "correct_n", "全对 2 题", 2, 5)
    tid = t["taskId"]
    # 模拟"已达标但没来得及点领取"：下课自动结算要认这条
    con = d.con
    con.execute(
        "INSERT OR REPLACE INTO class_task_progress"
        "(task_id,klass,student,progress,claimed,achieved_at)"
        " VALUES(?,?,?,?,0,?)", (tid, KLASS, NAME, 2, int(time.time())))
    con.commit()
    d.pet_grant(KLASS, NAME, "points", 40, "", "seed")
    d.pet_grant(KLASS, NAME, "shards", 60, "", "seed")
    return d, tid


# ★ 5.8.8：单抽价格已内置到 src/pet_rules.py，这里不再写死 4
COST = __import__("src.pet_rules", fromlist=["x"]).DRAW_COST_STARS


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="xk_e2e_"))
    tdir, sdir = tmp / "t", tmp / "s"
    tdir.mkdir(parents=True, exist_ok=True)
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "XKPractice").mkdir(parents=True, exist_ok=True)
    (sdir / "XKPractice" / "monitor.json").write_text(
        json.dumps({"klass": KLASS, "student": NAME, "host": "127.0.0.1"},
                   ensure_ascii=False), encoding="utf-8")

    db, tid = seed_teacher(tdir)
    db.close()

    tport, sport = free_port(), free_port()
    teacher = Core("teacher", tdir, tport, "tk-e2e")
    student = Core("student", sdir, sport, "ts-e2e")
    ok = []
    try:
        assert teacher.ready(), "教师内核没起来"
        assert student.ready(), "学生内核没起来"
        print("  OK   双内核就绪 teacher=%d student=%d" % (tport, sport))

        # ① 常规：学生端能读到自己的钱包（走 TCP 认人）
        _data, w = wait_wallet(student, want_points=40)
        assert w.get("points") == 40 and w.get("shards") == 60, w
        print("  OK   身份认人 + 钱包读到 40 星 / 60 碎片")

        # ② 常规：抽奖扣 COST 星（5.8.8 内置单抽 10★）
        code, r = student.post("/api/student/pet/draw",
                               {"pay": "stars", "reqId": "e2e-draw-1"})
        assert code == 200 and unwrap(r).get("ok"), (code, r)
        print("  OK   抽奖一次（%s）" % ("出蛋" if r.get("egg") else "补碎片"))

        # ③ 极限：同 reqId 重发（超时重试）不再扣费
        code, r2 = student.post("/api/student/pet/draw",
                                {"pay": "stars", "reqId": "e2e-draw-1"})
        assert code == 200 and unwrap(r2).get("duplicate") and unwrap(r2).get("cost") == 0, r2
        _d, w = wait_wallet(student, want_points=40 - COST)
        assert w["points"] == 40 - COST, w
        print("  OK   同请求号重发 → duplicate，星仍只扣一次（%d）" % (40 - COST))

        # ④ 极限：非法支付方式被拒且有中文说明
        code, bad = student.post("/api/student/pet/draw", {"pay": "gift"})
        assert code == 400 and "bad_pay" in json.dumps(bad).lower(), (code, bad)
        _bad = bad.get("error") or bad
        print("  OK   非法 pay → 400 且给出可读提示：%s"
              % ((_bad.get("message") if isinstance(_bad, dict) else "") or "")[:28])

        # ⑤ 常规：商店带剩余次数 + 说明；买 → 使用（盲盒券当场兑现）
        code, shop = student.get("/api/student/shop")
        rows = shop["data"]["items"] if "data" in shop else shop.get("items", [])
        ticket = next(x for x in rows if x["sku"] == "draw_ticket_16")
        assert ticket.get("remaining") == 3, ticket
        assert ticket.get("desc"), ticket
        code, bought = student.post("/api/student/pet/op",
                                    {"action": "buy", "sku": "draw_ticket_16",
                                     "reqId": "e2e-buy-1"})
        assert code == 200 and unwrap(bought).get("ok"), (code, bought)
        code, pend = student.get("/api/student/pending")
        items = pend["data"]["items"] if "data" in pend else pend.get("items", [])
        pid = items[0]["id"]
        code, used = student.post("/api/student/pet/op",
                                  {"action": "shop_use", "purchaseId": pid})
        assert code == 200 and unwrap(used).get("ok"), (code, used)
        print("  OK   兑换券使用当场兑现：%s"
              % ((used["data"].get("message") if "data" in used else "") or "")[:30])

        # ⑥ 极限：限购用尽后再买 → LIMIT，且文案是人话
        for i in range(2, 4):
            student.post("/api/student/pet/op",
                         {"action": "buy", "sku": "draw_ticket_16",
                          "reqId": "e2e-buy-%d" % i})
        code, lim = student.post("/api/student/pet/op",
                                 {"action": "buy", "sku": "draw_ticket_16",
                                  "reqId": "e2e-buy-9"})
        assert code == 400, (code, lim)
        txt = json.dumps(lim, ensure_ascii=False)
        assert "次数" in txt and "暂时不可用" not in txt, txt
        print("  OK   限购用尽 → 中文提示（不再漏出 LIMIT 代码）")

        # ⑦ 常规：未达标任务不许领
        code, claim = student.post("/api/student/pet/op",
                                   {"action": "claim_task", "taskId": "nope"})
        assert code == 400, (code, claim)

        # ⑧ 极限：下课自动结算未领奖励（教师端 /tasks/end）
        code, end = teacher.post("/api/teacher/tasks/end", {"klass": KLASS})
        assert code == 200, (code, end)
        _d, w2 = wait_wallet(student, want_points=w["points"] + 5)
        assert w2["points"] == w["points"] + 5, (w, w2)
        print("  OK   下课自动结算：未领的 5 星已入账")

        # ⑨ 教师端看板：真聚合指标
        code, dash = teacher.get("/api/teacher/pet/dashboard?klass=%s"
                                 % urllib.parse.quote(KLASS))
        assert code == 200, (code, dash)
        data = dash.get("data") or dash
        assert data["metrics"]["rosterTotal"] >= 1, data["metrics"]
        assert data["metrics"]["pointsOther"] >= 45, data["metrics"]
        print("  OK   教师端看板：名单 %d 人 / 非答题入账 %d / 图鉴 %d"
              % (data["metrics"]["rosterTotal"], data["metrics"]["pointsOther"],
                 data.get("catalogVersion", -1)))

        # ⑩ 极限：学生端连点商店页 —— 第二次应命中 2 秒快照（不再每次走 TCP）
        t0 = time.time()
        student.get("/api/student/shop")
        d1 = time.time() - t0
        t0 = time.time()
        student.get("/api/student/shop")
        d2 = time.time() - t0
        assert d2 <= max(d1, 0.05), (d1, d2)
        print("  OK   商店快照缓存：首次 %.0f ms → 再次 %.0f ms"
              % (d1 * 1000, d2 * 1000))

        ok.append(True)
    finally:
        student.stop()
        teacher.stop()

    if ok:
        print("E2E OK（临时数据：%s）" % tmp)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
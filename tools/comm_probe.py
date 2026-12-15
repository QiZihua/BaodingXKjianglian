# -*- coding: utf-8 -*-
"""两端通信压测探针：量 poll_ack 报文体积与教师端单次轮询成本。

用法：.venv\\Scripts\\python.exe .tmp-test\\probe_comm.py
"""
import asyncio
import json
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time

_SQL = {"n": 0}
_orig_connect = sqlite3.connect


def _trace(stmt):
    _SQL["n"] += 1


def _connect(*a, **k):
    con = _orig_connect(*a, **k)
    con.set_trace_callback(_trace)
    return con


sqlite3.connect = _connect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.teacher import db as tdb            # noqa: E402
from src.teacher import server as tserver     # noqa: E402
from src.teacher.db_parts import pets as pdb  # noqa: E402

KLASS = "初二(3)班"
N_STU = 60
N_Q = 20


def seed(path):
    db = tdb.TeacherDB(path)
    t0 = time.time()
    for i in range(N_STU):
        stu = "学生%02d" % i
        for q in range(N_Q):
            db.add({"type": "report", "klass": KLASS, "student": stu,
                    "host": "PC%02d" % i, "qid": "0301%03d" % q,
                    "subject": "word", "score": 100, "total": 100,
                    "ts": int(time.time())}, ip="192.168.1.%d" % (10 + i))
        pdb.pet_grant(db, KLASS, stu, "points", 40)
        pdb.pet_grant(db, KLASS, stu, "shards", 60)
        pdb.pet_grant(db, KLASS, stu, "eggs", 1)
    # 每人给 6 只宠物，模拟一学期后的真实图鉴深度
    from src import pet_catalog
    ids = [p.get("petId") or p.get("id") for p in pet_catalog.CATALOG][:6]
    for i in range(N_STU):
        for pid in ids:
            pdb.pet_grant(db, KLASS, "学生%02d" % i, "pet", pet_id=pid)
    return db, time.time() - t0


async def main():
    tmp = tempfile.mkdtemp(prefix="xk_comm_")
    path = os.path.join(tmp, "teacher.db")
    db, seed_s = seed(path)
    print("播种 %d 人 × %d 题：%.1fs" % (N_STU, N_Q, seed_s))

    srv = tserver.TeacherServer(path, db_obj=db)
    msg = {"type": "poll", "magic": "XKPRACTICE1", "klass": KLASS,
           "student": "学生00", "host": "PC00", "pet_after": 0}

    # 预热
    for _ in range(3):
        rep = await srv._poll_reply(msg, "192.168.1.10")

    raw = json.dumps(rep, ensure_ascii=False)
    print("poll_ack 体积：%d 字节（%.1f KB）" % (len(raw.encode()), len(raw.encode()) / 1024))
    print("  顶层字段：", ", ".join(sorted(rep.keys())))
    print("  pet 块体积：%d 字节；calls %d 条；owned %d 只"
          % (len(json.dumps(rep.get("pet"), ensure_ascii=False).encode()),
             len(rep.get("calls") or []), len(rep.get("pet", {}).get("owned") or [])))

    cost = []
    for _ in range(30):
        t0 = time.perf_counter()
        await srv._poll_reply(msg, "192.168.1.10")
        cost.append((time.perf_counter() - t0) * 1000)
    print("单次 poll_ack 服务端耗时：中位 %.2f ms / P95 %.2f ms / 最大 %.2f ms"
          % (statistics.median(cost),
             sorted(cost)[int(len(cost) * 0.95) - 1], max(cost)))

    # 并发 60 台同时轮询，看事件循环/线程池是否顶得住
    async def one(i):
        m = dict(msg, student="学生%02d" % i)
        return await srv._poll_reply(m, "192.168.1.%d" % (10 + i))

    t0 = time.perf_counter()
    await asyncio.gather(*[one(i) for i in range(N_STU)])
    wave = time.perf_counter() - t0
    print("60 台同波次并发：%.0f ms（单波理论带宽 %.1f KB）"
          % (wave * 1000, len(raw.encode()) * N_STU / 1024))
    print("→ 一个班每秒下发的轮询流量：%.1f KB/s（按 2.5s 间隔）"
          % (len(raw.encode()) * N_STU / 1024 / 2.5,))
    print("→ 单台学生端每秒：%.1f KB/s" % (len(raw.encode()) / 1024 / 2.5,))
    print("→ 短连接数：%d 条/分钟/班（每人 24 条，60 人）" % (24 * 60))

    # 一条轮询在教师库上打多少条 SQL（trace 挂在所有连接上，含每线程读连接）
    _SQL["n"] = 0
    await srv._poll_reply(msg, "192.168.1.10")
    print("单次 poll_ack 的 SQL 语句数：%d（每 2.5 秒 × 60 台 = %.0f 条/秒）"
          % (_SQL["n"], _SQL["n"] * 24))
    sql_per_poll = _SQL["n"]

    db.close()
    shutil.rmtree(tmp, ignore_errors=True)


asyncio.run(main())

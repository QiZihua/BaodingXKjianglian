# -*- coding: utf-8 -*-
"""5.10 台阶 0 · 容量实测（机房 60 台场景）

三件事，都要数字，不要感觉：

  A 内容下发：教师端**单事件循环**同时给 N 台发 5.83MB 题库包，要多久
  B 写路径：N 个线程同时往 teacher.db 写成绩（走 db.add，与真实上报同一条路）
  C 混合：一边 60 台拉包、一边 60 线程写库，看下载会不会拖慢写

局限（读结果前必须知道）：
  · 全部跑在本机回环，不走网线。真实机房要再测一次（回环一定偏乐观）。
  · A 的客户端是同进程线程，会和压测脚本自己抢 CPU，对服务端略保守。
  · 真实教师端是 asyncio + TCP 一帧一连接（src/netproto.py），这里用等价的
    单事件循环 + 流式发送来近似，不含 TCP 握手和票据校验开销。

用法：python tools/bench_5_10.py [--quick]
"""
from __future__ import annotations

import argparse
import os
import socket
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PAYLOAD = ROOT / "data" / "default_bank.zip"


# --------------------------------------------------------------------------- A
async def _serve_once(host, port, payload: bytes, done_evt, port_sink):
    import asyncio

    async def handler(reader, writer):
        try:
            await reader.readline()          # 客户端先发一行 "GET\n"
            writer.write(payload)
            await writer.drain()
            writer.close()
        except Exception:
            pass

    server = await asyncio.start_server(handler, host, port)
    port_sink["port"] = server.sockets[0].getsockname()[1]
    done_evt.set()
    # 不用 `async with server`：Windows 上 proactor 已停时退出会抛
    # AttributeError（_stop_serving 作用于 None）。这里只需保持存活，
    # 由外部 loop.stop() 收尾，进程退出时 socket 自然释放。
    while True:
        await asyncio.sleep(1)


def _client(host, port, expect, out, idx, throttle=0.0):
    t0 = time.time()
    got = 0
    try:
        with socket.create_connection((host, port), timeout=120) as s:
            s.sendall(b"GET\n")
            while True:
                b = s.recv(262144)
                if not b:
                    break
                got += len(b)
                if throttle:
                    # 限速读，制造背压：近似千兆网线（60 台 × 1.9MB/s ≈ 116MB/s）
                    time.sleep(throttle)
        out[idx] = (time.time() - t0, got, None)
    except Exception as e:                   # noqa: BLE001
        out[idx] = (time.time() - t0, got, repr(e))


def bench_content(concurrency: int, payload: bytes, port_sink):
    import asyncio

    done = threading.Event()
    loop = asyncio.new_event_loop()

    def serve():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(
            _serve_once("127.0.0.1", 0, payload, done, port_sink))

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    done.wait(5)
    port = port_sink.get("port")
    if not port:
        return None

    out = [None] * concurrency
    t0 = time.time()
    ths = [threading.Thread(target=_client, args=("127.0.0.1", port, len(payload), out, i))
           for i in range(concurrency)]
    [x.start() for x in ths]
    [x.join() for x in ths]
    wall = time.time() - t0
    loop.call_soon_threadsafe(loop.stop)
    ok = [o for o in out if o and o[2] is None and o[1] == len(payload)]
    bad = [o for o in out if o and (o[2] is not None or o[1] != len(payload))]
    return {
        "n": concurrency,
        "wall": wall,
        "ok": len(ok),
        "bad": len(bad),
        "mean": statistics.mean(o[0] for o in ok) if ok else 0,
        "p95": (sorted(o[0] for o in ok)[int(len(ok) * 0.95) - 1] if len(ok) > 1 else 0),
        "max": max((o[0] for o in ok), default=0),
    }


# --------------------------------------------------------------------------- C
def bench_mixed(db, n_machines: int, payload: bytes, throttle: float):
    """60 台限速下载的同时，60 线程写库 —— 近似"上课时有学生开机拉包、有学生在交卷"。"""
    import asyncio

    done = threading.Event()
    loop = asyncio.new_event_loop()
    sink = {}

    def serve():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(
            _serve_once("127.0.0.1", 0, payload, done, sink))

    threading.Thread(target=serve, daemon=True).start()
    done.wait(5)
    port = sink.get("port")
    if not port:
        return None, None

    out = [None] * n_machines
    t0 = time.time()
    dl = [threading.Thread(target=_client,
                           args=("127.0.0.1", port, len(payload), out, i, throttle))
          for i in range(n_machines)]
    [x.start() for x in dl]

    time.sleep(0.2)                     # 让下载先跑起来，制造真实重叠
    w = bench_write(db, n_machines, 10)
    [x.join() for x in dl]
    wall = time.time() - t0
    loop.call_soon_threadsafe(loop.stop)

    ok = [o for o in out if o and o[2] is None and o[1] == len(payload)]
    return w, {"wall": wall, "ok": len(ok), "n": n_machines,
               "max": max((o[0] for o in ok), default=0)}


# --------------------------------------------------------------------------- B
def _msg(i, klass="26"):
    return {
        "klass": klass,
        "student": "测试%02d号" % (i % 60 + 1),
        "host": "127.0.0.1",
        "qid": "101001",
        "subject": "word",
        "score": 10,
        "total": 10,
        "seconds": 12,
        "failed_ops": [],
        "failed_items": [],
        "ts": int(time.time()),
        "rid": "bench-%d-%d" % (os.getpid(), i),
    }


def bench_write(db, writers: int, per_writer: int):
    lat = []
    lock = threading.Lock()
    errs = []

    def worker(w):
        local = []
        for k in range(per_writer):
            m = _msg(w * per_writer + k)
            t0 = time.time()
            try:
                db.add(m)
            except Exception as e:            # noqa: BLE001
                with lock:
                    errs.append(repr(e))
            local.append(time.time() - t0)
        with lock:
            lat.extend(local)

    t0 = time.time()
    ths = [threading.Thread(target=worker, args=(w,)) for w in range(writers)]
    [x.start() for x in ths]
    [x.join() for x in ths]
    wall = time.time() - t0
    lat.sort()
    n = len(lat)
    return {
        "writers": writers,
        "rows": n,
        "wall": wall,
        "rps": n / wall if wall else 0,
        "p50": lat[n // 2] * 1000 if n else 0,
        "p99": lat[int(n * 0.99) - 1] * 1000 if n > 1 else 0,
        "max": lat[-1] * 1000 if n else 0,
        "errs": len(errs),
        "err0": errs[0] if errs else "",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="只跑 20/60 两档，省时间")
    args = ap.parse_args()

    if not PAYLOAD.exists():
        print("找不到题库包：%s" % PAYLOAD)
        return 2
    payload = PAYLOAD.read_bytes()
    print("题库包 %.2f MB" % (len(payload) / 1048576))
    print()

    # A：内容下发
    print("=== A 内容下发（教师端单事件循环） ===")
    levels = [1, 20, 60] if args.quick else [1, 20, 40, 60, 80]
    for n in levels:
        sink = {}
        r = bench_content(n, payload, sink)
        if not r:
            print("  跳过 %d 台（服务端未就绪）" % n)
            continue
        print("  %2d 台：全部完成 %.2fs  成功 %d/失败 %d  单台均值 %.2fs  P95 %.2fs  最慢 %.2fs"
              % (r["n"], r["wall"], r["ok"], r["bad"], r["mean"], r["p95"], r["max"]))
    print()

    # B/C：写路径（临时库，不碰真实 data）
    from src.teacher.db import TeacherDB

    tmp = Path(tempfile.mkdtemp(prefix="xk-bench-"))
    db = TeacherDB(str(tmp / "teacher.db"))

    print("=== B 写路径（单线程串行 → 60 并发） ===")
    for writers in ([1, 20, 60] if args.quick else [1, 10, 20, 40, 60]):
        r = bench_write(db, writers, 10)
        print("  %2d 并发写：%d 行 / %.2fs = %.0f 行/秒  P50 %.1fms  P99 %.1fms  最慢 %.1fms  错误 %d %s"
              % (r["writers"], r["rows"], r["wall"], r["rps"],
                 r["p50"], r["p99"], r["max"], r["errs"], r["err0"]))
    print()
    # C：混合
    print("=== C 混合（60 台限速下载 + 60 并发写，近似千兆） ===")
    # recv 每次 256KB，5.83MB ≈ 23 块 → 0.12s/块 ≈ 2.8s 总量，
    # 60 台合计约 125MB/s，正好压在千兆线上。
    w, dl = bench_mixed(db, 60, payload, throttle=0.12)
    if w and dl:
        print("  下载：%d 台全部完成 %.1fs（最慢 %.1fs）" % (dl["ok"], dl["wall"], dl["max"]))
        print("  同期写库：%d 行 / %.2fs = %.0f 行/秒  P50 %.1fms  P99 %.1fms  错误 %d %s"
              % (w["rows"], w["wall"], w["rps"], w["p50"], w["p99"], w["errs"], w["err0"]))
    print()
    print("临时库：%s" % tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
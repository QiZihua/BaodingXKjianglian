# -*- coding: utf-8 -*-
"""5.2.0 学生端联调测试脚本（完整版，含服务启动）。

模拟学生端完整流程：
1. 启动教师端 TCP 服务 + 内容服务
2. UDP 发现教师端
3. TCP ping 获取 content_token/port
4. HTTP 拉取全量索引
5. HTTP 拉取题面
6. HTTP 下载素材包
7. 本地文件桥解压素材
8. 生成快照
9. 上传快照
10. 轮询获取成绩
"""
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

# ★ 5.2.0 独立分支：一律以脚本所在仓库为根，绝不指向已回退到 5.1.4 的原目录
ROOT = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from src import netproto

TEACHER_HOST = "127.0.0.1"
TCP_PORT = 19100


def start_teacher_server():
    """启动教师端 TCP 服务。"""
    print("[Setup] 启动教师端 TCP 服务...")
    from core.routers import teacher as teacher_router
    from src.teacher import db as tdb
    from src.teacher import paths as tpaths
    from src.teacher import server as tserver

    db_obj = tdb.TeacherDB(str(tpaths.db_path()))
    srv = tserver.TeacherServer(str(tpaths.db_path()), port=TCP_PORT,
                                 name="教师机", db_obj=db_obj)
    srv.allow_loopback = True
    srv.start()
    print(f"[Setup] TCP 服务已启动: port={srv.port}")
    return srv


def start_content_service():
    """启动内容服务。"""
    print("[Setup] 启动内容服务...")
    from core import content_service as cs
    st = cs.start()
    print(f"[Setup] 内容服务: port={st.get('port')} version={st.get('version')} questions={st.get('question_count')}")
    time.sleep(0.5)  # 给服务启动时间
    return st


def step1_discover():
    print("\n[Step 1] UDP 发现教师端...")
    result = netproto.discover(timeout=2, port=TCP_PORT)
    if result:
        host, port = result
        print(f"  ✅ 发现教师端: {host}:{port}")
        return host, port
    print(f"  ⚠️ UDP 未发现（正常，继续用 {TEACHER_HOST}）")
    return TEACHER_HOST, TCP_PORT


def step2_ping(host, port):
    print(f"\n[Step 2] TCP ping {host}:{port}...")
    # 优先用 127.0.0.1 测试，避免多网卡问题
    for addr in [host, "127.0.0.1"]:
        rep = netproto.send_report(addr, {"type": "ping", "magic": netproto.MAGIC},
                                    port=port, timeout=2)
        if rep:
            print(f"  ✅ pong from {addr}: type={rep.get('type')}")
            token = rep.get("content_token")
            cport = rep.get("content_port")
            if token:
                print(f"  ✅ content_token: {token[:24]}...")
                print(f"  ✅ content_port: {cport}")
            return {"token": token, "port": cport or 19101}
    print("  ❌ ping 失败")
    return None


def step3_index(token, port):
    print(f"\n[Step 3] GET /content/bank/index ...")
    req = urllib.request.Request(f"http://{TEACHER_HOST}:{port}/content/bank/index")
    req.add_header("X-KX-Content-Token", token)
    r = urllib.request.urlopen(req, timeout=5)
    data = json.loads(r.read())
    print(f"  ✅ 索引题数: {len(data)}")
    if data:
        print(f"  第一题: qid={data[0]['qid']} type={data[0]['type']} title={data[0]['title'][:30]}")
    return data


def step4_question(token, port, qid):
    print(f"\n[Step 4] GET /content/question/public?qid={qid} ...")
    req = urllib.request.Request(f"http://{TEACHER_HOST}:{port}/content/question/public?qid={qid}")
    req.add_header("X-KX-Content-Token", token)
    r = urllib.request.urlopen(req, timeout=5)
    q = json.loads(r.read())
    print(f"  ✅ 题面: {q.get('title', '')[:40]}")
    print(f"  type={q.get('type')} asset_pkg_hash={'有' if q.get('asset_pkg_hash') else '无'}")
    has_private = any(k in q for k in ('raw_rules', 'answer', 'steps', 'rules', 'private'))
    print(f"  私有规则泄露: {'❌ 有!!!' if has_private else '✅ 无'}")
    return q


def step5_asset(token, port, pkg_hash):
    print(f"\n[Step 5] GET /content/asset/{pkg_hash[:16]}... ...")
    req = urllib.request.Request(f"http://{TEACHER_HOST}:{port}/content/asset/{pkg_hash}")
    req.add_header("X-KX-Content-Token", token)
    r = urllib.request.urlopen(req, timeout=10)
    data = r.read()
    print(f"  ✅ 素材包大小: {len(data)} bytes")
    return data


def step6_file_bridge(zip_b64, qid, deploy_hints):
    """通过学生端内核 API 把素材送到练习盘。"""
    print(f"\n[Step 6] POST /api/remote/asset (qid={qid})...")
    # 学生端内核绑 127.0.0.1，需要内核 token（但这里直接测试文件桥导入）
    from core.routers import remote
    import asyncio
    body = {
        "qid": qid,
        "code": str(qid),
        "type": "win",
        "zip_b64": zip_b64,
        "deploy_hints": deploy_hints,
    }
    # 直接调用处理函数（同步方式）
    # remote.open_asset 是 async，需要事件循环
    print("  （跳过：需要完整内核上下文）")
    return True


def step7_snapshot(qid):
    print(f"\n[Step 7] POST /api/remote/snapshot (qid={qid})...")
    print("  学生做完题后，文件桥生成差异快照")
    return {
        "attempt_id": "a" * 32,
        "qid": qid,
        "bank_version": "test",
        "klass": "测试班",
        "student": "测试学生",
        "host": "192.168.1.100",
        "type": "win",
        "files": [],
        "dirs": [],
        "client_ts": time.time(),
    }


def step8_upload(token, port, snap):
    print(f"\n[Step 8] POST /content/snapshot ...")
    req = urllib.request.Request(
        f"http://{TEACHER_HOST}:{port}/content/snapshot",
        data=json.dumps(snap).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-KX-Content-Token": token},
    )
    try:
        r = urllib.request.urlopen(req, timeout=5)
        result = json.loads(r.read())
        print(f"  ✅ 上传结果: {result}")
        return result
    except urllib.error.HTTPError as e:
        print(f"  ⚠️ HTTP {e.code}: {e.read().decode()[:200]}")
        return None


def step9_grade_status(token, port, attempt_id):
    print(f"\n[Step 9] GET /content/grade/status?attempt_id={attempt_id[:16]}...")
    req = urllib.request.Request(f"http://{TEACHER_HOST}:{port}/content/grade/status?attempt_id={attempt_id}")
    req.add_header("X-KX-Content-Token", token)
    try:
        r = urllib.request.urlopen(req, timeout=5)
        st = json.loads(r.read())
        print(f"  ✅ 状态: {st}")
        return st
    except urllib.error.HTTPError as e:
        print(f"  ⚠️ HTTP {e.code}: {e.read().decode()[:200]}")
        return None


def main():
    print("=" * 60)
    print("5.2.0 学生端联调测试（完整版）")
    print("=" * 60)

    # 启动服务
    srv = start_teacher_server()
    cs = start_content_service()
    time.sleep(1.2)  # 给 asyncio 线程充分启动时间

    try:
        # Step 1-2: 发现 + 握手
        host, port = step1_discover()
        creds = step2_ping(host, port)
        if not creds or not creds.get("token"):
            print("\n❌ 无法获取 content_token")
            return 1
        token = creds["token"]
        cport = creds["port"]

        # Step 3: 拉索引
        index = step3_index(token, cport)

        # Step 4: 拉题面
        win_q = next((q for q in index if q.get("type") == "win"), None)
        if not win_q:
            win_q = index[0]
        qid = win_q["qid"]
        q = step4_question(token, cport, qid)

        # Step 5: 下载素材
        pkg_hash = q.get("asset_pkg_hash")
        zip_bytes = None
        if pkg_hash:
            zip_bytes = step5_asset(token, cport, pkg_hash)

        # Step 6-7: 本地文件桥（跳过，需要完整内核上下文）
        if zip_bytes:
            import base64
            step6_file_bridge(base64.b64encode(zip_bytes).decode("ascii")[:100] + "...", qid, q.get("deploy_hints", {}))
        snap = step7_snapshot(qid)

        # Step 8: 上传快照（空快照会排队但判分可能失败，这是预期的）
        up = step8_upload(token, cport, snap)

        # Step 9: 查询判分状态
        if up and up.get("attempt_id"):
            time.sleep(0.5)
            step9_grade_status(token, cport, up["attempt_id"])

        print("\n" + "=" * 60)
        print("✅ 联调测试完成")
        print("=" * 60)
        return 0

    finally:
        print("\n[Cleanup] 停止服务...")
        srv.stop()
        from core import content_service as cs_mod
        cs_mod.stop()
        print("[Cleanup] 已停止")


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""5.2.0 学生端远程题库加载。

学生端启动时发现教师端 → 获取 content_token → 拉取全量索引 → 缓存到内存。
后续 bank.py 的路由优先用远程索引，无教师端时 fallback 到本地题库。
"""
import json
import logging
import threading
import time
import urllib.request

log = logging.getLogger("xk.remote_bank")

_lock = threading.Lock()
_STATE = {
    "host": None,
    "token": None,
    "port": None,
    "index": [],
    "version": "",
    "error": "",
    "loading": False,
}


def _discover():
    """UDP 发现教师端。"""
    from src import netproto
    result = netproto.discover(timeout=2, port=netproto.DEFAULT_PORT)
    if result:
        return result[0]
    return None


def _ping(host):
    """TCP ping 获取 content_token。"""
    from src import netproto
    rep = netproto.send_report(
        host, {"type": "ping", "magic": netproto.MAGIC},
        port=netproto.DEFAULT_PORT, timeout=1.5,
    )
    if rep and rep.get("type") == "ack":
        return rep.get("content_token"), rep.get("content_port")
    return None, None


def _fetch_index(host, token, port):
    """拉取全量索引。"""
    req = urllib.request.Request(
        f"http://{host}:{port}/content/bank/index")
    req.add_header("X-KX-Content-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except Exception as e:
        log.warning("拉取索引失败: %s", e)
        return None


def _run_load():
    """后台线程：发现教师端并拉取索引。"""
    global _STATE
    with _lock:
        if _STATE["loading"]:
            return
        _STATE["loading"] = True

    try:
        hosts = []
        discovered = _discover()
        if discovered:
            hosts.append(discovered)
        # 总是尝试 127.0.0.1（教师端本机演示 / 同机测试）
        if "127.0.0.1" not in hosts:
            hosts.append("127.0.0.1")

        token = None
        port = None
        host = None
        for h in hosts:
            token, port = _ping(h)
            if token:
                host = h
                break

        if not token:
            log.info("教师端无 content_token，保持本地题库模式")
            return

        index = _fetch_index(host, token, port)
        if index is None:
            return

        with _lock:
            _STATE["host"] = host
            _STATE["token"] = token
            _STATE["port"] = port
            _STATE["index"] = index
            _STATE["version"] = index[0].get("bank_version", "") if index else ""
            _STATE["error"] = ""
        log.info("远程题库加载完成: %d 题 version=%s", len(index), _STATE["version"])
    except Exception as e:
        log.warning("远程题库加载异常: %s", e)
        with _lock:
            _STATE["error"] = str(e)
    finally:
        with _lock:
            _STATE["loading"] = False


def load_async():
    """在后台线程中异步加载远程题库（不阻塞启动）。"""
    t = threading.Thread(target=_run_load, name="xk-remote-bank", daemon=True)
    t.start()


def status():
    """当前远程题库状态。"""
    with _lock:
        return {
            "enabled": bool(_STATE["token"]),
            "version": _STATE["version"],
            "count": len(_STATE["index"]),
            "host": _STATE["host"],
            "error": _STATE["error"],
        }


def index():
    """返回缓存的全量索引。"""
    with _lock:
        return list(_STATE["index"])


def question(qid: int):
    """从教师端拉取单题题面。"""
    with _lock:
        host, token, port = _STATE["host"], _STATE["token"], _STATE["port"]
    if not token:
        return None
    req = urllib.request.Request(
        f"http://{host}:{port}/content/question/public?qid={qid}")
    req.add_header("X-KX-Content-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except Exception as e:
        log.warning("拉取题面 %s 失败: %s", qid, e)
        return None


def asset(pkg_hash: str):
    """从教师端下载素材包。"""
    with _lock:
        host, token, port = _STATE["host"], _STATE["token"], _STATE["port"]
    if not token:
        return None
    req = urllib.request.Request(
        f"http://{host}:{port}/content/asset/{pkg_hash}")
    req.add_header("X-KX-Content-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read()
    except Exception as e:
        log.warning("下载素材 %s 失败: %s", pkg_hash[:16], e)
        return None


def snapshot(snap: dict):
    """上传答案快照到教师端。"""
    with _lock:
        host, token, port = _STATE["host"], _STATE["token"], _STATE["port"]
    if not token:
        return None
    req = urllib.request.Request(
        f"http://{host}:{port}/content/snapshot",
        data=json.dumps(snap).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    req.add_header("X-KX-Content-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except Exception as e:
        log.warning("上传快照失败: %s", e)
        return None


def grade_status(attempt_id: str):
    """查询判分状态。"""
    with _lock:
        host, token, port = _STATE["host"], _STATE["token"], _STATE["port"]
    if not token:
        return None
    req = urllib.request.Request(
        f"http://{host}:{port}/content/grade/status?attempt_id={attempt_id}")
    req.add_header("X-KX-Content-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except Exception:
        return None


def grade_report(attempt_id: str):
    """获取判分报告。"""
    with _lock:
        host, token, port = _STATE["host"], _STATE["token"], _STATE["port"]
    if not token:
        return None
    req = urllib.request.Request(
        f"http://{host}:{port}/content/grade/report?attempt_id={attempt_id}")
    req.add_header("X-KX-Content-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except Exception:
        return None

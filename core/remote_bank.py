# -*- coding: utf-8 -*-
"""5.2.0 学生端远程题库加载。

学生端启动时发现教师端 → 获取 content_token → 拉取全量索引 → 缓存到内存。
后续 bank.py 的路由优先用远程索引，无教师端时 fallback 到本地题库。
"""
import json
import logging
import threading
import time
import urllib.error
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


# 索引拉取的重试计数：学生端常比教师端先启动（或者教师端正在构建内容包），
# 一次失败就永久卡在"本地题库"是致命的 —— 界面会一直显示 0 题。
_RETRY_MAX = 24          # 每次间隔 5 秒，最多约 2 分钟
_retry_count = 0


def _schedule_retry() -> None:
    """索引没拉到：5 秒后再来一次（有上限，不会无限空转）。"""
    global _retry_count
    with _lock:
        if _retry_count >= _RETRY_MAX:
            log.warning("远程题库重试已达上限（%d 次），保持当前状态", _retry_count)
            return
        _retry_count += 1
        n = _retry_count
    log.info("远程题库稍后重试（第 %d 次）", n)
    t = threading.Timer(5.0, load_async)
    t.daemon = True
    t.start()


def _run_load():
    """后台线程：发现教师端并拉取索引。"""
    global _STATE, _retry_count
    with _lock:
        if _STATE["loading"]:
            return
        _STATE["loading"] = True

    try:
        hosts = []
        with _lock:
            old_ver = _STATE["version"]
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
            # 教师端还没起来（学生端常常先开机）。以前这里直接 return，
            # 结果学生端整节课都是"未连接" —— 必须重试。
            log.info("教师端无 content_token，稍后重试")
            _schedule_retry()
            return

        # ★ 先记住连接信息：即使索引这次没拉到（教师端内容还在构建），
        #   也已"连上教师端"，后续 note_version 才能据此触发重拉。
        with _lock:
            _STATE["host"] = host
            _STATE["token"] = token
            _STATE["port"] = port

        index = _fetch_index(host, token, port)
        if index is None:
            with _lock:
                if not _STATE["version"]:
                    _STATE["error"] = "教师端内容尚未就绪"
            _schedule_retry()
            return

        # 版本以 manifest 派生的 /content/health 为准，而不是 index[0].bank_version：
        # 两者万一不一致（内容包打包错误、或者老师手工换过文件），用 index 里的
        # 值会让学生端永远认为"不是这个版本"→ 每 20 秒重拉一次，界面永远不刷新。
        ver = ""
        try:
            with urllib.request.urlopen(
                    f"http://{host}:{port}/content/health", timeout=4) as r:
                ver = str(json.loads(r.read()).get("bank_version") or "")
        except Exception:  # noqa: BLE001  （health 取不到就退回索引里的值）
            ver = ""
        if not ver:
            ver = str(index[0].get("bank_version", "")) if index else ""

        with _lock:
            _STATE["host"] = host
            _STATE["token"] = token
            _STATE["port"] = port
            _STATE["index"] = index
            _STATE["version"] = ver
            _STATE["error"] = ""
            new_ver = _STATE["version"]
            changed = bool(new_ver) and new_ver != old_ver
            _retry_count = 0
        log.info("远程题库加载完成: %d 题 version=%s", len(index), new_ver)
        if changed:
            # 题库热更新后重拉的索引：让界面重画题目栏（新增/删除的题立刻可见）
            try:
                from . import events as _events
                _events.notify_threadsafe(
                    {"type": "bank", "version": new_ver, "count": len(index)})
            except Exception:  # noqa: BLE001  （事件通道不可用不影响索引生效）
                pass
    except Exception as e:
        log.warning("远程题库加载异常: %s", e)
        with _lock:
            _STATE["error"] = str(e)
    finally:
        with _lock:
            _STATE["loading"] = False


# 版本巡检：间隔 20 秒。教师端 /content/health 免 token、只回两个字段，
# 代价可忽略；比依赖教室轮询通道可靠（那条通道要求已登记身份 + 已发现教师端）。
_WATCH_GAP = 20.0
_watch_started = False


def _watch_loop():
    """定时问一次教师端内容版本，变了就重拉索引。

    这是「题库热更新、学生端软件不更新」的兜底通道：老师装了补丁、下课后
    切换版本，学生机不需要重启、也不需要重新登记，20 秒内自己跟上。
    """
    seen = ""
    while True:
        time.sleep(_WATCH_GAP)
        try:
            with _lock:
                host, port = _STATE["host"], _STATE["port"]
            if not host or not port:
                log.debug("内容巡检：还没连上教师端，跳过")
                continue
            url = f"http://{host}:{port}/content/health"
            with urllib.request.urlopen(url, timeout=4) as r:
                d = json.loads(r.read())
            v = str(d.get("bank_version") or "")
            if v != seen:
                log.info("内容巡检：教师端当前版本 %s", v[-16:] or "（空）")
                seen = v
            note_version(v)
        except Exception as e:  # noqa: BLE001  （教师端临时不在线就下一轮再问）
            log.debug("内容巡检失败：%s", e)
            continue


def _ensure_watch() -> None:
    global _watch_started
    with _lock:
        if _watch_started:
            return
        _watch_started = True
    t = threading.Thread(target=_watch_loop, name="xk-content-watch", daemon=True)
    t.start()


def load_async():
    """在后台线程中异步加载远程题库（不阻塞启动）。"""
    _ensure_watch()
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


def _refresh_token() -> bool:
    """重新发现教师端并 ping 换一个新 token。

    ★ 教师端重启后 ``content_token`` 会变（首次生成后已落库，正常情况下不再变；
      但换了机器 / 清了教师端数据 / 手工指定过环境变量时仍会变）。学生端
      启动时只 ping 一次，之后一直用旧 token —— 不重试的话，教师端一重启，
      全班学生端就"明明连着却什么都拉不到"。
    """
    hosts = []
    d = _discover()
    if d:
        hosts.append(d)
    with _lock:
        cur = _STATE["host"]
    if cur and cur not in hosts:
        hosts.append(cur)
    if "127.0.0.1" not in hosts:
        hosts.append("127.0.0.1")
    for h in hosts:
        token, port = _ping(h)
        if token:
            with _lock:
                _STATE["host"] = h
                _STATE["token"] = token
                _STATE["port"] = port
            log.info("内容服务 token 已刷新（教师端重启或换 token 后自愈）")
            return True
    log.warning("内容服务 token 刷新失败：教师端可能已下线")
    return False


def _request(path: str, *, data=None, timeout: float = 5.0, raw: bool = False):
    """带 token 请求内容服务；401 时自动换 token 重试一次。

    返回解析后的 JSON（或 raw=True 时的 bytes）；失败返回 None。
    """
    bad_token = False
    for attempt in (0, 1):
        with _lock:
            host, token, port = _STATE["host"], _STATE["token"], _STATE["port"]
        if not token:
            return None
        req = urllib.request.Request(
            f"http://{host}:{port}{path}",
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        req.add_header("X-KX-Content-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                return body if raw else json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt == 0:
                bad_token = True
                if _refresh_token():
                    continue
                return None
            log.warning("请求 %s 失败: HTTP %s", path, e.code)
            return None
        except Exception as e:  # noqa: BLE001
            log.warning("请求 %s 失败: %s", path, e)
            if bad_token:
                return None
            return None
    return None


def question(qid: int):
    """从教师端拉取单题题面。"""
    return _request(f"/content/question/public?qid={qid}")


def asset(pkg_hash: str):
    """从教师端下载素材包。"""
    return _request(f"/content/asset/{pkg_hash}", timeout=10.0, raw=True)


def snapshot(snap: dict):
    """上传答案快照到教师端。"""
    return _request("/content/snapshot",
                    data=json.dumps(snap).encode("utf-8"), timeout=8.0)


def grade_status(attempt_id: str):
    """查询判分状态。"""
    return _request(f"/content/grade/status?attempt_id={attempt_id}")


def grade_report(attempt_id: str):
    """获取判分报告。"""
    return _request(f"/content/grade/report?attempt_id={attempt_id}")


def note_version(version: str) -> None:
    """教师端报过来的内容包版本：与本机不一致就后台重拉索引。

    这是「题库热更新、学生端软件不更新」的关键一环 —— 老师下课后换了版本，
    已经在跑的学生端必须自己跟上，否则新加的题永远刷不出来。

    三种情况都要重拉：
      · 版本号变了（老师装了补丁 / 切了版本）；
      · 本机索引是空的（启动时教师端内容还没构建完，当时拉失败了）；
      · 本机还没连上（启动时教师端不在线，现在上线了）。
    """
    v = str(version or "").strip()
    if not v:
        return
    with _lock:
        cur = _STATE["version"]
        empty = not _STATE["index"]
        ready = bool(_STATE["token"])
    if v == cur and ready and not empty:
        return
    log.info("教师端内容版本 %s（本机 %s，索引 %d 题），重拉",
             v[:16], (cur or "?")[:16], 0 if empty else len(_STATE["index"]))
    load_async()

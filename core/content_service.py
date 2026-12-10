# -*- coding: utf-8 -*-
"""教师端内容服务（5.2.0）。

**独立 app / 独立端口 / 独立 token**，与只绑 127.0.0.1 的内核 HTTP 严格分开：
    · 内核 HTTP/WS：教师端本机 WebView 用，绝不暴露到局域网；
    · 内容服务：学生端拉题库索引、公开题面、素材包，以及后续上传答案快照。

只提供最小只读路由；question_private.json 只留在磁盘，永远不注册任何读取接口。
"""
import asyncio
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from .schemas import GradeReportData
from src import contentpack
from src.teacher import db as tdb
from src.teacher import paths as tpaths

DEFAULT_PORT = 19101
# P1-4：默认仍绑全部网卡（学生端要能连教师机），但管理员可用环境变量显式收窄；
# 快照上限留 8MB，远大于正常文件差异快照，挡的是误传整盘/恶意大包。
BIND_HOST = os.environ.get("XK_CONTENT_BIND", "0.0.0.0")
MAX_SNAPSHOT_BYTES = int(os.environ.get("XK_SNAPSHOT_MAX_BYTES", "8388608"))
MAX_SNAPSHOT_CONCURRENCY = 16
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://tauri.localhost",
    "tauri://localhost",
]


@dataclass
class _State:
    root: Path = field(default_factory=lambda: tpaths.user_dir() / "content")
    version: str = ""
    previous: str = ""
    manifest: dict = field(default_factory=dict)
    index: list = field(default_factory=list)
    public: dict = field(default_factory=dict)
    enabled_types: set = field(default_factory=set)
    token: str = ""
    port: int = DEFAULT_PORT
    server = None
    thread = None
    error: str = ""
    # 8.1：后台自动构建的进度状态（前端「正在准备题库内容…」读这里）
    build: dict = field(default_factory=lambda: {
        "active": False, "stage": "", "version": "", "error": "",
    })
    # 2026-12-10：内容服务自检（accept 循环死了也能自己爬起来，见 _self_check）
    selfcheck: dict = field(default_factory=lambda: {
        "ok": True, "last_ok": 0, "fails": 0, "restarts": 0, "error": "",
    })
    _lock: threading.RLock = field(default_factory=threading.RLock)


STATE = _State()
_SELFCHECK = [False]      # 自检线程是否已启动（进程内只起一条）


def _db():
    # ★ 2026-12-10：必须用进程内单例。原来每次调用都新建 TeacherDB
    #   （= 新写连接 + 重跑建表迁移），一次课下来漏出几十条连接互抢写锁，
    #   正是「全班不能评分」的根因之一。见 src/teacher/db.py 的 shared()。
    return tdb.shared()


def _flag(name: str, value: str = "") -> str:
    d = _db()
    if value:
        d.set_flag(name, value)
        return value
    return d.get_flag(name)


def _clear_flag(name: str) -> None:
    """把 flag 置空 —— 注意 _flag(name, "") 是「读」，清不掉。"""
    try:
        _db().set_flag(name, "")
    except Exception:  # noqa: BLE001
        pass


def token() -> str:
    """内容服务 token。

    ★ 必须**跨重启保持稳定**：学生端在启动时 ping 一次拿到 token 并一直用，
      如果教师端每次启动都随机换 token，那么教师端一重启（关机、崩溃重启、
      装补丁后重启）全部学生端立刻 401 —— 拉不到题面、传不了快照，
      而学生端并不知道要重新 ping。首次生成后落进教师端库，重启沿用。
    """
    if STATE.token:
        return STATE.token
    env = (os.environ.get("XK_CONTENT_TOKEN") or "").strip()
    if env:
        STATE.token = env
        return env
    saved = ""
    try:
        saved = _flag("content_token")
    except Exception:  # noqa: BLE001  （库还没就绪时退回随机值，不阻断启动）
        saved = ""
    if not saved:
        saved = secrets.token_urlsafe(24)
        try:
            _flag("content_token", saved)
        except Exception:  # noqa: BLE001
            pass
    STATE.token = saved
    return saved


def port() -> int:
    try:
        return int(os.environ.get("XK_CONTENT_PORT") or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT


def status() -> dict:
    with STATE._lock:
        return {
            "ok": True,
            "version": STATE.version,
            "previous_version": STATE.previous,
            "pending_version": _pending_version(),
            "port": STATE.port,
            "token": token(),
            "question_count": len(STATE.index),
            "enabled_types": sorted(STATE.enabled_types),
            "manifest": {
                k: STATE.manifest.get(k)
                for k in ("bank_version", "source_hash", "rule_patch_version",
                          "grader_engine_version", "required_student_protocol",
                          "created_at", "counts")
            },
            "versions": versions(),
            "error": STATE.error,
            "build": dict(STATE.build),
            # ★ 2026-12-10：内容服务的活体状态。
            #   listening=False + error 有值 = 端口被占/没起来；
            #   selfcheck.fails>0 = 自检连续失败（学生端这时候是连不上的）。
            "listening": bool(STATE.thread and STATE.thread.is_alive()),
            "selfcheck": dict(STATE.selfcheck),
        }


def versions() -> list:
    out = []
    if not STATE.root.exists():
        return out
    for p in STATE.root.iterdir():
        if not p.is_dir() or p.name.startswith((".staging-", ".bak-")):
            continue
        mf = p / "manifest.json"
        if not mf.is_file():
            continue
        try:
            m = contentpack.load_json(mf)
            if m.get("format") == contentpack.CONTENT_FORMAT:
                out.append(m.get("bank_version") or p.name)
        except Exception:
            continue
    return sorted(out)


def reload() -> dict:
    """从 flags.content_version 重新装载当前内容版本。"""
    with STATE._lock:
        STATE.root.mkdir(parents=True, exist_ok=True)
        version = _flag("content_version")
        STATE.previous = _flag("content_prev_version")
        if not version or version not in versions():
            all_v = versions()
            version = all_v[-1] if all_v else ""
            if version:
                _flag("content_version", version)
        STATE.version = version
        STATE.manifest = {}
        STATE.index = []
        STATE.public = {}
        STATE.enabled_types = set()
        STATE.error = ""
        if not version:
            return status()
        root = STATE.root / version
        try:
            manifest = contentpack.load_json(root / "manifest.json")
            check = contentpack.validate_manifest(manifest, root, strict=True)
            if not check["ok"]:
                raise RuntimeError("；".join(check["problems"][:3]))
            STATE.manifest = manifest
            STATE.index = contentpack.load_json(root / "question_index.json")
            pub = contentpack.load_json(root / "question_public.json")
            STATE.public = {str(q["qid"]): q for q in pub}
            configured = _flag("content_enabled_types")
            types = json.loads(configured) if configured else (
                manifest.get("enabled_remote_types") or [])
            STATE.enabled_types = {str(x) for x in types}
        except Exception as e:  # noqa: BLE001
            STATE.error = "%s: %s" % (type(e).__name__, e)
        return status()


def activate(version: str) -> dict:
    if version not in versions():
        raise ValueError("内容版本不存在：%s" % version)
    old = _flag("content_version")
    if old and old != version:
        _flag("content_prev_version", old)
    _flag("content_version", version)
    st = reload()
    cleanup()
    return st


def cleanup(keep: int = 3) -> dict:
    """保留最近 keep 个版本，删除更老的（保护当前版本和 pending_version）。"""
    import shutil
    import logging
    log = logging.getLogger("xk.content")
    protected = {STATE.version, STATE.previous, _flag("content_pending_version")}
    protected.discard("")
    protected.discard(None)

    dirs = []
    if not STATE.root.exists():
        return {"kept": 0, "removed": 0}
    for p in STATE.root.iterdir():
        if not p.is_dir() or p.name.startswith((".", "_")):
            continue
        mf = p / "manifest.json"
        mtime = mf.stat().st_mtime if mf.is_file() else p.stat().st_mtime
        dirs.append((mtime, p.name, p))
    dirs.sort(reverse=True)

    kept = []
    removed = []
    for mtime, name, p in dirs:
        if name in protected or len(kept) < keep:
            kept.append(name)
        else:
            try:
                shutil.rmtree(p)
                removed.append(name)
            except Exception as e:  # noqa: BLE001
                log.warning("清理旧版本失败 %s: %s", name, e)
    if removed:
        log.info("内容版本清理完成：保留 %s，删除 %s", kept, removed)
    return {"kept": kept, "removed": removed}


def rollback() -> dict:
    cur = _flag("content_version")
    prev = _flag("content_prev_version")
    if not prev or prev not in versions():
        raise ValueError("没有可回滚的上一版本")
    _flag("content_prev_version", cur)
    _flag("content_version", prev)
    return reload()


def set_enabled_types(types) -> dict:
    # ★ 全量迁移：题库选择题 type=choice，白名单口径必须与题库一致。
    #   single/judge 只作为旧配置读入时归一到 choice，不再写回。
    ok = {"word", "excel", "ppt", "win", "net", "choice", "single", "judge"}
    vals = {str(x) for x in (types or [])}
    if "single" in vals or "judge" in vals:
        vals = (vals - {"single", "judge"}) | {"choice"}
    unknown = vals - ok
    if unknown:
        raise ValueError("未知题型：" + ", ".join(sorted(unknown)))
    _flag("content_enabled_types", json.dumps(sorted(vals), ensure_ascii=False))
    return reload()


def import_xkpack(path: str) -> dict:
    """校验并导入 xkpack；只在全部通过后才切换版本。"""
    src = Path(str(path or ""))
    if not src.is_file():
        raise FileNotFoundError("找不到 xkpack：%s" % src)
    STATE.root.mkdir(parents=True, exist_ok=True)
    staging = STATE.root / (".staging-" + uuid.uuid4().hex)
    try:
        with zipfile.ZipFile(src) as z:
            names = z.namelist()
            if "manifest.json" not in names:
                raise ValueError("xkpack 缺 manifest.json")
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            expected = set(contentpack.CONTENT_FILES)
            expected |= {str(r) for r in (manifest.get("files") or {}).keys()}
            for rel in expected:
                r = contentpack.safe_rel(rel)
                if r not in names:
                    raise ValueError("xkpack 缺文件：%s" % r)
            for rel in names:
                contentpack.safe_rel(rel)          # 拒绝 zip slip
                target = staging / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(rel))
        check = contentpack.validate_manifest(manifest, staging, strict=True)
        if not check["ok"]:
            raise RuntimeError("xkpack 校验失败：" + "；".join(check["problems"][:5]))
        version = str(manifest.get("bank_version") or "").strip()
        if not version:
            raise ValueError("manifest 缺 bank_version")
        target = STATE.root / version
        backup = None
        if target.exists():
            backup = STATE.root / (".bak-" + version + "-" + time.strftime("%Y%m%d%H%M%S"))
            target.rename(backup)
        staging.rename(target)
        return activate(version)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _pending_version() -> str:
    """待生效版本（下课后才切换）。版本目录已不存在时自动作废。"""
    v = _flag("content_pending_version")
    if not v:
        return ""
    try:
        if v not in versions():
            _clear_flag("content_pending_version")
            return ""
    except Exception:  # noqa: BLE001
        return ""
    return v


# --------------------------------------------------------------------------- 增量补丁
def patches_dir() -> Path:
    d = STATE.root / "patches"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session_on() -> bool:
    """当前是否有课在上 —— 决定补丁是「立即生效」还是「等下课」。"""
    try:
        return bool(_db().session())
    except Exception:  # noqa: BLE001
        return False


def _write_source(version: str, kind: str, name: str = "",
                  base_version: str = "", size: int = 0) -> None:
    try:
        contentpack.write_json(STATE.root / version / "source.json", {
            "kind": kind, "name": name,
            "base_version": base_version, "size": int(size or 0),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
    except Exception:  # noqa: BLE001
        pass


def preview_patch(path: str) -> dict:
    """只试算不改动：返回逐题明细，供老师确认。"""
    from . import content_patch as cpatch
    if not STATE.version:
        raise RuntimeError("当前还没有可用的内容版本，无法计算补丁差异")
    return cpatch.preview(path, STATE.root / STATE.version)


def _find_chain(start: str, goal: str, max_steps: int = 6) -> list:
    """在本机补丁库里找 start → goal 的连续补丁链（按 base→target 串联）。

    返回 [(补丁文件, 该步目标版本), …]；找不到返回 []。
    只读 patch.json，不解压内容，几十个补丁也是毫秒级。
    """
    from . import content_patch as cpatch
    edges: dict = {}
    try:
        files = sorted(patches_dir().glob("*.xkpack"))
    except Exception:  # noqa: BLE001
        files = []
    for f in files:
        try:
            d = cpatch.read(f)["descriptor"]
        except Exception:  # noqa: BLE001
            continue
        b = str(d.get("base_version") or "")
        t = str(d.get("target_version") or "")
        if b and t and b != t:
            edges.setdefault(b, []).append((t, f))
    if not edges:
        return []

    from collections import deque
    q = deque([(start, [])])
    seen = {start}
    while q:
        cur, path = q.popleft()
        if cur == goal:
            return path
        if len(path) >= max_steps:
            continue
        for t, f in edges.get(cur, []):
            if t in seen:
                continue
            seen.add(t)
            q.append((t, path + [(f, t)]))
    return []


def import_patch(path: str, now: bool = False) -> dict:
    """导入增量补丁：校验 → 落成新版本目录 → （下课后）生效。

    · 当前版本不等于补丁基线时，**自动链式补齐**：从本机补丁库找一条
      当前 → 基线的连续补丁链，逐个叠加到同一份 staging，
      最后一次性落成目标版本（不产生中间版本，也不会被 cleanup 清掉）。
    · now=True 或当前没有课在上 → 立即切换；否则记为待生效，下课后切换。
    """
    from . import content_patch as cpatch
    src = Path(str(path or ""))
    patch = cpatch.read(src)
    desc = patch["descriptor"]
    base_version = str(desc.get("base_version") or "")
    target = str(desc.get("target_version") or "")

    if not STATE.version:
        raise RuntimeError("当前还没有可用的内容版本，无法应用补丁")
    if target in versions():
        raise ValueError("目标版本 %s 已存在（这个补丁可能已经装过）" % target)

    current = STATE.version
    chain: list = []
    if base_version != current:
        chain = _find_chain(current, base_version)
        if not chain:
            raise ValueError(
                "补丁基线不匹配：当前是 %s，补丁要求 %s；本机补丁库里也没有可补齐的中间补丁。"
                "请先导入中间版本的补丁，或改用针对当前版本生成的补丁。"
                % (current, base_version))

    STATE.root.mkdir(parents=True, exist_ok=True)
    staging = STATE.root / (".staging-" + uuid.uuid4().hex)
    applied = [current]
    try:
        shutil.copytree(STATE.root / current, staging)
        for f, step_target in chain:
            cpatch.overlay(staging, cpatch.read(f))
            applied.append(str(step_target))
        cpatch.overlay(staging, patch)
        applied.append(target)

        manifest = contentpack.load_json(staging / "manifest.json")
        if str(manifest.get("bank_version") or "") != target:
            raise ValueError("补丁 manifest 的 bank_version 与 patch.json 的 target_version 不一致")
        check = contentpack.validate_manifest(manifest, staging, strict=True)
        if not check["ok"]:
            raise RuntimeError("补丁校验失败：" + "；".join(check["problems"][:5]))
        target_dir = STATE.root / target
        if target_dir.exists():
            target_dir.rename(STATE.root / (".bak-" + target + "-" + time.strftime("%Y%m%d%H%M%S")))
        staging.rename(target_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # 补丁包本身留档：老师换机 / 重装后还能再用
    try:
        saved = patches_dir() / src.name
        if saved.resolve() != src.resolve():
            shutil.copy2(src, saved)
    except Exception:  # noqa: BLE001
        pass
    try:
        _size = src.stat().st_size
    except OSError:
        _size = 0
    _write_source(target, "patch", src.name, base_version=base_version, size=_size)
    # 记录补齐链（换机后能看出「这一版是叠了几步上来的」）
    try:
        contentpack.write_json(STATE.root / target / "source.json", {
            "kind": "patch", "name": src.name,
            "base_version": base_version, "size": int(_size or 0),
            "lineage": applied,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
    except Exception:  # noqa: BLE001
        pass

    if now or not _session_on():
        st = activate(target)
        st["applied_now"] = True
        st["chain"] = applied
        return st
    _flag("content_pending_version", target)
    st = status()
    st["applied_now"] = False
    st["chain"] = applied
    return st


def apply_pending() -> dict:
    """把待生效版本切上来（下课 / 紧急切换都走这里）。"""
    v = _flag("content_pending_version")
    if not v:
        return {"applied": False, "version": "", "reason": "没有待生效的补丁"}
    if v not in versions():
        _clear_flag("content_pending_version")
        return {"applied": False, "version": v, "reason": "待生效版本已不存在"}
    st = activate(v)
    _clear_flag("content_pending_version")
    return {"applied": True, "version": v, "status": st}


def clear_pending() -> dict:
    v = _flag("content_pending_version")
    _clear_flag("content_pending_version")
    return {"cleared": bool(v), "version": v, "status": status()}


def history() -> dict:
    """版本清单（含来源、题量、时间、当前/待生效标记），给设置页展示与切回。"""
    pending = _pending_version()
    items = []
    for v in versions():
        root = STATE.root / v
        try:
            m = contentpack.load_json(root / "manifest.json")
        except Exception:  # noqa: BLE001
            continue
        counts = m.get("counts") or {}
        total = sum(int(x or 0) for x in counts.values()) if isinstance(counts, dict) else 0
        source = {"kind": "built", "name": ""}
        try:
            sp = root / "source.json"
            if sp.is_file():
                source = contentpack.load_json(sp)
        except Exception:  # noqa: BLE001
            pass
        created = str(m.get("created_at") or "")
        if not created:
            try:
                created = time.strftime("%Y-%m-%dT%H:%M:%S",
                                        time.localtime((root / "manifest.json").stat().st_mtime))
            except OSError:
                created = ""
        patch_name = str(source.get("name") or "")
        patch_path = ""
        if patch_name:
            try:
                cand = patches_dir() / patch_name
                if cand.is_file():
                    patch_path = str(cand)
            except Exception:  # noqa: BLE001
                patch_path = ""
        items.append({
            "version": v,
            "questions": total,
            "counts": counts,
            "rule_patch_version": m.get("rule_patch_version") or "",
            "grader_engine_version": m.get("grader_engine_version") or "",
            "created_at": created,
            "source": source.get("kind") or "built",
            "source_name": patch_name,
            "source_base": str(source.get("base_version") or ""),
            "source_size": int(source.get("size") or 0),
            "patch_path": patch_path,
            "current": v == STATE.version,
            "pending": v == pending,
        })
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return {"ok": True, "items": items, "pending": pending,
            "versions": versions(), "keep": 3}


def _make_app() -> FastAPI:
    app = FastAPI(title="信考讲练内容服务", version="5.2.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-KX-Content-Token"],
        allow_credentials=False,
    )

    @app.middleware("http")
    async def _auth(request: Request, call_next):
        if request.url.path == "/content/health":
            return await call_next(request)
        got = request.headers.get("X-KX-Content-Token", "") \
            or request.query_params.get("token", "")
        if not hmac.compare_digest(got, token()):
            return JSONResponse(status_code=401, content={"error": "内容服务 token 无效"})
        return await call_next(request)

    @app.get("/content/health")
    async def health():
        st = status()
        return {
            "ok": True,
            "api": "content/1",
            "bank_version": st["version"],
            "question_count": st["question_count"],
        }

    @app.get("/content/bank/manifest")
    async def manifest():
        if not STATE.manifest:
            raise HTTPException(503, "教师端内容尚未就绪")
        return STATE.manifest

    @app.get("/content/bank/index")
    async def index():
        return STATE.index

    @app.get("/content/question/public")
    async def question(qid: int = 0):
        q = STATE.public.get(str(qid))
        if not q:
            raise HTTPException(404, "题目不存在：%s" % qid)
        return q

    @app.get("/content/asset/manifest/{pkg_hash}")
    async def asset_manifest(pkg_hash: str):
        if not HASH_RE.match(pkg_hash):
            raise HTTPException(400, "非法素材包哈希")
        p = STATE.root / STATE.version / "asset_file.json"
        if not p.is_file():
            raise HTTPException(503, "内容尚未就绪")
        recs = contentpack.load_json(p)
        rec = recs.get(pkg_hash)
        if not rec:
            raise HTTPException(404, "素材清单不存在")
        return rec

    @app.get("/content/asset/{pkg_hash}")
    async def asset(pkg_hash: str):
        if not HASH_RE.match(pkg_hash):
            raise HTTPException(400, "非法素材包哈希")
        p = STATE.root / STATE.version / "assets" / (pkg_hash + ".zip")
        if not p.is_file():
            raise HTTPException(404, "素材包不存在")
        return FileResponse(str(p), media_type="application/zip",
                            filename=pkg_hash + ".zip")

    snap_active = 0

    @app.post("/content/snapshot")
    async def snapshot(request: Request, body: dict):
        """学生端上传答案快照 → 教师端排队判分（规则绝不下发）。"""
        nonlocal snap_active
        clen = request.headers.get("content-length", "")
        if clen.isdigit() and int(clen) > MAX_SNAPSHOT_BYTES:
            raise HTTPException(413, "快照过大")
        if snap_active >= MAX_SNAPSHOT_CONCURRENCY:
            raise HTTPException(429, "判分队列忙，请稍后重试")
        aid = str(body.get("attempt_id") or "")
        if not re.match(r"^[0-9a-f]{32}$", aid):
            raise HTTPException(400, "非法 attempt_id")
        payload = json.dumps(body, ensure_ascii=False)
        if len(payload.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise HTTPException(413, "快照过大")
        # ★ 2026-12-10：判分队列有上限，满了直接回 429（学生端会提示重试），
        #   而不是无限开线程把内核和 teacher.db 一起拖死。
        from .services import teacher_grade as _tg
        if _tg.queue_depth() >= _tg.QUEUE_MAX:
            raise HTTPException(429, "教师端判分排队太多，请稍后重试")
        inbox = STATE.root / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        p = inbox / (aid + ".json")
        snap_active += 1
        try:
            p.write_text(payload, encoding="utf-8")
            # P1-4：留来源 IP 与时间，现场排查「谁把这个 attempt 判成这样」。
            body["client_ip"] = request.client.host if request.client else ""
            body["received_at"] = int(time.time())
            from .services import teacher_grade
            if not teacher_grade.type_enabled(body):
                raise HTTPException(403, "该题型尚未开放远程判分，请联系老师开启")
            queued = teacher_grade.enqueue(body)
        finally:
            snap_active -= 1
        return {"ok": True, "attempt_id": aid, "queued": queued}

    @app.post("/content/rebuild")
    async def rebuild():
        """手动触发重建（失败态「重试构建」按钮）。后台进行，立即返回状态。"""
        ensure_built(force=True)
        return status()

    @app.get("/content/grade/status")
    async def grade_status(attempt_id: str = ""):
        d = _db()
        st = d.attempt_state(attempt_id)
        if not st:
            raise HTTPException(404, "评分任务不存在")
        return st

    @app.get("/content/grade/report", response_model=GradeReportData)
    async def grade_report(attempt_id: str = ""):
        d = _db()
        st = d.attempt_state(attempt_id)
        if not st:
            raise HTTPException(404, "评分任务不存在")
        if st.get("state") == "done":
            rep = d.report_detail(attempt_id)
            if rep:
                return rep
        if st.get("state") == "failed":
            raise HTTPException(500, st.get("error") or "判分失败")
        raise HTTPException(202, "判分进行中")

    return app


def _port_owner_hint(p: int) -> str:
    """端口被占时给一句人话（现场老师/运维看得懂）。"""
    return ("内容服务端口 %d 已被占用：多半是上一次的内核没退干净"
            "（任务管理器里结束 xk-core.exe 后再启动）" % p)


def _probe_listening(p: int, timeout: float = 0.4) -> bool:
    """本机连一下端口：连得上 = 已经有人在 listen。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", p))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass


def _self_check_loop(skip: int = 15, fails_to_restart: int = 2) -> None:
    """内容服务存活自检：**每 15 秒真的打一次 HTTP**，不通就重启。

    ★ 为什么不能用「端口还在不在」判断：2026-12-10 事故里 19101 的
      accept 循环被旧内核带死了（WinError 64），端口照样在 netstat 里、
      进程也活着，但任何新连接都不会被受理 —— 学生端表现就是「不能评分」，
      而教师端所有状态都显示正常。只有真发一个请求、拿不到响应才算死。
    """
    import http.client

    while True:
        time.sleep(skip)
        ok = False
        err = ""
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port(), timeout=3.0)
            conn.request("GET", "/content/status")
            resp = conn.getresponse()
            resp.read(256)
            ok = resp.status == 200
            if not ok:
                err = "HTTP %d" % resp.status
            conn.close()
        except Exception as e:  # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
        with STATE._lock:
            sc = STATE.selfcheck
            if ok:
                sc["ok"] = True
                sc["last_ok"] = int(time.time())
                sc["fails"] = 0
                sc["error"] = ""
                continue
            sc["ok"] = False
            sc["fails"] = int(sc.get("fails") or 0) + 1
            sc["error"] = err
            fails = sc["fails"]
        if fails < fails_to_restart:
            continue
        # 连续失败 → 停掉旧 server，重启一个新的监听
        _log_selfcheck("content_selfcheck_dead",
                       "第 %d 次自检失败（%s），重启内容服务" % (fails, err))
        stop()
        for _ in range(20):                      # 等旧线程退出，最多 10 秒
            if not (STATE.thread and STATE.thread.is_alive()):
                break
            time.sleep(0.5)
        with STATE._lock:
            STATE.selfcheck["restarts"] = int(STATE.selfcheck.get("restarts") or 0) + 1
            STATE.selfcheck["fails"] = 0
        start()


def _log_selfcheck(tag: str, msg: str) -> None:
    try:
        from src import diaglog
        diaglog.log(tag, msg)
    except Exception:  # noqa: BLE001
        pass


def start() -> dict:
    """在教师端进程内启动独立内容服务（失败不拖垮教师端）。"""
    if STATE.thread and STATE.thread.is_alive():
        return status()
    # ★ 自检线程**先起**（哪怕这次绑定失败）：端口被残留内核占着时，
    #   绑定会失败，但等对方退掉之后必须能自己恢复 —— 靠的就是这条线程。
    if not _SELFCHECK[0]:
        _SELFCHECK[0] = True
        threading.Thread(target=_self_check_loop, name="xk-content-selfcheck",
                         daemon=True).start()
    reload()
    # 5.2.0：若当前无内容版本，后台自动从题库构建
    if not STATE.version:
        ensure_built()
    STATE.port = port()
    app = _make_app()
    # ★ 2026-12-10 加固：先确认端口没被别人占着再绑。
    #   原来直接 SO_REUSEADDR + bind，Windows 允许**重叠绑定**：上个没退干净的
    #   内核和新内核会同时"绑上"19101，旧的一退，新的 accept 立刻 WinError 64，
    #   内容服务就此变成"端口还在、但谁来都不受理"的假活状态。
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # SO_EXCLUSIVEADDRUSE：Windows 上禁止别人再绑同一个端口（不与 SO_REUSEADDR 同用）
    excl = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if excl is not None:
        try:
            sock.setsockopt(socket.SOL_SOCKET, excl, 1)
        except Exception:  # noqa: BLE001
            pass
    bound = False
    last_err = ""
    for attempt in range(20):                    # 最多等 10 秒（旧进程正在退）
        if _probe_listening(STATE.port) and attempt == 0:
            last_err = _port_owner_hint(STATE.port)
        try:
            sock.bind((BIND_HOST, STATE.port))
            sock.listen(128)
            sock.setblocking(False)
            bound = True
            break
        except Exception as e:  # noqa: BLE001
            last_err = "%s: %s" % (type(e).__name__, e)
            time.sleep(0.5)
    if not bound:
        STATE.error = last_err or _port_owner_hint(STATE.port)
        _log_selfcheck("content_port_in_use", STATE.error)
        try:
            sock.close()
        except Exception:  # noqa: BLE001
            pass
        return status()
    with STATE._lock:
        STATE.error = ""

    import uvicorn

    def run():
        try:
            loop = __import__("asyncio").new_event_loop()
            __import__("asyncio").set_event_loop(loop)
            cfg = uvicorn.Config(app, log_config=None, access_log=False,
                                 lifespan="off", loop="asyncio")
            server = uvicorn.Server(cfg)
            STATE.server = server
            loop.run_until_complete(server.serve(sockets=[sock]))
        except Exception as e:  # noqa: BLE001
            STATE.error = "%s: %s" % (type(e).__name__, e)
        finally:
            try:
                sock.close()
            except Exception:
                pass

    STATE.thread = threading.Thread(target=run, name="xk-content-service", daemon=True)
    STATE.thread.start()
    return status()


def stop() -> None:
    s = STATE.server
    if s is not None:
        try:
            s.should_exit = True
        except Exception:
            pass


def _local_signature() -> tuple:
    """当前本机题库 + 规则的签名 (source_hash, rule_patch_version)。

    ★ 必须与 content_builder 生成 manifest 时的口径**完全一致**：
      · source_hash        = mdbload.file_hash(mdb)  → "哈希前16位-字节数"
      · rule_patch_version = rule_patch.py 的 sha256 前 12 位
    任何一个对不上，都要重建内容包（8.1 匹配规则）。
    """
    from src import config, mdbload
    from src import content_builder
    bank = config.current_bank()
    if not bank:
        return ("", "")
    mdb = mdbload.mdb_path(bank)
    if not mdb.is_file():
        return ("", "")
    return (mdbload.file_hash(mdb), content_builder._rule_patch_version())


def _manifest_matches(manifest: dict) -> bool:
    """manifest 是否对应当前本机题库 + 规则（8.1 匹配规则）。"""
    if not manifest:
        return False
    src_hash, patch_ver = _local_signature()
    if not src_hash or not patch_ver:
        return False
    return (str(manifest.get("source_hash") or "") == src_hash
            and str(manifest.get("rule_patch_version") or "") == patch_ver)


def ensure_built(force: bool = False) -> None:
    """确保有一个匹配当前题库/规则的内容版本；不匹配则后台静默重建（8.1）。

    · 已激活版本与本机题库+规则匹配 → 直接跳过（日常启动零开销）；
    · 首次安装 / 换了题库 / 改了 rule_patch.py → 后台构建 + 自动激活；
    · `force=True` 用于校验失败的兜底（内容坏了也重建）。
    构建在后台线程，不阻塞教师端启动；进度写 STATE.build 供前端展示。
    """
    with STATE._lock:
        # 已有构建在跑，不重复起线程
        if STATE.build.get("active"):
            return
        if not force and _manifest_matches(STATE.manifest):
            return
        STATE.build = {"active": True, "stage": "正在读取本机题库",
                       "version": "", "error": ""}
    t = threading.Thread(target=_build_thread, name="xk-content-build", daemon=True)
    t.start()


def _build_thread() -> None:
    """后台线程：从当前题库自动构建内容包并激活（失败不拖垮教师端）。"""
    import logging
    log = logging.getLogger("xk.content")
    try:
        from src import config
        from src import content_builder
        bank = config.current_bank()
        if not bank:
            raise RuntimeError("没有可用题库，无法自动构建内容包")
        log.info("开始自动构建内容包：题库=%s", bank)
        STATE.build["stage"] = "正在生成内容包（题目 / 素材打包）"
        # all_types：跟随教师端已配置的题型开关；没配过就按 manifest 的灰度，
        # 与既有内容包保持一致（正式发布的全题型包重建后仍全开）。
        configured = _flag("content_enabled_types")
        try:
            all_types = len(json.loads(configured)) > 2 if configured else \
                len(STATE.manifest.get("enabled_remote_types") or []) > 2
        except Exception:  # noqa: BLE001
            all_types = False
        target = content_builder.build(bank, STATE.root, force=True, all_types=all_types)
        version = target.name
        STATE.build["stage"] = "正在激活内容版本"
        log.info("内容包构建完成：%s，正在激活...", version)
        activate(version)
        STATE.build["stage"] = "完成"
        STATE.build["version"] = version
        log.info("内容包已激活：%s", version)
    except Exception as e:  # noqa: BLE001
        STATE.error = "自动构建失败：%s: %s" % (type(e).__name__, e)
        STATE.build["error"] = STATE.error
        STATE.build["stage"] = "失败"
        log.warning(STATE.error)
    finally:
        STATE.build["active"] = False

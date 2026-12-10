# -*- coding: utf-8 -*-
"""学生端瘦壳的本地文件桥（5.2.0）。

学生端不再有题库和判分算子，但需要把教师端下发的素材落到本机临时练习盘，
并在评分时把答题目录差异打包成 answer_snapshot。这里只做文件搬运/比对，
不读题库、不算分、不碰评分规则。

★ 5.2.0 全量迁移：open_asset / snapshot 的核心逻辑抽成同步 impl 函数，
  供 `core.services.remote_exam` 编排「拉素材 → 交快照 → 集中判分」时直接调用，
  不再靠 HTTP 自调用（学生端内核只绑 127.0.0.1，自调用既慢又容易被 token 拦）。
"""
import base64
import hashlib
import os
import threading
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/remote", tags=["remote"])

# 发卷时的基准清单（按题号）。快照只上传差异，必须拿它比对；
# 存在内存里就够 —— 学生端重启后本题要重新打开，基准会重新生成。
_BASELINES: dict[int, dict] = {}
_LOCK = threading.RLock()


def _q(body: dict) -> dict:
    qid = int(body.get("qid") or 0)
    if not qid:
        raise ValueError("缺 qid")
    return {
        "id": qid,
        "code": str(body.get("code") or qid),
        "type": str(body.get("type") or ""),
        "exam_dir": str(body.get("exam_dir") or ""),
        "answer_dir": str(body.get("answer_dir") or ""),
    }


def _parts(rel: str):
    p = [x for x in str(rel or "").replace("/", "\\").split("\\") if x]
    if not p or ".." in p or ":" in p[0]:
        raise ValueError("非法相对路径：%s" % rel)
    return p


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _scan_baseline(root: Path) -> dict:
    """发卷后记录练习盘初始态，供后续快照做差异比对。"""
    files = []
    dirs = []
    for p in sorted(root.rglob("*"), key=lambda x: str(x)):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            dirs.append({"path": rel})
        elif p.is_file():
            files.append({"path": rel, "sha256": _sha(p.read_bytes())})
    return {"files": files, "dirs": dirs}


def baseline_of(qid: int) -> dict:
    with _LOCK:
        return dict(_BASELINES.get(int(qid)) or {})


def clear_baseline(qid: int) -> None:
    with _LOCK:
        _BASELINES.pop(int(qid), None)


def _deployed(dst: Path, body: dict) -> bool:
    """练习盘上是否已经有一份结构完整的卷面（复用打开的前置条件之一）。"""
    try:
        if not dst.exists() or not any(dst.iterdir()):
            return False
    except OSError:
        return False
    target = str(body.get("target") or "")
    exam_dir = str(body.get("exam_dir") or "")
    if not target:
        return True
    p = dst / exam_dir / target if exam_dir else dst / target
    return p.exists()


def reusable(body: dict) -> bool:
    """本题能否直接复用现有作答（不清空、不解压、不重新下载）。

    三个条件缺一不可：
      1. 题号目录非空，且目标文档就位；
      2. 发卷时的基准快照还在 —— 判分靠它做差异，丢了就不能复用
         （否则只能重发，否则「全量都是 add」，教师端重放出来的不是学生真实改动）；
      3. 题库版本一致 —— 换了内容包必须重发，否则卷面和评分规则对不上。
    """
    from src import deploy, vdrive

    vdrive.ensure()          # 先挂盘再算路径，否则 q_base 会退到工作区，判定错位
    q = _q(body)
    dst = deploy.q_base(q)
    if not _deployed(dst, body):
        return False
    base = baseline_of(q["id"])
    if not base or not (base.get("files") or base.get("dirs")):
        return False
    return str(base.get("version") or "") == str(body.get("version") or "")


def open_asset_impl(body: dict) -> dict:
    """下载好的素材 zip → 本机临时练习盘的 Z:\\<题号>（可复用，不抛 HTTPException）。"""
    from src import config, deploy, vdrive

    q = _q(body)
    vdrive.ensure()
    dst = deploy.q_base(q)

    target = ""
    if body.get("target"):
        target = str(dst / body.get("exam_dir", "") / body["target"])

    # ★ 复用分支（2026-12-09）：卷面与题库版本都没变，就把现有目录原样交回。
    #   不清空、不解压，尤其**不重扫基准快照** —— 一旦重扫，学生已经改过的状态
    #   就成了"初始态"，下次判分差异为空，教师端按原始素材重放，分数会悄悄
    #   退回改之前的起点分（这个坑比清空更隐蔽）。
    if body.get("reuse") and reusable(body):
        return {
            "ok": True,
            "qid": q["id"],
            "root": str(dst),
            "target": target,
            "reused": True,
            "message": "已打开上次的作答（没有重新发卷）",
        }

    raw = base64.b64decode(str(body.get("zip_b64") or ""))
    if not raw:
        raise ValueError("素材包为空")
    if dst.exists() and not deploy._clear_dir(dst):
        raise RuntimeError(
            "答题目录被占用（Office/WPS 还开着？）：%s。"
            "你刚才的作答没有丢，关掉文档后再点一次就行。" % dst)
    deploy._sweep_trash(dst.parent)
    dst.mkdir(parents=True, exist_ok=True)

    tmp = config.user_dir() / "remote" / ("%s.zip" % uuid.uuid4().hex)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(raw)
    try:
        with zipfile.ZipFile(tmp) as z:
            for name in z.namelist():
                dest = dst / name
                if name.endswith("/"):
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(name))
    finally:
        tmp.unlink(missing_ok=True)

    # ★ 空目录兜底：题库里没随包下来的初始对象，按内容包里的 hints 补齐。
    hints = body.get("deploy_hints") or {}
    for rel in hints.get("rule_dirs") or []:
        (dst.joinpath(*_parts(rel))).mkdir(parents=True, exist_ok=True)
    for obj in hints.get("initial_objects") or []:
        rel = obj.get("path") if isinstance(obj, dict) else obj
        kind = (obj.get("kind") if isinstance(obj, dict) else "file") or "file"
        if not rel:
            continue
        p = dst.joinpath(*_parts(rel))
        if p.exists():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.mkdir(parents=True, exist_ok=True) if kind == "dir" else p.write_bytes(b"")

    if q.get("type") == "net" and q.get("answer_dir"):
        (dst / q["answer_dir"]).mkdir(parents=True, exist_ok=True)

    # 记录初始态：后续快照靠它区分「学生改过」和「素材本来就有」。
    # 同时记下题库版本：版本变了就不能再复用这份卷面（reusable 会据此判定）。
    with _LOCK:
        base = _scan_baseline(dst)
        base["version"] = str(body.get("version") or "")
        _BASELINES[q["id"]] = base

    return {
        "ok": True,
        "qid": q["id"],
        "root": str(dst),
        "target": target,
        "reused": False,
        "message": "素材已送到练习盘",
    }


@router.get("/status", response_model=None)
async def remote_status() -> dict:
    """学生端顶栏读它：教师端在不在、用的哪个内容版本。

    ★ 统一 {ok, data} 信封：前端 ``request()`` 只取 ``body.data``，
      之前直接返回扁平 dict，于是「已连接教师端 · N 题」那条状态栏
      从来没显示过（读到的永远是 undefined）。
    """
    from ..services import remote_exam
    return {"ok": True, "data": remote_exam.status()}


@router.post("/asset", response_model=None)
async def open_asset(body: dict) -> dict:
    try:
        return open_asset_impl(body)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "%s: %s" % (type(e).__name__, e))


def reset_asset_impl(qid: int) -> dict:
    from src import deploy, vdrive

    vdrive.ensure()
    dst = deploy.q_base({"id": int(qid), "code": str(qid)})
    if dst.exists():
        if not deploy._clear_dir(dst):
            raise RuntimeError("目录被占用，无法重置：%s" % dst)
    clear_baseline(qid)
    return {"ok": True, "message": "本题已重置"}


@router.post("/reset", response_model=None)
async def reset_asset(body: dict) -> dict:
    try:
        return reset_asset_impl(int(body.get("qid") or 0))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "%s: %s" % (type(e).__name__, e))


def snapshot_impl(body: dict) -> dict:
    """按基准清单比对当前答题目录，生成 answer_snapshot（可复用）。"""
    from src import deploy, vdrive

    q = _q(body)
    vdrive.ensure()
    root = deploy.q_base(q)
    if not root.exists():
        raise RuntimeError("还没有打开本题：%s" % root)

    baseline = body.get("baseline") or baseline_of(q["id"])
    base_files = {
        str(x.get("path", "")).replace("\\", "/"): str(x.get("sha256") or "")
        for x in (baseline.get("files") or [])
    }
    base_dirs = {
        str(x.get("path", "")).replace("\\", "/")
        for x in (baseline.get("dirs") or [])
    }

    locks = [p.name for p in root.rglob("*") if p.is_file() and p.name.startswith("~$")]
    if locks:
        raise RuntimeError("请先保存并关闭文档（检测到锁文件：%s）" % ", ".join(locks[:3]))

    files = []
    dirs = []
    current_files = {}
    for p in sorted(root.rglob("*"), key=lambda x: str(x)):
        if p.is_dir():
            rel = p.relative_to(root).as_posix()
            if rel not in base_dirs:
                dirs.append({"path": rel, "op": "add"})
            continue
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        data = p.read_bytes()
        digest = _sha(data)
        current_files[rel] = digest
        op = "modify" if base_files.get(rel) and base_files[rel] != digest else (
            "" if rel in base_files else "add")
        if op:
            files.append({
                "path": rel,
                "op": op,
                "sha256": digest,
                "size": len(data),
                "content_b64": base64.b64encode(data).decode("ascii"),
            })

    for rel, digest in base_files.items():
        if rel not in current_files:
            files.append({"path": rel, "op": "delete", "sha256": digest,
                          "size": 0, "content_b64": ""})
    for rel in base_dirs:
        if not (root / rel).is_dir():
            dirs.append({"path": rel, "op": "delete"})

    return {
        "attempt_id": uuid.uuid4().hex,
        "qid": q["id"],
        "bank_version": str(body.get("bank_version") or ""),
        "root": str(root),
        "files": files,
        "dirs": dirs,
        "client_ts": time.time(),
    }


@router.post("/snapshot", response_model=None)
async def snapshot(body: dict) -> dict:
    try:
        return snapshot_impl(body)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "%s: %s" % (type(e).__name__, e))

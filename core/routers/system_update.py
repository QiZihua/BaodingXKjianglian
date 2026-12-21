# -*- coding: utf-8 -*-
"""6.4.2 程序更新（设置 → 内容与更新 → 程序更新）。

为什么要这组接口
----------------
6.4.1 的 `.xkupd` 只认命令行和「把包丢进 update 目录」，老师在界面上没有入口 ——
能装上的前提是"知道目录在哪"。这组接口把同一套 ``core.update`` 能力搬到界面上：

    GET  /api/system/update/status    当前内置 / 已装外置 / 正在跑 / 界面是否外置
    POST /api/system/update/inspect   只校验一个包（不落盘），给"选择→校验→确认"用
    POST /api/system/update/apply     真装：内核 / 界面 / 规则一起换，指针最后原子落
    POST /api/system/update/reset     回内置内核 或 撤外置界面（白屏自救）

★ 装包逻辑**不在这里重写**：一律转 ``core.update``，保证「界面点的」和
  「命令行敲的」是同一条路径 —— 两条路径各写一遍，早晚会出现只在某一条上的 bug。
★ 任何失败都翻成 400 + 人话，不 500：这页是老师点出来的，报错要能看懂。
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import state as kstate
from ..schemas import ApiOk

router = APIRouter(tags=["system"])

# 教师端 / 讲题端才能装包：学生端的更新只该走教师机中转（app_update_sync），
# 让学生机自己能"手动装一个包"等于给机房开了一条没人审计的升级通道。
_WRITABLE_MODES = ("teacher", "teach")


def _entry() -> str:
    e = (os.environ.get("XK_ENTRY") or "").strip().lower()
    if e:
        return e
    mode = kstate.STATE.mode
    return "teacher" if mode == "teacher" else ("teach" if mode == "teach" else "student")


def _kdir() -> Path:
    from core.update import kernel_dir
    return kernel_dir(_entry())


def _publish_dir() -> Path:
    """教师端"发布目录"：`.xkupd` 丢这里，学生端就能自己来取（19101 /update/*）。"""
    try:
        return _kdir().parent / "update"
    except Exception:  # noqa: BLE001
        return Path()


def _meta() -> dict[str, Any]:
    p = _kdir() / "current.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _status_data() -> dict[str, Any]:
    kd = _kdir()
    meta = _meta()
    out: dict[str, Any] = {
        "entry": _entry(),
        # 内置 = 安装包自带那份内核的版本（壳把自己的版本号通过 XK_SHELL_VERSION 传进来，
        # 装包时两者同步发布，所以可以用它代表"内置内核版本"）。
        "bundled": os.environ.get("XK_SHELL_VERSION", "") or "",
        "external": str(meta.get("version") or ""),
        "running": kstate.STATE.kernel_version,
        "pending": False,
        "web": (kd / "web" / "index.html").is_file(),
        "kernel_dir": str(kd),
        "web_dir": str(kd / "web"),
        "update_dir": str(_publish_dir()),
        "at": str(meta.get("at") or ""),
        "source": str(meta.get("source") or ""),
        "sync": {},
    }
    out["pending"] = bool(out["external"] and out["external"] != out["running"])
    try:
        ups = getattr(kstate.STATE, "app_update", None)
        if ups is not None:
            st = ups.status()
            out["sync"] = {k: st.get(k) for k in
                           ("phase", "message", "remote", "local", "applied")}
    except Exception:  # noqa: BLE001
        pass
    return out


def _need_writable() -> None:
    if kstate.STATE.mode not in _WRITABLE_MODES:
        raise HTTPException(status_code=403, detail="学生端不在这里装包：请到教师机装，学生机会自己来取")


def _check_path(pkg: str) -> Path:
    """只认 `.xkupd` —— 程序更新包就这一种后缀，别的一律不接。

    ★ 6.4.3 收紧：6.4.2 这里放行了 `.zip`，而 `.zip` 在老师心里是"内容包/题库包"。
      同一个后缀两种含义，最坏的结果是老师在「程序更新」里选了个题库包，
      等着装内核，实际在换题 —— 所以后缀就是契约：`.zip` 走上面的内容段，
      `.xkupd` 走下面的程序段，选错了当场说清该去哪儿。
    """
    p = Path(str(pkg or "").strip().strip('"').strip("'"))
    if not p.is_file():
        raise HTTPException(status_code=400, detail="找不到这个文件：%s" % p)
    suf = p.suffix.lower()
    if suf == ".zip":
        raise HTTPException(
            status_code=400,
            detail="这是内容包（.zip），不是程序更新包。换题库/评分请用上面「内容包导入」，"
                   "换程序要选 .xkupd（文件名形如 xk-update-6.4.3-all.xkupd）",
        )
    if suf != ".xkupd":
        raise HTTPException(status_code=400, detail="不是程序更新包（只认 .xkupd）：%s" % p.name)
    return p


def _bank_root() -> Path | None:
    try:
        from src import config
        b = config.current_bank()
        return Path(b) if b else None
    except Exception:  # noqa: BLE001
        return None


@router.get("/api/system/update/status", response_model=ApiOk)
def update_status() -> dict:
    return {"ok": True, "data": _status_data()}


class _PkgIn(BaseModel):
    path: str


@router.post("/api/system/update/inspect", response_model=ApiOk)
def update_inspect(body: _PkgIn) -> dict:
    """只校验、不落盘。前端拿它做"选包后的预检"，绿了才给"安装"。"""
    p = _check_path(body.path)
    from core import update as kupd
    try:
        man = kupd.verify(p, entry=_entry())
    except SystemExit as e:
        raise HTTPException(status_code=400, detail=str(e) or "更新包校验不通过")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="更新包读不出来：%s" % e)
    cur = _status_data()
    files = man.get("files") or []
    ent = man.get("entries") or {}
    return {"ok": True, "data": {
        "ok": True,
        "file": str(p),
        "name": p.name,
        "size": p.stat().st_size,
        "version": str(man.get("version") or ""),
        "api_version": str(man.get("api_version") or ""),
        "min_shell": str(man.get("min_shell") or ""),
        "created_at": str(man.get("created_at") or ""),
        "entries": sorted(ent.keys()),
        "entry": _entry(),
        "entry_kernel": str(ent.get(_entry()) or ""),
        "files": len(files),
        "web": bool(man.get("web")),
        "web_files": len([f for f in files if str(f.get("path", "")).startswith("web/")]),
        "rules": (man.get("rules") or {}).get("version") or "",
        "running": cur["running"],
        "external": cur["external"],
        "upgrade": bool(_ver_lt(str(man.get("version") or ""), cur["running"])),
        "message": "可以安装",
    }}


def _ver_tuple(v: str) -> tuple:
    out = []
    for part in str(v).split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def _ver_lt(a: str, b: str) -> bool:
    """a 比 b 旧？（用来提示"这个包比当前跑的还老，装下去是降级"）"""
    try:
        return _ver_tuple(a) < _ver_tuple(b)
    except Exception:  # noqa: BLE001
        return False


@router.post("/api/system/update/apply", response_model=ApiOk)
async def update_apply(body: _PkgIn) -> dict:
    """真装。装完不自动重启（重启由壳来做，见前端「安装并重启」）。"""
    _need_writable()
    p = _check_path(body.path)
    from core import update as kupd
    try:
        rep = await asyncio.to_thread(kupd.apply, p, _entry(), _bank_root())
    except SystemExit as e:
        raise HTTPException(status_code=400, detail=str(e) or "装包被拒绝")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail="装包失败：%s" % e)
    data = dict(rep)
    data["need_restart"] = True
    data["status"] = _status_data()
    return {"ok": True, "data": data}


class _ResetIn(BaseModel):
    what: Literal["kernel", "web", "all"] = "kernel"


@router.post("/api/system/update/reset", response_model=ApiOk)
def update_reset(body: _ResetIn | None = None) -> dict:
    """回内置：删 `current.json`（内核回安装包自带那份）；`web` 另删外置界面。"""
    _need_writable()
    what = (body.what if body else "kernel") or "kernel"
    kd = _kdir()
    done: list[str] = []
    if what in ("kernel", "all"):
        meta = kd / "current.json"
        if meta.is_file():
            meta.unlink()
            done.append("已删除 current.json（内核回内置）")
        else:
            done.append("本来就没装外置内核")
    if what in ("web", "all"):
        web = kd / "web"
        if web.exists():
            shutil.rmtree(web, ignore_errors=True)
            done.append("已删除外置界面（回打包资源）")
        else:
            done.append("本来就没装外置界面")
    return {"ok": True, "data": {"what": what, "done": done,
                                 "need_restart": True, "status": _status_data()}}

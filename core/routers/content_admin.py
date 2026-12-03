# -*- coding: utf-8 -*-
"""教师端本地 API：内容补丁导入 / 版本切换 / 回滚 / 灰度开关。

本路由只在教师端进程里有意义；学生端内核即使注册了也一律 403。
"""
from fastapi import APIRouter, Body, HTTPException

from .. import state as kstate

router = APIRouter(prefix="/api/teacher/content", tags=["content"])


def _guard() -> None:
    if kstate.STATE.mode not in ("teacher", "teach"):
        raise HTTPException(403, "内容管理只对教师端可用")


@router.get("/status", response_model=None)
async def status():
    _guard()
    from .. import content_service as cs
    return cs.status()


@router.post("/import", response_model=None)
async def import_pack(path: str = Body(..., embed=True)):
    _guard()
    from .. import content_service as cs
    try:
        return cs.import_xkpack(path)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "%s: %s" % (type(e).__name__, e))


@router.post("/activate", response_model=None)
async def activate(version: str = Body(..., embed=True)):
    _guard()
    from .. import content_service as cs
    try:
        return cs.activate(version)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@router.post("/rollback", response_model=None)
async def rollback():
    _guard()
    from .. import content_service as cs
    try:
        return cs.rollback()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@router.post("/rebuild", response_model=None)
async def rebuild():
    """手动重试自动构建（教师端顶栏失败态「重试构建」按钮）。"""
    _guard()
    from .. import content_service as cs
    cs.ensure_built(force=True)
    return cs.status()


@router.post("/enabled-types", response_model=None)
async def enabled_types(types: list[str] = Body(..., embed=True)):
    _guard()
    from .. import content_service as cs
    try:
        return cs.set_enabled_types(types)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))

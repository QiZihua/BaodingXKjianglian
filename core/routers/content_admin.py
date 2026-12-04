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


# ---------------------------------------------------------------- 增量补丁 / 版本历史
@router.post("/patch/preview", response_model=None)
async def patch_preview(path: str = Body(..., embed=True)):
    """只试算：返回逐题明细，不改动任何数据。"""
    _guard()
    from .. import content_service as cs
    try:
        return cs.preview_patch(path)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@router.post("/patch/import", response_model=None)
async def patch_import(path: str = Body(..., embed=True),
                       now: bool = Body(False, embed=True)):
    """应用增量补丁。now=False 时有课在上则记为「待生效」。"""
    _guard()
    from .. import content_service as cs
    try:
        return cs.import_patch(path, now=bool(now))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@router.get("/history", response_model=None)
async def content_history():
    _guard()
    from .. import content_service as cs
    return cs.history()


@router.post("/pending/apply", response_model=None)
async def pending_apply():
    """紧急立即切换（正常路径是下课时自动切换）。"""
    _guard()
    from .. import content_service as cs
    try:
        return cs.apply_pending()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@router.post("/pending/clear", response_model=None)
@router.delete("/pending", response_model=None)
async def pending_clear():
    _guard()
    from .. import content_service as cs
    return cs.clear_pending()

# -*- coding: utf-8 -*-
"""宠物系统 API（5.3.1）。

学生端：本机内核只做转发，真正的钱包与规则在教师端，走 TCP 19100 小信令
（``reporter.pet_op``），不新增端口；钱包 / 图鉴 / 祝贺随 2.5 秒 poll 带回。
教师端：直接读写 TeacherDB 的 pet_* 表。
"""
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..schemas import ApiError, ApiFail
from .teacher import db as teacher_db

router = APIRouter(prefix="/api", tags=["pet"])


def _fail(code: str, message: str, detail: str = "") -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=ApiFail(error=ApiError(
            code=code, message=message, detail=detail or None)).model_dump(),
    )


def _op(action: str, **kwargs):
    from src import reporter
    result = reporter.pet_op(action, **kwargs)
    if not result.get("ok"):
        code = str(result.get("error") or "PET_OP_FAILED")
        reason = str(result.get("reason") or "").strip()
        message = reason if reason else "教师端暂时不可用或操作未完成：%s" % code
        return _fail(code, message, reason if reason and code == "LOCKED" else "")
    return {"ok": True, "data": result}


@router.get("/student/pet")
def student_pet_state():
    """宠物页首屏：钱包 + 已拥有 + 目录 + 配置 + 最近祝贺。"""
    from src import reporter
    from src.pet_catalog import CATALOG
    data = reporter.pet_info()
    data.setdefault("catalog", CATALOG)
    data.setdefault("celebrations", reporter.pet_celebrations())
    return {"ok": True, "data": data}


@router.get("/student/pet/catalog")
def student_pet_catalog():
    from src.pet_catalog import CATALOG
    return {"ok": True, "data": {"items": CATALOG}}


@router.post("/student/pet/draw")
def student_pet_draw(body: dict):
    return _op("draw", pay=str(body.get("pay") or "stars"))


@router.post("/student/pet/open-egg")
def student_pet_open_egg():
    return _op("open_egg")


@router.post("/student/pet/train")
def student_pet_train(body: dict):
    return _op("train", petId=str(body.get("petId") or ""),
               mode=str(body.get("mode") or "specific"),
               attr=str(body.get("attr") or "attr_int"))


@router.post("/student/pet/upgrade")
def student_pet_upgrade(body: dict):
    return _op("upgrade", petId=str(body.get("petId") or ""),
               mode=str(body.get("mode") or "sure"))


@router.post("/student/pet/equip")
def student_pet_equip(body: dict):
    return _op("equip", petId=str(body.get("petId") or ""))


@router.post("/student/pet/inherit")
def student_pet_inherit(body: dict):
    """把当前培养值按 80% 继承给另一只宠物（源属性回退 1/1/1）。"""
    return _op("inherit", fromPetId=str(body.get("fromPetId") or ""),
               toPetId=str(body.get("toPetId") or ""))


# --------------------------------------------------------------------------
# 教师端
# --------------------------------------------------------------------------
@router.get("/teacher/pet/overview")
def teacher_pet_overview(klass: str = "", limit: int = 50):
    return {"ok": True, "data": teacher_db().pet_overview(klass or None, limit)}


@router.get("/teacher/pet/ledger")
def teacher_pet_ledger(klass: str = "", student: str = "", limit: int = 100):
    return {"ok": True, "data": {"items": teacher_db().pet_ledger(
        klass or None, student or None, limit)}}


@router.get("/teacher/pet/config")
def teacher_pet_config():
    return {"ok": True, "data": teacher_db().pet_config()}


@router.put("/teacher/pet/config")
def teacher_pet_config_put(body: dict):
    result = teacher_db().pet_set_config(body or {}, "teacher")
    if not result.get("ok"):
        return _fail("BAD_CONFIG",
                     "规则参数不合法：%s" % (result.get("field") or "请检查数值范围"))
    return {"ok": True, "data": result["data"]}


@router.post("/teacher/pet/grant")
def teacher_pet_grant(body: dict):
    d = body or {}
    result = teacher_db().pet_grant(
        str(d.get("klass") or ""), str(d.get("student") or ""),
        str(d.get("kind") or ""), d.get("amount") or 0,
        str(d.get("petId") or ""), "teacher", str(d.get("reason") or ""))
    if not result.get("ok"):
        return _fail(str(result.get("error") or "GRANT_FAILED"), "补偿失败")
    return {"ok": True, "data": result}

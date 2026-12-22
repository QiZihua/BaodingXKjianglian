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


_CODE_TEXT = {
    "NOT_ENOUGH": "碎片或星星不够",
    "LIMIT": "兑换次数已用完（按商品限购：每日 / 每周 / 每人）",
    "NO_STOCK": "这件商品已经兑完了",
    "SKU_GONE": "该商品已下架，碎片已退回",
    "ALREADY_OWNED": "你已经拥有这只宠物，碎片已退回",
    "BAD_CONFIG": "该商品配置不完整，暂不可用",
    "EMPTY": "没拿到你的姓名，请先让老师确认名单",
    "NOT_FOUND": "找不到这件兑换记录",
    "BAD_ID": "兑换记录编号不对",
    "NOT_ACHIEVED": "任务还没达成，先完成再来领",
    "ALREADY_CLAIMED": "这份奖励已经领过了",
    "BAD_PAY": "支付方式不对：只能用星星或碎片抽奖",
    "NO_PET": "你还没有这只宠物",
    "SAME_PET": "源宠物和目标宠物不能是同一只",
    "NO_PROGRESS": "这只宠物还没有可继承的培养值",
    "BAD_AMOUNT": "数量不合法",
    "OFFLINE": "教师端暂时连不上，稍后再试",
}


def _op(action: str, **kwargs):
    from src import reporter
    result = reporter.pet_op(action, **kwargs)
    if not result.get("ok"):
        code = str(result.get("error") or "PET_OP_FAILED")
        reason = str(result.get("reason") or "").strip()
        # 业务错误码优先翻成学生看得懂的话（S10：以前一律"教师端暂时不可用：LIMIT"）
        message = (str(result.get("message") or "").strip()
                   or _CODE_TEXT.get(code) or reason
                   or ("教师端暂时不可用或操作未完成：%s" % code))
        detail = reason if code in ("LOCKED", "OFFLINE") else ""
        return _fail(code, message, detail)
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
    return _op("draw", pay=str(body.get("pay") or "stars"),
               reqId=str(body.get("reqId") or ""))


@router.post("/student/pet/open-egg")
def student_pet_open_egg(body: dict | None = None):
    # ★ 7.0.5：带 reqId 幂等（body 可以不带 —— 老学生端 POST {} 不能 422）
    b = body or {}
    return _op("open_egg", reqId=str(b.get("reqId") or ""))


@router.post("/student/pet/train")
def student_pet_train(body: dict):
    return _op("train", petId=str(body.get("petId") or ""),
               mode=str(body.get("mode") or "specific"),
               attr=str(body.get("attr") or "attr_int"),
               reqId=str(body.get("reqId") or ""))


@router.post("/student/pet/upgrade")
def student_pet_upgrade(body: dict):
    return _op("upgrade", petId=str(body.get("petId") or ""),
               mode=str(body.get("mode") or "sure"),
               reqId=str(body.get("reqId") or ""))


@router.post("/student/pet/equip")
def student_pet_equip(body: dict):
    return _op("equip", petId=str(body.get("petId") or ""))


@router.post("/student/pet/inherit")
def student_pet_inherit(body: dict):
    """把当前培养值按 80% 继承给另一只宠物（源属性回退 1/1/1）。"""
    return _op("inherit", fromPetId=str(body.get("fromPetId") or ""),
               toPetId=str(body.get("toPetId") or ""),
               reqId=str(body.get("reqId") or ""))


# --------------------------------------------------------------------------
# 5.6.0：学生端任务 / 商店 / 羁绊
#
# 与宠物钱包一样，学生端不直连 TeacherDB：身份由 reporter._me() 自动带上，
# 数据走教师机 TCP 的 pet_op 通道（不新增端口）。教师机离线时返回空列表，
# 前端静默降级为"暂无数据"，不弹打扰学生的错误框。
# 约定的 op：feature_state（读）、claim_task（领奖）、buy（兑换）。
# --------------------------------------------------------------------------
def _feature_state() -> dict:
    """从最近一次轮询缓存或教师机取三块只读数据。"""
    from src import reporter
    getter = getattr(reporter, "feature_info", None)
    if callable(getter):
        try:
            data = getter() or {}
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    result = reporter.pet_op("feature_state")
    if isinstance(result, dict) and result.get("ok"):
        data = result.get("data") or result.get("features") or result
        if isinstance(data, dict):
            return data
    return {}


def _feature_items(key: str) -> list:
    data = _feature_state()
    for source in (data.get(key), data):
        if isinstance(source, list):
            return source
        if isinstance(source, dict) and isinstance(source.get("items"), list):
            return source["items"]
    return []


@router.get("/student/tasks/settle")
def student_task_settle():
    """★ 5.8.7：取走待播报的任务结算（完成彩蛋 / 截止结算）。

    取一次即清空 —— 学生端一次只弹一个窗，不重复。这条不走教师机 TCP，
    读的是轮询线程刚收回来的缓存（reporter.task_settles），所以断网也不卡。
    """
    from src import reporter
    getter = getattr(reporter, "task_settles", None)
    items = []
    if callable(getter):
        try:
            items = getter() or []
        except Exception:
            items = []
    return {"ok": True, "data": {"items": items}}


@router.get("/student/tasks")
def student_tasks():
    """当前学生可见的课堂任务（完成判定在教师机，本地只做展示）。"""
    return {"ok": True, "data": {"items": _feature_items("tasks")}}


@router.get("/student/shop")
def student_shop():
    """碎片商店：只返回教师端启用且在库存/限购内的商品。"""
    return {"ok": True, "data": {"items": _feature_items("shop")}}


@router.get("/student/bonds")
def student_bonds():
    """宠物羁绊：含已激活状态与还差几只，数值由教师机算好。"""
    return {"ok": True, "data": {"items": _feature_items("bonds")}}


@router.get("/student/pending")
def student_pending():
    """★ 5.8.1：已兑换、待学生在「我的兑换」里手动使用的物品。"""
    return {"ok": True, "data": {"items": _feature_items("pending")}}


@router.post("/student/tasks/claim")
def student_task_claim(body: dict):
    """领取任务奖励（教师机按 taskId + 学生身份幂等发放）。"""
    return _op("claim_task", taskId=str((body or {}).get("taskId") or ""))


@router.post("/student/shop/buy")
def student_shop_buy(body: dict):
    """花碎片兑换商品；价格护栏与余额校验都在教师机。

    ★ 7.0.5：删掉 ``qty`` —— 以前这里算出来再透传，但教师机 buy 分支与
      ``shop_buy`` 都不接这个参数，HTTP 暴露了一个被静默丢弃的入参。
      商店每种商品都是"一次一份"（数量由 payload 决定），要买多份就多点几次。
    """
    d = body or {}
    sku = str(d.get("sku") or d.get("itemId") or "")
    return _op("buy", sku=sku, reqId=str(d.get("reqId") or ""))


@router.post("/student/pet/op")
def student_pet_op(body: dict):
    """统一 op 入口（学生端已有一处调用时使用）；非 5.6.0 action 原样转发。"""
    d = body or {}
    action = str(d.get("action") or "")
    if action == "feature_state":
        return {"ok": True, "data": _feature_state()}
    if action == "claim_task":
        return student_task_claim(d)
    if action == "buy":
        return student_shop_buy(d)
    if action == "shop_use":
        # ★ 5.8.1：「我的兑换」点使用后真正到账
        return _op("shop_use", purchaseId=d.get("purchaseId") or d.get("id") or 0)
    return _op(action, **{k: v for k, v in d.items() if k != "action"})


# --------------------------------------------------------------------------
# 教师端
# --------------------------------------------------------------------------
def _teacher_scope(klass: str):
    """宠物页的班级 / 时间口径（6.2.2 起与 teacher.py::_filter 对齐）。

    - 课中：老师选了哪个班就查哪个班；没选（空）→ 单班上课班 / 混班全体；
      时间起点用上课时刻（真要跨课堂看全部时由调用方传 scope=all 把 since 清掉）。
    - 课后：传入的 klass（空 = 全部学生），没有时间起点。
    """
    try:
        sk, since = teacher_db().classroom_scope()
    except Exception:                                # noqa: BLE001
        sk, since = None, 0
    k = (klass or "").strip() or None
    if since:
        return (k or sk), since
    return k, 0


@router.get("/teacher/pet/overview")
def teacher_pet_overview(klass: str = "", limit: int = 50):
    k, _ = _teacher_scope(klass)
    return {"ok": True, "data": teacher_db().pet_overview(k, limit)}


@router.get("/teacher/pet/dashboard")
def teacher_pet_dashboard(klass: str = "", scope: str = "session", limit: int = 1000):
    """5.8.4：指标带 + 学生队列 + 课堂高光一次返回，替换旧 5 请求拼页。

    scope=session（默认）只看本堂；scope=all 看全部。课中 _teacher_scope
    仍强制本堂班级与上课起点，防止老师切"全部"看到别的班。
    ★ 6.2.6：limit 默认 200 → 1000（混班/本堂全体 523 人不再被截到 200）。
    """
    k, since = _teacher_scope(klass)
    if scope == "all":
        since = 0
    return {"ok": True, "data": teacher_db().pet_dashboard(k, since, limit)}


@router.get("/teacher/pet/student")
def teacher_pet_student(klass: str = "", student: str = "", scope: str = "session"):
    """5.8.4：点学生行 → 钱包 / 宠物墙 / 羁绊 / 个人流水（klass+student 双键）。"""
    k, since = _teacher_scope(klass)
    if scope == "all":
        since = 0
    return {"ok": True, "data": teacher_db().pet_student(
        k, student, since=since)}


@router.get("/teacher/pet/highlights")
def teacher_pet_highlights(klass: str = "", scope: str = "session"):
    """5.8.4：课堂高光（最近孵化 / 进化 / 羁绊）。"""
    k, since = _teacher_scope(klass)
    if scope == "all":
        since = 0
    return {"ok": True, "data": {"items": teacher_db().pet_highlights(k, since=since, limit=6)}}


@router.get("/teacher/pet/config-log")
def teacher_pet_config_log(limit: int = 5):
    """5.8.4：规则变更记录（最近 N 条）。"""
    return {"ok": True, "data": {"items": teacher_db().pet_config_log(limit)}}


@router.put("/teacher/pet/access")
def teacher_pet_access(body: dict):
    """5.8.4：只改总开关（1 次点击即生效），不碰经济参数。"""
    enabled = (body or {}).get("enabled")
    if not isinstance(enabled, bool):
        return _fail("BAD_CONFIG", "开关值必须是布尔值")
    result = teacher_db().pet_set_config({"access_enabled": enabled}, "teacher")
    if not result.get("ok"):
        return _fail("BAD_CONFIG", "开关写入失败")
    return {"ok": True, "data": {"enabled": enabled}}


@router.get("/teacher/pet/ledger")
def teacher_pet_ledger(klass: str = "", student: str = "", limit: int = 100):
    k, since = _teacher_scope(klass)
    return {"ok": True, "data": {"items": teacher_db().pet_ledger(
        k, student or None, limit, since=since)}}


@router.get("/teacher/pet/config")
def teacher_pet_config():
    return {"ok": True, "data": teacher_db().pet_config()}


@router.put("/teacher/pet/config")
def teacher_pet_config_put(body: dict):
    """★ 5.8.8：经济参数已内置（`src/pet_rules.py`），教师端只读。

    保留路由只为兼容老前端：任何写入一律拒绝，避免"这台机器改过、那台没改"
    导致同一年级两个班的抽卡价不一样。要改数值只能发新版本。
    """
    return _fail("LOCKED", "经济规则已内置，教师端仅展示；如需调整请更新版本")


@router.post("/teacher/pet/grant")
def teacher_pet_grant(body: dict):
    """教师补偿（积分/碎片/蛋/宠物）。

    ★ 7.0.5：``batch`` 可选，同一批次重复提交只入账一次；不给就沿用
      "每次一份"的老行为（前端发礼包时一定会带批次号）。
    """
    d = body or {}
    result = teacher_db().pet_grant(
        str(d.get("klass") or ""), str(d.get("student") or ""),
        str(d.get("kind") or ""), d.get("amount") or 0,
        str(d.get("petId") or ""), "teacher", str(d.get("reason") or ""),
        str(d.get("batch") or d.get("reqId") or ""))
    if not result.get("ok"):
        return _fail(str(result.get("error") or "GRANT_FAILED"), "补偿失败")
    return {"ok": True, "data": result}

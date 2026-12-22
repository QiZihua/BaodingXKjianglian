# -*- coding: utf-8 -*-
"""教师端路由 · 奖励 / 评价域。

由 core/routers/teacher.py 拆分而来；路径与行为保持不变。
"""
import json
import os
import re
import time
from pathlib import Path

from fastapi import Body
from fastapi.responses import JSONResponse

from ... import events as kevents
from ...schemas import (
    ReviewListData,
    RewardPayloadData,
    SessionActionBody,
    SessionPreflightOk,
    SessionStartOk,
    TeacherStudentsOk,
)
from ..teacher import _fail, _filter, _flag, db, router, server_state
# ★ 不要在模块顶层导入 src.teacher.typed_flags：学生端冻结内核排除了 src.teacher，
#   顶层 import 会让学生端内核启动即崩（前端退回演示数据）。改到函数内惰性导入。


# ===========================================================================
# 分组页：组信息下发 / 评价（4.1.7）
# ===========================================================================
#
# 为什么挂在 calls 表上而不是新开一条推送通道：
#   学生端已经有一个 2~3 秒轮询 + WS 触发的「老师的消息」窗（CallWindow），
#   组信息、评语本质上都是"老师给这个学生的一条消息"。复用这条通道，
#   学生端不用加接口、不用改轮询，只需要在 KIND_META 里补两个 kind 的样式。

REVIEW_FLAG = "reviews"


def _reviews() -> list:
    """读全部评价（flags 里存 JSON 数组，量级是"每班几十条"，够用）。"""
    from src.teacher.typed_flags import get_model
    model = get_model(db(), REVIEW_FLAG, ReviewListData, ReviewListData())
    return [r.model_dump() for r in model.items]


def _write_reviews(arr: list) -> None:
    from src.teacher.typed_flags import set_model
    set_model(db(), REVIEW_FLAG, ReviewListData.model_validate({"items": arr}))


@router.post("/group/push", response_model=None)
def group_push(body: dict) -> dict:
    """把「本组信息」发到组内每个学生的学生端。

    body: {name, count, rate, worst:{student, seat, wrong}, members:[{klass, student}]}

    文案口径（一句话说完老师想让学生知道的）：
        第 3 组 · 6 人 · 本组整体正确率 88% · 错题最多：12 号 张小明（3 题）
    """
    name = str(body.get("name") or "本组").strip()
    count = int(body.get("count") or 0)
    rate = body.get("rate")
    worst = body.get("worst") or {}
    members = body.get("members") or []
    if not members:
        return _fail("EMPTY", "这一组没有学生，发不出去。")

    parts = [name]
    if count:
        parts.append("%d 人" % count)
    if isinstance(rate, (int, float)):
        parts.append("本组整体正确率 %d%%" % round(float(rate) * 100))
    else:
        parts.append("本组暂无已交卷记录")
    if worst.get("student"):
        seat = str(worst.get("seat") or "").strip()
        who = ("%s 号 %s" % (seat, worst["student"])) if seat else str(worst["student"])
        parts.append("错题最多：%s（%d 题）" % (who, int(worst.get("wrong") or 0)))
    text = " · ".join(parts)

    d = db()
    sent = 0
    for m in members:
        k = str(m.get("klass") or "").strip()
        n = str(m.get("student") or "").strip()
        if not n:
            continue
        d.add_call(k, n, "", "group", text, "", "teacher", "pending")
        sent += 1
    return {"ok": True, "data": {"sent": sent, "text": text}}


# ===========================================================================
# 奖励礼包（5.2.x）：教师端发一份「先到先拆」的礼包，学生端拆开才显示内容
# ===========================================================================
#
# 仍然挂在 calls 表上：学生端已有 2.5 秒出站轮询 + 置顶消息窗 + 断网补发
# 回执，奖励只是新的一种 kind。text 里放 JSON（kind/title/content/scope），
# qid 放批次号 —— 同一个班、同一组、全班可以聚成一条发送记录。
# 学生「拆开礼包」时回执 done=true，教师端据此统计「已拆开」。

# ★ 5.5.3：统一发放。前两项是「礼包卡」（纯展示），后四项同时落服务端钱包。
#   points 原本只能从「学生卡片 → 补偿弹窗」发，现在并入发礼包，入口唯一。
_REWARD_KINDS = ("url", "text", "points", "pet", "petEgg", "shard")
# 需要数量的类型（pet 例外：它要的是宠物 id，不消耗数量）
_REWARD_AMOUNT_KINDS = ("points", "petEgg", "shard")
_REWARD_SCOPES = ("students", "groups", "class")
_REWARD_MAX_TITLE = 120
_REWARD_MAX_CONTENT = 2000


def _reward_candidates(klass: str | None) -> dict:
    """当前可选学生（键 = klass\\0student → 姓名/班级/机号）。

    ★ 与 /api/teacher/students 同一套筛选：课中强制本班 + 本堂开始之后，
      所以老师不会把礼包发给上一堂课的人。
    """
    f = _filter(klass, None)
    rows = db().students(None, f["demo"], f["klass"], f["day"])
    out = {}
    for r in rows:
        k, stu, host = r[0] or "", r[1] or "", r[2] or ""
        if not stu:
            continue
        out["%s\u0000%s" % (k, stu)] = {
            "klass": k, "student": stu, "host": host,
        }
    return out


def _reward_batch_id(req: str = "") -> str:
    """批次号。★ 7.0.5：带 reqId 时**由 reqId 派生**，同一请求重发得到同一批次，
    服务端据此判重（以前纯时间戳，毫秒尾数一变就是新批次，重复提交就重复发）。"""
    if req:
        keep = re.sub(r"[^0-9A-Za-z]", "", req)[:24]
        if keep:
            return "R" + keep
    return "R%s%05d" % (time.strftime("%Y%m%d%H%M%S", time.localtime()),
                        int(time.time() * 1000) % 100000)


@router.post("/reward/send", response_model=None)
def reward_send(body: dict) -> dict:
    """给部分学生 / 部分小组 / 全班发一份奖励礼包。

    body:
        scope       students | groups | class
        scopeLabel  发送记录里的范围文案（如「第 2 组 · 7 人」）
        targets     [{klass, student}] —— 前端按已保存的分组结果算好；
                    scope=class 时可以留空，后端按当前筛选取全班
        kind        url | text | points | pet | petEgg | shard
                    （前两项只发礼包卡；后四项同时写服务端钱包）
        amount      数量（points/petEgg/shard 用，1~1000）
        petId       宠物 id（kind=pet 用）
        title       礼包标题（可空，默认「老师送来的奖励」）
        content     网址或文字

    ★ 后端只认**当前名单里的人**：前端算错、旧页面缓存了转学生、有人手改
      请求包，都不会把礼包投到不存在的学生名下。
    """
    if not isinstance(body, dict):
        body = {}
    scope = str(body.get("scope") or "students").strip()
    kind = str(body.get("kind") or "").strip()
    title = str(body.get("title") or "").strip()[:_REWARD_MAX_TITLE]
    content = str(body.get("content") or "").strip()[:_REWARD_MAX_CONTENT]
    scope_label = str(body.get("scopeLabel") or "").strip()[:120]
    if scope not in _REWARD_SCOPES:
        return _fail("BAD_SCOPE", "不认识的接收范围：%s" % scope)
    if kind not in _REWARD_KINDS:
        return _fail("BAD_KIND", "不认识的奖励类型。")
    if kind in ("url", "text") and not content:
        return _fail("NO_CONTENT", "奖励内容不能为空。")
    if kind == "url":
        low = content.lower()
        if not (low.startswith("http://") or low.startswith("https://")):
            return _fail("BAD_URL", "网址要以 http:// 或 https:// 开头。")

    # ★ 5.5.3：数量与宠物 id 改为**显式字段**。
    #   以前 amount 是从 content 猜的（int(content)），前端又没有数量输入，
    #   老师只能在"文字内容"框里敲数字，敲错就静默发 1 个。
    amount = 1
    if kind in _REWARD_AMOUNT_KINDS:
        try:
            amount = int(body.get("amount") if body.get("amount") is not None else 1)
        except (TypeError, ValueError):
            return _fail("BAD_AMOUNT", "数量必须是整数。")
        if amount < 1 or amount > 1000:
            return _fail("BAD_AMOUNT", "数量要在 1 ~ 1000 之间。")
    pet_id = str(body.get("petId") or content or "").strip()
    if kind == "pet" and not pet_id:
        return _fail("NO_PET", "请选择要发放的宠物。")
    title = title or "老师送来的奖励"

    candidates = _reward_candidates(str(body.get("klass") or "").strip() or None)
    wanted = []
    if scope == "class":
        wanted = list(candidates.keys())
    else:
        raw = body.get("targets") or []
        if not isinstance(raw, list):
            return _fail("BAD_TARGETS", "接收对象格式不对。")
        for t in raw:
            if not isinstance(t, dict):
                continue
            k = str(t.get("klass") or "").strip()
            n = str(t.get("student") or "").strip()
            key = "%s\u0000%s" % (k, n)
            if key in candidates and key not in wanted:
                wanted.append(key)
        if not wanted:
            return _fail("NO_TARGET", "没找到要接收礼包的学生，请重新选人。")

    # ★ 5.8.0：宠物名查一次就够了，放进 payload 让学生端 Toast 显示
    #   "收到 宠物：小火龙"，而不只是一个内部 id。
    pet_name = ""
    if kind == "pet" and pet_id:
        try:
            from src.pet_catalog import CATALOG
            pet_name = next(
                (str(x.get("name") or "") for x in CATALOG
                 if str(x.get("id") or "") == pet_id),
                "",
            )
        except Exception:                            # noqa: BLE001
            pet_name = ""

    # ★ 7.0.5：``reqId`` 是前端点「发送」那一次的请求号。带上它，同一批次
    #   重发（网络重发、页面没关又点一次）不会重复入账；不带则沿用老行为。
    req = str(body.get("reqId") or "").strip()
    batch = _reward_batch_id(req)
    d = db()
    if req:
        try:
            got = d.q.execute(
                "SELECT 1 FROM calls WHERE kind='reward' AND qid=? LIMIT 1",
                (batch,)).fetchone()
        except Exception:                            # noqa: BLE001
            got = None
        if got:
            return {"ok": True, "data": {
                "batch": batch, "sent": 0, "title": title, "kind": kind,
                "walletOk": 0, "walletFailed": [], "duplicate": True,
                "message": "这份礼包已经发过了（重复提交被忽略），学生端不会重复收到。",
            }}
    reward = RewardPayloadData(
        kind=kind, title=title, content=content,
        scope=scope, scopeLabel=scope_label or {
            "students": "部分学生", "groups": "部分小组", "class": "全班",
        }[scope],
        amount=amount if kind in _REWARD_AMOUNT_KINDS else 1,
        petName=pet_name,
    )
    payload = json.dumps(reward.model_dump(), ensure_ascii=False,
                         separators=(",", ":"))
    wallet_ok = 0
    wallet_failed = []
    delivered = 0
    for key in wanted:
        who = candidates[key]
        # ★ 5.8.0：钱包类**先落账、成功才投卡**。
        #   以前先写 calls 再补账，账失败时学生端照样弹"到账"Toast ——
        #   学生看到提示、钱包却没变，比 5.7.0 的"读不出来"更伤信任。
        if kind in ("points", "pet", "petEgg", "shard"):
            try:
                wallet_kind = {"petEgg": "eggs", "shard": "shards"}.get(kind, kind)
                # ★ 7.0.5：ref 用批次号 —— 同一批次对同一个学生只入账一次
                #   （pet_grant 内部会再拼学号，所以同批不同人互不影响）。
                r = d.pet_grant(who["klass"], who["student"], wallet_kind,
                                amount, pet_id if kind == "pet" else "", "teacher",
                                ref=batch)
                if isinstance(r, dict) and r.get("ok") is False:
                    wallet_failed.append({
                        "student": who["student"],
                        "reason": str(r.get("error") or "GRANT_FAILED"),
                    })
                    continue                         # 没到账 → 不发卡
                wallet_ok += 1
            except Exception as e:                    # noqa: BLE001
                wallet_failed.append({"student": who["student"],
                                      "reason": type(e).__name__})
                continue                             # 同上
        d.add_call(who["klass"], who["student"], who["host"],
                   "reward", payload, batch, "teacher", "pending")
        delivered += 1
    try:
        kevents.emit({"type": "reward", "batch": batch,
                      "count": delivered, "kind": kind})
    except Exception:
        pass
    msg = "已写入 %d 份礼包，学生端确认后显示内容。" % delivered
    if kind in ("points", "pet", "petEgg", "shard"):
        if wallet_failed:
            msg += " 其中 %d 份钱包发放失败（见 walletFailed）。" % len(wallet_failed)
        else:
            msg += " 钱包已到账 %d 份。" % wallet_ok
    return {"ok": True, "data": {
        "batch": batch, "sent": delivered, "title": title,
        "kind": kind,
        "walletOk": wallet_ok,
        "walletFailed": wallet_failed,
        "message": msg,
    }}


@router.get("/rewards", response_model=None)
def reward_history(limit: int = 20) -> dict:
    """按批次看发送记录：目标数 / 已送达 / 已拆开（来自学生回执）。"""
    try:
        n = max(1, min(100, int(limit)))
    except (TypeError, ValueError):
        n = 20
    rows = db().q.execute(
        "SELECT qid, MIN(text), MAX(ts), COUNT(*),"
        " SUM(CASE WHEN COALESCE(state,'')<>'pending' THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN state='done' THEN 1 ELSE 0 END)"
        " FROM calls WHERE kind='reward' AND COALESCE(qid,'')<>''"
        " GROUP BY qid ORDER BY MAX(ts) DESC LIMIT ?", (n,)).fetchall()
    items = []
    for qid, text, ts, total, delivered, opened in rows:
        try:
            p = RewardPayloadData.model_validate_json(text or "{}").model_dump()
        except Exception:                            # noqa: BLE001
            p = {}
        items.append({
            "batch": qid or "",
            "kind": p.get("kind") or "text",
            "title": p.get("title") or "老师送来的奖励",
            "content": p.get("content") or "",
            "scope": p.get("scope") or "",
            "scopeLabel": p.get("scopeLabel") or "",
            "ts": int(ts or 0),
            "targets": int(total or 0),
            "delivered": int(delivered or 0),
            "opened": int(opened or 0),
        })
    return {"ok": True, "data": {"items": items}}


@router.post("/review", response_model=None)
def save_review(body: dict) -> dict:
    """老师给学生写一条评价（等级 + 一句话），可同时下发到他的学生端。

    body: {klass, student, level, text, push}
      level：A / B / C / D（A 最好）；也可以传 1~5 的星级，前端自己定，这里只存字符串
    """
    klass = str(body.get("klass") or "").strip()
    student = str(body.get("student") or "").strip()
    level = str(body.get("level") or "").strip().upper()[:4]
    text = str(body.get("text") or "").strip()[:200]
    push = bool(body.get("push", True))
    if not student:
        return _fail("EMPTY", "缺少学生姓名。")
    if not level and not text:
        return _fail("EMPTY", "至少要选一个等级或写一句话。")

    ts = int(time.time())
    arr = _reviews()
    # 同一学生只保留最新一条（老师改评价就是覆盖，不留历史包袱）
    arr = [r for r in arr if not (r.get("klass") == klass and r.get("student") == student)]
    rec = {"klass": klass, "student": student, "level": level,
           "text": text, "ts": ts}
    arr.append(rec)
    _write_reviews(arr)

    sent = 0
    if push:
        line = "　".join(x for x in (level and ("评价 %s" % level),
                                    text) if x)
        db().add_call(klass, student, "", "review", line, "", "teacher", "pending")
        sent = 1
    return {"ok": True, "data": {"review": rec, "sent": sent}}


@router.get("/reviews", response_model=None)
def list_reviews(klass: str | None = None) -> dict:
    """读评价（分组页回显用）。"""
    k = (klass or "").strip()
    items = [r for r in _reviews() if not k or r.get("klass") == k]
    items.sort(key=lambda r: -int(r.get("ts") or 0))
    return {"ok": True, "data": {"items": items, "count": len(items)}}

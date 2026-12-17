# -*- coding: utf-8 -*-
"""碎片商店域：商品配置 / 购买 / 待使用 / 使用到账（5.9.0 从 features.py 拆出）。

★ 使用（shop_use）是"碎片换道具"的唯一出口：买到的道具躺在 shop_purchase 里，
  必须在这里落账（加星 / 发蛋 / 发宠物 / 当场抽），否则学生看到"用了没反应"。
"""
import json
import logging
import re
import sqlite3
import time
import uuid

from src import pet_rules as _pet_rules

from ._feat_common import _DAY, _WEEK, _i, _loads, _now, _s
from .pets import _ensure_wallet, _ledger, pet_draw_free, pet_wallet

log = logging.getLogger("xk.features.shop")

__all__ = (
    "shop_list", "shop_set", "shop_buy", "shop_pending", "shop_use",
)

_KINDS = ("draw_ticket", "stars", "egg", "pet")
_LIMIT_RE = re.compile(r"^(\d+)/(day|week|user)$")


# ------------------------------------------------------------------ 碎片商店
_KIND_DESC = {
    "draw_ticket": "使用后当场抽一次盲盒（出蛋或补碎片）",
    "stars": "使用后立刻加星（积分）",
    "egg": "使用后立刻获得宠物蛋，去「抽奖」页开蛋",
    "pet": "使用后宠物直接进入图鉴",
}


def _shop_dict(r):
    payload = _loads(r[8], {})
    kind = _s(r[3])
    desc = _KIND_DESC.get(kind, "使用后按商品配置发放")
    if kind == "stars":
        desc = "使用后立刻 +%d 星（积分）" % max(0, _i(payload.get("points"), 1))
    elif kind == "egg":
        desc = "使用后立刻获得 %d 枚宠物蛋" % max(0, _i(payload.get("count"), 1))
    elif kind == "draw_ticket":
        desc = "使用后当场抽 %d 次盲盒（出蛋或补碎片）" % max(0, _i(payload.get("count"), 1))
    return {
        "id": _i(r[0]), "sku": _s(r[1]), "name": _s(r[2]), "kind": kind,
        "priceShards": _i(r[4]), "price_shards": _i(r[4]),
        "limitPer": _s(r[5]), "limit_per": _s(r[5]),
        "stock": _i(r[6]), "enabled": _i(r[7]) == 1,
        "payload": payload, "desc": desc,
    }


_SHOP_COLS = ("id,sku,name,kind,price_shards,limit_per,stock,enabled,payload")


def _purchase_counts(_db, klass, student, now=None):
    """算 remaining 用的两套计数：各 SKU 总销量 + 该学生在各窗口内的已购数。"""
    now = int(now or time.time())
    sold = {_s(r[0]): _i(r[1]) for r in _db.q.execute(
        "SELECT sku,COUNT(*) FROM shop_purchase GROUP BY sku").fetchall()}
    mine = {"day": {}, "week": {}, "user": {}}
    if student:
        for unit, since in (("day", now - _DAY), ("week", now - _WEEK),
                            ("user", 0)):
            sql = ("SELECT sku,COUNT(*) FROM shop_purchase"
                   " WHERE klass=? AND student=?")
            args = [_s(klass), student]
            if since:
                sql += " AND created_at>=?"
                args.append(since)
            for sku, n in _db.q.execute(sql + " GROUP BY sku", args).fetchall():
                mine[unit][_s(sku)] = _i(n)
    return sold, mine


def _remaining_of(item, sold, mine):
    """该学生还能兑几次：限购与库存取小；``None`` = 不限。"""
    left = None
    m = _LIMIT_RE.match(_s(item.get("limitPer")))
    if m:
        n, unit = _i(m.group(1)), m.group(2)
        used = (mine.get(unit) or {}).get(_s(item.get("sku")), 0)
        left = max(0, n - used)
    stock = _i(item.get("stock"))
    if stock >= 0:
        s_left = max(0, stock - _i(sold.get(_s(item.get("sku")))))
        left = s_left if left is None else min(left, s_left)
    return left


def shop_list(_db, enabled_only=True, klass="", student="") -> dict:
    """商品列表；带 ``klass/student`` 时每件附 ``remaining``（还能兑几次）。

    ★ 5.8.4 修复（S10）：以前后端不下发剩余次数，限购用完了按钮照样能点，
      点下去只得到一句"教师端暂时不可用：LIMIT"。现在剩余次数随列表下发，
      前端据此置灰，接口错误码也有对应中文。
    """
    where = "enabled=1" if enabled_only else "1=1"
    rows = _db.q.execute(
        "SELECT " + _SHOP_COLS + " FROM shop_item WHERE " + where +
        " ORDER BY id ASC").fetchall()
    items = [_shop_dict(r) for r in rows]
    if student:
        sold, mine = _purchase_counts(_db, klass, student)
        for it in items:
            it["remaining"] = _remaining_of(it, sold, mine)
    return {"items": items}


def shop_set(_db, items) -> dict:
    """教师端批量上架/更新；只接受已知字段。"""
    if not isinstance(items, list):
        return {"ok": False, "error": "BAD_CONFIG"}
    clean = []
    seen = set()
    for raw in items:
        if not isinstance(raw, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        sku = _s(raw.get("sku") or raw.get("SKU"))
        name = _s(raw.get("name"))
        kind = _s(raw.get("kind"))
        price = _i(raw.get("priceShards", raw.get("price_shards")), -1)
        limit_per = _s(raw.get("limitPer", raw.get("limit_per")) or "")
        payload = raw.get("payload") or {}
        if not isinstance(payload, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        if (not sku or not name or kind not in _KINDS or price < 0
                or sku in seen):
            return {"ok": False, "error": "BAD_CONFIG"}
        if limit_per and not _LIMIT_RE.match(limit_per) and limit_per != "1/user":
            return {"ok": False, "error": "BAD_CONFIG"}
        seen.add(sku)
        clean.append((sku, name, kind, price, limit_per,
                      _i(raw.get("stock"), -1),
                      1 if raw.get("enabled", 1) else 0,
                      payload))
    with _db._lock:
        # ★ 5.6.0 修复：整表保存语义 —— 先删掉不在本次列表里的旧商品。
        #   原来只 upsert（ON CONFLICT DO UPDATE），老师删掉一件再保存时
        #   旧行仍留在库里，界面上"删了却还在"。shop_purchase 是独立流水，不受影响。
        keep = [c[0] for c in clean]
        if keep:
            _db.con.execute(
                "DELETE FROM shop_item WHERE sku NOT IN (%s)"
                % ",".join("?" * len(keep)), keep)
        else:
            _db.con.execute("DELETE FROM shop_item")
        for sku, name, kind, price, limit_per, stock, enabled, payload in clean:
            _db.con.execute(
                "INSERT INTO shop_item(sku,name,kind,price_shards,limit_per,"
                "stock,enabled,payload) VALUES(?,?,?,?,?,?,?,?)"
                " ON CONFLICT(sku) DO UPDATE SET name=excluded.name,"
                " kind=excluded.kind, price_shards=excluded.price_shards,"
                " limit_per=excluded.limit_per, stock=excluded.stock,"
                " enabled=excluded.enabled, payload=excluded.payload",
                (sku, name, kind, price, limit_per, stock, enabled,
                 json.dumps(payload, ensure_ascii=False)))
        _db.con.commit()
    return {"ok": True, "count": len(clean), "items": shop_list(_db, False)["items"]}


def _granted_of(item, klass="", student=""):
    """按商品配置算出一次兑换"使用时应发什么"；pet 需查重，失败抛错由调用方处理。

    ★ 5.8.4：``draw_ticket`` 不再发 ``drawCount``（那是累计抽奖次数统计，没人消费），
      改为 ``draws=1`` —— 由 ``shop_use`` 当场兑现一次免费抽奖。
    """
    payload = item.get("payload") or {}
    kind = item.get("kind") or ""
    granted = {"points": 0, "shards": 0, "eggs": 0, "draws": 0, "petId": ""}
    if kind == "draw_ticket":
        granted["draws"] = max(0, _i(payload.get("count"), 1))
    elif kind == "stars":
        granted["points"] = max(0, _i(payload.get("points"), 1))
    elif kind == "egg":
        granted["eggs"] = max(0, _i(payload.get("count"), 1))
    elif kind == "pet":
        pid = _s(payload.get("petId") or payload.get("pet_id"))
        if not pid:
            return None, "BAD_CONFIG"
        granted["petId"] = pid
    else:
        return None, "BAD_CONFIG"
    return granted, ""


def _grant_to_wallet(_db, klass, student, granted, detail, ref):
    """把一份已算好的奖励真正落到钱包 + 宠物图鉴 + 流水。

    ★ 5.8.4：补 ``_ensure_wallet`` —— 原来只 UPDATE，钱包行不存在时影响 0 行，
      接口照样返回 ``ok``，奖励静默丢失（学生看到"已到账"但什么都没加）。
    """
    now = _now()
    _ensure_wallet(_db, klass, student)
    _db.con.execute(
        "UPDATE pet_wallet SET shards=shards+?,points=points+?,eggs=eggs+?,"
        "updated_at=? WHERE klass=? AND student=?",
        (granted.get("shards", 0), granted.get("points", 0),
         granted.get("eggs", 0), now, _s(klass), student))
    pid = granted.get("petId") or ""
    if pid:
        _db.con.execute(
            "INSERT INTO pet_owned(klass,student,pet_id,level,attr_int,"
            "attr_sta,attr_agi,source,obtained_at) VALUES(?,?,?,1,1,1,1,"
            "'shop',?)", (_s(klass), student, pid, now))
    _ledger(_db, klass, student, detail.get("kind", "shop_use"),
            dpts=granted.get("points", 0), dshards=granted.get("shards", 0),
            deggs=granted.get("eggs", 0), ref_id=ref,
            detail=detail, operator="system")


def shop_buy(_db, klass, student, sku, ref="") -> dict:
    """学生兑换：校验库存/限购/余额后**只扣碎片并生成待用兑换**，不直接发货。

    ★ 5.8.1：以前这里扣碎片的同时就把星/蛋发到账，学生只看到碎片变少、
       没看到东西进账，反馈像"吞了碎片"。现在拆成两步：兑换进「我的兑换」，
       学生自己点「使用」才到账（shop_use），因果链全程可见。
       限购/库存仍按 purchase 流水统计，兑换即占名额。
    """
    student, sku = _s(student), _s(sku)
    if not student or not sku:
        return {"ok": False, "error": "EMPTY"}
    now = _now()
    # ★ 5.8.4 修复（S9）：带 reqId 的兑换幂等，超时重试不会扣两次碎片
    ref = "shopbuy:%s:%s" % (ref or uuid.uuid4().hex, student)
    with _db._lock:
        if _db.q.execute("SELECT 1 FROM pet_ledger WHERE kind='shop_buy'"
                         " AND ref_id=?", (ref,)).fetchone():
            return {"ok": True, "duplicate": True, "sku": sku,
                    "message": "这笔兑换已经进「我的兑换」了，去点使用即可",
                    "wallet": pet_wallet(_db, klass, student)}
        row = _db.q.execute(
            "SELECT " + _SHOP_COLS + " FROM shop_item WHERE sku=?",
            (sku,)).fetchone()
        if not row or _i(row[7]) != 1:
            return {"ok": False, "error": "NOT_FOUND"}
        item = _shop_dict(row)
        stock = _i(row[6])
        sold = _i(_db.q.execute(
            "SELECT COUNT(*) FROM shop_purchase WHERE sku=?", (sku,)).fetchone()[0])
        if stock >= 0 and sold >= stock:
            return {"ok": False, "error": "NO_STOCK"}
        limit_per = _s(row[5])
        if limit_per:
            m = _LIMIT_RE.match(limit_per)
            if m:
                n = _i(m.group(1))
                unit = m.group(2)
                args = [sku, _s(klass), student]
                sql = ("SELECT COUNT(*) FROM shop_purchase WHERE sku=?"
                       " AND klass=? AND student=?")
                if unit != "user":
                    sql += " AND created_at>=?"
                    args.append(now - (_DAY if unit == "day" else _WEEK))
                used = _i(_db.q.execute(sql, args).fetchone()[0])
                if used >= n:
                    return {"ok": False, "error": "LIMIT"}
        price = _i(row[4])
        _ensure_wallet(_db, klass, student)
        bal = _db.q.execute(
            "SELECT shards FROM pet_wallet WHERE klass=? AND student=?",
            (_s(klass), student)).fetchone()
        if not bal or _i(bal[0]) < price:
            return {"ok": False, "error": "NOT_ENOUGH", "need": price}
        # 先确认这件商品"能用"（配置坏就别让学生白花碎片）
        granted, err = _granted_of(item)
        if err:
            return {"ok": False, "error": err}
        _db.con.execute(
            "UPDATE pet_wallet SET shards=shards-?,updated_at=? WHERE klass=? AND student=?",
            (price, now, _s(klass), student))
        _ledger(_db, klass, student, "shop_buy",
                dpts=0, dshards=-price, deggs=0,
                ref_id=ref,
                detail={"sku": sku, "kind": item.get("kind"), "price": price},
                operator="system")
        _db.con.execute(
            "INSERT INTO shop_purchase(sku,klass,student,created_at,used,paid)"
            " VALUES(?,?,?,?,0,?)", (sku, _s(klass), student, now, price))
        _db.con.commit()
    return {"ok": True, "sku": sku, "kind": item.get("kind"),
            "message": "兑换成功，到「我的兑换」点「使用」领取",
            "wallet": pet_wallet(_db, klass, student)}


def shop_pending(_db, klass, student, limit=30) -> dict:
    """该学生"已兑换未使用"的清单，学生端「我的兑换」区展示。"""
    student = _s(student)
    if not student:
        return {"items": []}
    rows = _db.q.execute(
        "SELECT p.id,p.sku,p.created_at,i.name,i.kind,i.payload"
        " FROM shop_purchase p LEFT JOIN shop_item i ON i.sku=p.sku"
        " WHERE p.klass=? AND p.student=? AND COALESCE(p.used,1)=0"
        " ORDER BY p.id DESC LIMIT ?",
        (_s(klass), student, max(1, min(100, int(limit or 30))))).fetchall()
    items = []
    for r in rows:
        item = {"sku": _s(r[1]), "name": _s(r[3]) or _s(r[1]),
                "kind": _s(r[4]), "payload": _loads(r[5], {})}
        granted, _ = _granted_of(item)
        items.append({
            "id": _i(r[0]), "sku": _s(r[1]), "name": item["name"],
            "kind": item["kind"], "payload": item["payload"],
            "granted": granted or {}, "ts": _i(r[2]),
        })
    return {"items": items}


def _refund_purchase(_db, klass, student, pid, sku, paid, reason) -> int:
    """把一件"发不出去"的兑换原价退成碎片并清券（调用方已持锁）。

    ★ 5.8.4 修复（S3/S4）：商品被老师删掉、或学生已经拥有指定宠物时，
      以前直接返回 BAD_CONFIG / ALREADY_OWNED —— 券永远卡在「我的兑换」，
      碎片也拿不回来。现在统一折算成碎片退回，并把券标记为已处理。
    """
    paid = max(0, _i(paid))
    now = _now()
    if paid:
        _ensure_wallet(_db, klass, student)
        _db.con.execute(
            "UPDATE pet_wallet SET shards=shards+?,updated_at=?"
            " WHERE klass=? AND student=?", (paid, now, _s(klass), student))
        _ledger(_db, klass, student, "shop_refund", dpts=0, dshards=paid,
                deggs=0, ref_id=("shoprefund:%s" % pid),
                detail={"sku": sku, "reason": reason, "refund": paid},
                operator="system")
    _db.con.execute("UPDATE shop_purchase SET used=1 WHERE id=?", (pid,))
    _db.con.commit()
    return paid


def shop_use(_db, klass, student, purchase_id) -> dict:
    """学生使用一件已兑换商品：发货 + 标记 used=1，重复点只发一次。"""
    student = _s(student)
    try:
        pid = int(purchase_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "BAD_ID"}
    if not student or not pid:
        return {"ok": False, "error": "EMPTY"}
    with _db._lock:
        row = _db.q.execute(
            "SELECT p.id,p.sku,p.used,i.name,i.kind,i.payload,p.paid"
            " FROM shop_purchase p LEFT JOIN shop_item i ON i.sku=p.sku"
            " WHERE p.id=? AND p.klass=? AND p.student=?",
            (pid, _s(klass), student)).fetchone()
        if not row:
            return {"ok": False, "error": "NOT_FOUND"}
        if _i(row[2]) == 1:
            return {"ok": True, "already": True, "message": "这件已经领取过了"}
        sku = _s(row[1])
        paid = _i(row[6])
        if not paid:
            # 5.8.4 之前的老兑换没有 paid 列，按当前标价兜底
            cur = _db.q.execute(
                "SELECT price_shards FROM shop_item WHERE sku=?", (sku,)).fetchone()
            paid = _i(cur[0]) if cur else 0
        item = {"sku": sku, "name": _s(row[3]),
                "kind": _s(row[4]), "payload": _loads(row[5], {})}
        granted, err = _granted_of(item, _s(klass), student)
        if err:
            # 商品被删/下架/配置残缺：券不可能再发得出去，原价退碎片
            back = _refund_purchase(_db, klass, student, pid, sku, paid,
                                    "sku_gone")
            return {"ok": False, "error": "SKU_GONE", "refunded": back,
                    "message": ("该商品已下架，已把 %d 碎片退回" % back) if back
                    else "该商品已下架，请联系老师补回碎片",
                    "wallet": pet_wallet(_db, klass, student)}
        if granted.get("petId") and _db.q.execute(
                "SELECT 1 FROM pet_owned WHERE klass=? AND student=? AND pet_id=?",
                (_s(klass), student, granted["petId"])).fetchone():
            back = _refund_purchase(_db, klass, student, pid, sku, paid,
                                    "already_owned")
            return {"ok": False, "error": "ALREADY_OWNED", "refunded": back,
                    "message": ("你已经有这只宠物了，已把 %d 碎片退回" % back) if back
                    else "你已经有这只宠物了",
                    "wallet": pet_wallet(_db, klass, student)}
        # ★ 5.8.4：盲盒兑换券当场兑现一次免费抽奖（不再发"抽奖次数"空字段）
        if item["kind"] == "draw_ticket":
            times = max(1, int(granted.get("draws") or 1))
            eggs = shards = 0
            last = {}
            for _n in range(times):
                last = pet_draw_free(_db, klass, student,
                                     "shopuse:%s" % uuid.uuid4().hex)
                if not last.get("ok"):
                    return {"ok": False,
                            "error": last.get("error") or "DRAW_FAILED"}
                eggs += 1 if last.get("egg") else 0
                shards += int(last.get("shards") or 0)
            _db.con.execute("UPDATE shop_purchase SET used=1 WHERE id=?", (pid,))
            _db.con.commit()
            bits = []
            if eggs:
                bits.append("抽到 %d 枚盲盒蛋，去「抽奖」页开蛋" % eggs)
            if shards:
                bits.append("补偿 %d 碎片" % shards)
            return {"ok": True, "draw": last,
                    "granted": {"draws": times},
                    "message": "、".join(bits) or "已兑现一次抽奖",
                    "wallet": pet_wallet(_db, klass, student)}
        _grant_to_wallet(
            _db, klass, student, granted,
            {"sku": item["sku"], "kind": "shop_use", "granted": granted},
            ("shopuse:" + uuid.uuid4().hex))
        _db.con.execute("UPDATE shop_purchase SET used=1 WHERE id=?", (pid,))
        _db.con.commit()
    return {"ok": True, "granted": granted,
            "message": "已到账",
            "wallet": pet_wallet(_db, klass, student)}

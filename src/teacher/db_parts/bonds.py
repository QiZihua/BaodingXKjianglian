# -*- coding: utf-8 -*-
"""宠物羁绊域：规则配置 + 按图鉴算当前生效加成（5.9.0 从 features.py 拆出）。"""
import json
import logging

from src import pet_rules as _pet_rules
from src.pet_catalog import rarity_of

from ._feat_common import _i, _loads, _s

log = logging.getLogger("xk.features.bonds")

__all__ = ("bond_list", "bond_set", "bond_effective")


# ------------------------------------------------------------------ 宠物羁绊
_BOND_COLS = "id,bond_id,name,requirement,effect,enabled"


def _bond_dict(r):
    return {
        "id": _i(r[0]), "bondId": _s(r[1]), "name": _s(r[2]),
        "requirement": _loads(r[3], {}), "effect": _loads(r[4], {}),
        "enabled": _i(r[5]) == 1,
    }


def bond_list(_db, enabled_only=True) -> dict:
    where = "enabled=1" if enabled_only else "1=1"
    rows = _db.q.execute(
        "SELECT " + _BOND_COLS + " FROM bond_rule WHERE " + where +
        " ORDER BY id ASC").fetchall()
    return {"items": [_bond_dict(r) for r in rows]}


def bond_set(_db, rules) -> dict:
    """教师端批量配置羁绊；requirement/effect 均为 JSON 对象。"""
    if not isinstance(rules, list):
        return {"ok": False, "error": "BAD_CONFIG"}
    clean, seen = [], set()
    for raw in rules:
        if not isinstance(raw, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        bid = _s(raw.get("bondId") or raw.get("bond_id"))
        name = _s(raw.get("name"))
        req, eff = raw.get("requirement"), raw.get("effect")
        if not bid or not name or not isinstance(req, dict) or not isinstance(eff, dict):
            return {"ok": False, "error": "BAD_CONFIG"}
        if bid in seen:
            return {"ok": False, "error": "BAD_CONFIG"}
        seen.add(bid)
        clean.append((bid, name, json.dumps(req, ensure_ascii=False),
                      json.dumps(eff, ensure_ascii=False),
                      1 if raw.get("enabled", 1) else 0))
    with _db._lock:
        # ★ 5.6.0 修复：整表保存语义 —— 删掉不在本次列表里的旧羁绊
        keep = [c[0] for c in clean]
        if keep:
            _db.con.execute(
                "DELETE FROM bond_rule WHERE bond_id NOT IN (%s)"
                % ",".join("?" * len(keep)), keep)
        else:
            _db.con.execute("DELETE FROM bond_rule")
        for bid, name, req, eff, enabled in clean:
            _db.con.execute(
                "INSERT INTO bond_rule(bond_id,name,requirement,effect,enabled)"
                " VALUES(?,?,?,?,?) ON CONFLICT(bond_id) DO UPDATE SET"
                " name=excluded.name,requirement=excluded.requirement,"
                " effect=excluded.effect,enabled=excluded.enabled",
                (bid, name, req, eff, enabled))
        _db.con.commit()
    return {"ok": True, "count": len(clean), "items": bond_list(_db, False)["items"]}


def _requirement_met(req, pet_ids):
    pets = req.get("pets")
    if isinstance(pets, list):
        owned = set(pet_ids)
        return bool(pets) and all(_s(p) in owned for p in pets)
    rarity = _s(req.get("rarity"))
    if rarity:
        count = max(1, _i(req.get("count"), 1))
        have = sum(1 for p in pet_ids if _s(rarity_of(p)) == rarity)
        return have >= count
    return False


def bond_effective(_db, klass, student) -> dict:
    """已激活羁绊：效果求和放在顶层，active 列出命中的规则。

    返回 ``{"ok":true,"active":[{bondId,name,effect}],"shards":1,...}``，
    同时兼容"只取效果字典"与"看激活列表"两种调用方。
    """
    empty = {"ok": True, "active": []}
    student = _s(student)
    if not student:
        return empty
    pet_ids = [str(r[0]) for r in _db.q.execute(
        "SELECT pet_id FROM pet_owned WHERE klass=? AND student=?",
        (_s(klass), student)).fetchall()]
    if not pet_ids:
        return empty
    out, active = {}, []
    for r in _db.q.execute(
            "SELECT bond_id,name,requirement,effect FROM bond_rule"
            " WHERE enabled=1 ORDER BY id ASC").fetchall():
        try:
            req = json.loads(r[2] or "{}")
            eff = json.loads(r[3] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(req, dict) or not isinstance(eff, dict):
            continue
        if not _requirement_met(req, pet_ids):
            continue
        active.append({"bondId": _s(r[0]), "name": _s(r[1]), "effect": eff})
        for k, v in eff.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k] = out.get(k, 0) + v
    out.update({"ok": True, "active": active})
    return out

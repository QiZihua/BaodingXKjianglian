# -*- coding: utf-8 -*-
"""620 规则分包：``<题库>/.rules/`` —— 规则性质的代码/参数随内容包热更新。

为什么要这一层
--------------
判分包（``src/judge_pkg.py``，5.11）解决了「怎么判这一分」的算法热更，但**口径与参数**
还冻在内核 exe 里：经济参数（``pet_rules``）、题目级判分修正（``rule_patch``）、
彩蛋时限、任务星级……改一个数字要重冻 30 MB 内核、全班重装。

这一层把「规则性质」的东西搬出二进制：

    <题库>/.rules/
        __init__.py
        rules.py          # VALUES（扁平键值）+ 可选 HOOKS（纯函数）
        .rules.json       # {"version": "r1", "selftest": {...}}

它落在**题库目录内**，所以内容指纹（``content_service._scan``）天然覆盖它：
规则一改，指纹变，学生端下次开机自动重拉，不需要另建版本机制。

三条准入（不满足就不许进包，边界见 docs/620-内核与壳拆分及规则热更方案.md）
------------------------------------------------------------------
1. 纯数据或纯函数：不碰文件系统、不碰 Office COM、不开网络、不直接写库；
2. 可自检：``.rules.json`` 的 ``selftest`` 必须与 ``VALUES`` 对得上；
3. 有回退等价物：内置那份（``pet_rules`` / ``rule_patch``）永远完整可用。

三道保险（与 judge_pkg 同构）
----------------------------
1. 加载前把包里每个 ``.py`` 编译一遍，语法错直接拒绝；
2. 加载后自检：``selftest`` 逐键对拍，类型不符或值不符即判不合格；
3. 运行期：取不到值/算不出来就回退内置值，最坏是「用旧规则」，不会是「没有规则」。
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

PKG_NAME = "xk_rules"
RULES_DIR = ".rules"
META_FILE = ".rules.json"
ENTRY_FILE = "rules.py"

# 缓存：{题库绝对路径: {"sig":..., "status":..., "values":...}}
_CACHE: dict[str, dict] = {}


# ---------------------------------------------------------------- 内置基线
def builtin_values() -> dict:
    """内置规则值（``pet_rules`` 是它的唯一真源，这里只做形状转换）。

    刻意保持"扁平键值 + 两张表"的形状：规则包只需要覆盖键，不需要理解数据库。
    """
    from . import pet_rules as R

    return {
        # 加星
        "points_per_question": R.POINTS_PER_QUESTION,
        "egg_limit_seconds": R.EGG_LIMIT_SECONDS,
        "task_stars_per_question": R.TASK_STARS_PER_QUESTION,
        # 抽奖
        "draw_cost_stars": R.DRAW_COST_STARS,
        "draw_egg_rate": R.DRAW_EGG_RATE,
        "draw_pity": R.DRAW_PITY,
        "rarity_rates": dict(R.RARITY_RATES),
        "duplicate_shards": dict(R.DUPLICATE_SHARDS),
        "no_egg_shards_min": int(R.NO_EGG_SHARDS[0]),
        "no_egg_shards_max": int(R.NO_EGG_SHARDS[1]),
        "first_draw_free": R.FIRST_DRAW_FREE,
        # 培养
        "train_cost_specific": R.TRAIN_COST_SPECIFIC,
        "train_cost_random": R.TRAIN_COST_RANDOM,
        "train_random_rate": R.TRAIN_RANDOM_RATE,
        "upgrade_cost_sure": R.UPGRADE_COST_SURE,
        "upgrade_cost_chance": R.UPGRADE_COST_CHANCE,
        "upgrade_chance_rate": R.UPGRADE_CHANCE_RATE,
        "attr_base": R.ATTR_BASE,
        "attr_cap_step": R.ATTR_CAP_STEP,
        "level_max": R.LEVEL_MAX,
        "celebrate_seconds": R.CELEBRATE_SECONDS,
        # 碎片 ↔ 星
        "shard_per_star": R.SHARD_PER_STAR,
        "shard_per_draw": R.SHARD_PER_DRAW,
        # 整表
        "shop": [dict(x) for x in R.SHOP],
        "bonds": [dict(x) for x in R.BONDS],
    }


# 扁平规则键 → 老库 ``pet_config`` 的键（前端与回归都按老键读，不能改名）
_DB_KEYS = {
    "points_per_question": "points_per_question",
    "draw_cost_stars": "box_cost_stars",
    "draw_egg_rate": "box_egg_rate",
    "no_egg_shards_min": "box_shard_min",
    "no_egg_shards_max": "box_shard_max",
    "shard_per_draw": "box_shard_cost",
    "draw_pity": "pity_draws",
    "rarity_rates": "rarity_rates",
    "duplicate_shards": "duplicate_shards",
    "train_cost_specific": "train_cost_specific",
    "train_cost_random": "train_cost_random",
    "train_random_rate": "train_random_rate",
    "upgrade_cost_sure": "upgrade_cost_sure",
    "upgrade_cost_chance": "upgrade_cost_chance",
    "upgrade_chance_rate": "upgrade_chance_rate",
    "attr_base": "attr_base",
    "attr_cap_step": "attr_cap_step",
    "level_max": "level_max",
    "celebrate_seconds": "celebrate_seconds",
}


# ---------------------------------------------------------------- 定位
def rules_root(bank_root: str | Path | None = None) -> Path:
    """当前题库下的规则包目录（不保证存在）。"""
    if bank_root is None:
        from . import config
        bank_root = config.current_bank()
    return Path(bank_root) / RULES_DIR


def has_pkg(bank_root: str | Path | None = None) -> bool:
    try:
        d = rules_root(bank_root)
    except Exception:  # noqa: BLE001  题库未就绪时不该炸
        return False
    return (d / ENTRY_FILE).is_file()


def meta(bank_root: str | Path | None = None) -> dict:
    for cand in (rules_root(bank_root) / META_FILE,
                 rules_root(bank_root).parent / META_FILE):
        try:
            obj = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except Exception:  # noqa: BLE001
            continue
    return {}


def _sig_dir(d: Path) -> str:
    """目录签名：路径 + 大小 + 修改时间（够判"换没换"，与 judge_pkg 同口径）。"""
    h = hashlib.sha256()
    for p in sorted(d.rglob("*.py")):
        try:
            st = p.stat()
        except OSError:
            continue
        h.update(p.relative_to(d).as_posix().encode("utf-8"))
        h.update(b"\0%d\0%d\0" % (st.st_size, int(st.st_mtime)))
    return h.hexdigest()[:16]


def _purge(name: str = PKG_NAME) -> None:
    for k in [k for k in list(sys.modules) if k == name or k.startswith(name + ".")]:
        sys.modules.pop(k, None)


# ---------------------------------------------------------------- 加载
def _compile_all(d: Path) -> tuple[bool, str]:
    bad = []
    for p in sorted(d.rglob("*.py")):
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except SyntaxError as exc:
            bad.append("%s 第 %s 行：%s" % (p.relative_to(d).as_posix(),
                                           exc.lineno, exc.msg))
        except Exception as exc:  # noqa: BLE001
            bad.append("%s：%s" % (p.relative_to(d).as_posix(), exc))
    if bad:
        return False, "规则包有语法错误：" + "；".join(bad[:3])
    return True, ""


def _load_module(d: Path):
    _purge()
    spec = importlib.util.spec_from_file_location(
        PKG_NAME, d / "__init__.py",
        submodule_search_locations=[str(d)])
    if spec is None or spec.loader is None:
        raise ImportError("无法从 %s 加载规则包" % d)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[PKG_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


def _pack_values(d: Path) -> dict:
    """取包里的 VALUES（必须是与内置同形状的扁平字典）。"""
    mod = importlib.import_module(PKG_NAME + "." + ENTRY_FILE[:-3])
    vals = getattr(mod, "VALUES", None)
    if not isinstance(vals, dict):
        raise ValueError("rules.py 里没有 VALUES 字典")
    return vals


def _selftest(values: dict, bank_root: Path) -> dict:
    """自检：``.rules.json`` 声明的期望值必须与合并后的实际值一致。

    与判分包的差别：规则是**数据**，不需要跑题对拍，只验"键在、类型对、值相符"。
    没写 selftest 时退化为"每个键都必须是内置键的子集或显式新增"，防止手滑写错键名
    ——那种错最隐蔽：界面显示改了，实际读到的是内置值。
    """
    base = builtin_values()
    expect = meta(bank_root).get("selftest") or {}
    rows, bad = [], 0

    if isinstance(expect, dict) and expect:
        for k, want in expect.items():
            got = values.get(k, "<缺失>")
            ok = got == want
            rows.append({"key": k, "ok": ok,
                         "msg": "" if ok else "期望 %r，实得 %r" % (want, got)})
            bad += 0 if ok else 1
        return {"ok": bad == 0, "mode": "expect", "rows": rows,
                "msg": "" if bad == 0 else "%d 项自检未通过" % bad}

    unknown = [k for k in values if k not in base]
    for k in unknown:
        rows.append({"key": k, "ok": False, "msg": "未知规则键（内置没有同名键）"})
    bad += len(unknown)
    return {"ok": bad == 0, "mode": "keys", "rows": rows,
            "msg": "" if bad == 0 else "存在 %d 个未知规则键" % bad}


# ---------------------------------------------------------------- 对外
def version(bank_root: str | Path | None = None) -> str:
    """规则版本：包自带 ``version`` 优先，否则用内置 ``PET_RULES_VERSION``。"""
    from . import pet_rules as R
    try:
        v = str(meta(bank_root).get("version") or "").strip()
    except Exception:  # noqa: BLE001
        v = ""
    return v or str(R.PET_RULES_VERSION)


def status(force: bool = False, bank_root: str | Path | None = None) -> dict:
    """规则包状态（给 /health 与设置页显示，必要时触发一次加载）。"""
    from . import config
    try:
        bank_root = Path(bank_root or config.current_bank())
    except Exception as exc:  # noqa: BLE001
        return {"present": False, "ready": False, "engine": "builtin",
                "version": "", "files": 0, "msg": "题库未就绪：%s" % exc,
                "selftest": [], "mode": "", "bank": ""}

    key = str(bank_root)
    d = bank_root / RULES_DIR
    base = {"present": has_pkg(bank_root), "ready": False, "engine": "builtin",
            "version": version(bank_root),
            "files": int(meta(bank_root).get("files") or 0),
            "at": int(meta(bank_root).get("at") or 0),
            "msg": "", "selftest": [], "mode": "", "bank": bank_root.name}
    if not base["present"]:
        base["msg"] = "用程序内置的规则（题库未自带规则包）"
        return base

    sig = _sig_dir(d)
    hit = _CACHE.get(key)
    if not force and hit and hit.get("sig") == sig:
        out = dict(hit["status"])
        out["present"] = True
        return out

    t0 = time.time()
    ok, msg = _compile_all(d)
    if not ok:
        st = dict(base, ready=False, msg=msg, mode="compile")
        vals = builtin_values()
    else:
        try:
            _load_module(d)
            pack = _pack_values(d)
            merged = dict(builtin_values())
            merged.update(pack)
        except Exception as exc:  # noqa: BLE001
            st = dict(base, ready=False, mode="import",
                      msg="规则包加载失败：%s" % exc)
            vals = builtin_values()
        else:
            r = _selftest(merged, bank_root)
            ok2 = bool(r.get("ok"))
            st = dict(base, ready=ok2, mode=str(r.get("mode") or ""),
                      msg=str(r.get("msg") or "") or "规则包自检通过",
                      selftest=list(r.get("rows") or []),
                      engine="pkg" if ok2 else "builtin")
            vals = merged if ok2 else builtin_values()
            if not st["files"]:
                st["files"] = sum(1 for _ in d.rglob("*.py"))
    st["cost_ms"] = int((time.time() - t0) * 1000)
    _CACHE[key] = {"sig": sig, "status": st, "values": vals}
    return dict(st)


def _cur_root(bank_root: str | Path | None = None) -> str:
    """当前题库绝对路径（拿不到就返回空串，调用方按"无包"处理）。"""
    if bank_root:
        return str(Path(bank_root))
    try:
        from . import config
        d = config.current_bank()
        return str(Path(d)) if d else ""
    except Exception:  # noqa: BLE001
        return ""


def values(bank_root: str | Path | None = None) -> dict:
    """当前生效的整套规则值（包不合格/不存在时回退内置）。"""
    key = _cur_root(bank_root)
    st = status(bank_root=key or None)
    if st.get("ready"):
        hit = _CACHE.get(key)
        if hit and hit.get("values"):
            return dict(hit["values"])
    return builtin_values()


def value(key: str, default: Any = None, bank_root: str | Path | None = None) -> Any:
    """取一个规则值：缺包、坏包、缺键都自动回退内置/默认值。"""
    vals = values(bank_root=bank_root)
    if key in vals:
        return vals[key]
    return builtin_values().get(key, default)


def db_defaults() -> dict:
    """喂给 ``db.pet_set_config`` 的字典（键名照旧，老库/老前端不用改）。"""
    vals = values()
    out = {}
    for k, db_key in _DB_KEYS.items():
        if k in vals:
            v = vals[k]
            out[db_key] = dict(v) if isinstance(v, dict) else v
    return out


def shop() -> list:
    return [dict(x) for x in (values().get("shop") or builtin_values()["shop"])]


def bonds() -> list:
    return [dict(x) for x in (values().get("bonds") or builtin_values()["bonds"])]


def apply(db) -> dict:
    """把当前规则灌进库（替代 ``pet_rules.apply_builtin``）。

    只覆盖"定义"：经济参数 / 商品价格与限购 / 羁绊条件与效果。
    运行态数据（钱包、库存流水、限购计数）一律不动 —— 与 5.8.8 的口径一致。
    """
    from .teacher.db_parts import features as F
    from .teacher.db_parts import pets as P

    ver = version()
    try:
        if db.get_flag("pet_rules_version") == ver:
            return {"ok": True, "applied": False, "version": ver}
    except Exception:  # noqa: BLE001
        pass
    vals = db_defaults()
    vals.setdefault("access_enabled", P.DEFAULTS.get("access_enabled", True))
    try:
        db.pet_set_config(vals, "builtin")
    except Exception:  # noqa: BLE001
        pass
    try:
        F.shop_set(db, shop())
    except Exception:  # noqa: BLE001
        pass
    try:
        F.bond_set(db, bonds())
    except Exception:  # noqa: BLE001
        pass
    try:
        db.set_flag("pet_rules_version", ver)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "applied": True, "version": ver}


# ---------------------------------------------------------------- 判分补丁钩子
def bankdata_patcher(bank_root: str | Path | None = None):
    """题库加载时用的规则补丁函数（包里有 ``patch_bankdata`` 就优先用它）。"""
    st = status(bank_root=bank_root)
    if st.get("engine") == "pkg":
        try:
            mod = importlib.import_module(PKG_NAME + "." + ENTRY_FILE[:-3])
            fn = getattr(mod, "patch_bankdata", None)
            if callable(fn):
                return fn
        except Exception:  # noqa: BLE001
            pass
    from . import rule_patch
    return rule_patch.patch_bankdata


def patch_bankdata(bd, bank_root: str | Path | None = None) -> None:
    """在题库翻译前打规则补丁；规则包出错就用内置那份，绝不阻断题库加载。"""
    try:
        bankdata_patcher(bank_root)(bd)
    except Exception:  # noqa: BLE001
        from . import rule_patch
        try:
            rule_patch.patch_bankdata(bd)
        except Exception:
            pass


def warm_up() -> dict:
    """启动预热：把加载与自检开销挪到开机，别落在第一道题/第一次抽奖上。"""
    try:
        return status()
    except Exception as exc:  # noqa: BLE001
        return {"present": False, "ready": False, "engine": "builtin",
                "version": "", "msg": "预热失败：%s" % exc}

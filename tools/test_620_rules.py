# -*- coding: utf-8 -*-
"""620 规则包（.rules）回归：热更生效、坏包回退、删包回退。

守七件事：
1. 题库没有 ``.rules/`` → 用内置值（`engine=builtin`，`present=False`）；
2. 装包后 → 包里的值生效（`engine=pkg`），且与内置同键；
3. 包里的值被改 → **立刻**读到新值（这就是热更的判据）；
4. 包有语法错误 → 不生效，回退内置（`mode=compile`）；
5. 自检期望值对不上 → 不生效，回退内置（`mode=expect`）；
6. 出现未知键（手滑写错键名）→ 不生效，回退内置（`mode=keys`）；
7. 删包 → 回到内置；题库加载用的补丁函数也能被包覆盖。
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import pet_rules, rule_patch, rules_pkg  # noqa: E402

RULES_INIT = '''# -*- coding: utf-8 -*-
'''


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def write_pack(bank: Path, values_src: str, meta: dict, extra: str = "") -> Path:
    d = bank / ".rules"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / "__init__.py").write_text(RULES_INIT, encoding="utf-8")
    (d / "rules.py").write_text(values_src + extra, encoding="utf-8")
    (d / ".rules.json").write_text(json.dumps(meta, ensure_ascii=False),
                                   encoding="utf-8")
    rules_pkg._CACHE.clear()
    return d


def vals_literal(**over) -> str:
    vals = rules_pkg.builtin_values()
    vals.update(over)
    return "VALUES = " + repr(vals) + "\n"


def main():
    bank = Path(tempfile.mkdtemp(prefix="xk-620-rules-"))
    ok = 0

    # ---------- 1. 无包 → 内置 ----------
    st = rules_pkg.status(force=True, bank_root=bank)
    must(not st["present"] and not st["ready"], "空题库不该有规则包：%r" % st)
    must(st["engine"] == "builtin", st)
    must(rules_pkg.value("draw_cost_stars", bank_root=bank) == pet_rules.DRAW_COST_STARS,
         "无包时应回退内置抽奖价")
    must(rules_pkg.value("draw_pity", bank_root=bank) == pet_rules.DRAW_PITY, "无包应回退内置保底")
    ok += 1

    # ---------- 2. 装包 → 包内值生效（抽奖价改 13） ----------
    write_pack(bank, vals_literal(draw_cost_stars=13),
               {"version": "r2", "selftest": {"draw_cost_stars": 13}})
    st = rules_pkg.status(force=True, bank_root=bank)
    must(st["present"] and st["ready"], "包应加载成功：%r" % st)
    must(st["engine"] == "pkg" and st["version"] == "r2", st)
    must(rules_pkg.value("draw_cost_stars", bank_root=bank) == 13, "包内值未生效")
    must(rules_pkg.value("draw_pity", bank_root=bank) == pet_rules.DRAW_PITY,
         "未覆盖的键应保持内置值")
    ok += 1

    # ---------- 3. 值被改 → 立刻读到新值（热更换数字） ----------
    write_pack(bank, vals_literal(draw_cost_stars=7, draw_pity=3),
               {"version": "r3", "selftest": {"draw_cost_stars": 7, "draw_pity": 3}})
    must(rules_pkg.value("draw_cost_stars", bank_root=bank) == 7, "热更换值未生效")
    must(rules_pkg.value("draw_pity", bank_root=bank) == 3, "热更换值未生效(pity)")
    ok += 1

    # ---------- 4. 语法错 → 回退内置 ----------
    write_pack(bank, "VALUES = { 这不是 Python }\n", {"version": "r4"})
    st = rules_pkg.status(force=True, bank_root=bank)
    must(not st["ready"] and st["mode"] == "compile", "语法错应判不通过：%r" % st)
    must(st["engine"] == "builtin", st)
    must(rules_pkg.value("draw_cost_stars", bank_root=bank) == pet_rules.DRAW_COST_STARS,
         "坏包必须回退内置值")
    ok += 1

    # ---------- 5. 自检不符 → 回退内置 ----------
    write_pack(bank, vals_literal(draw_cost_stars=99),
               {"version": "r5", "selftest": {"draw_cost_stars": 13}})
    st = rules_pkg.status(force=True, bank_root=bank)
    must(not st["ready"] and st["mode"] == "expect", "自检不符应判不通过：%r" % st)
    must(rules_pkg.value("draw_cost_stars", bank_root=bank) == pet_rules.DRAW_COST_STARS,
         "自检失败必须回退内置值")
    ok += 1

    # ---------- 6. 未知键 → 回退内置 ----------
    write_pack(bank, vals_literal(draw_cost_stars=5) + "VALUES['draw_cost_starz'] = 9\n",
               {"version": "r6"})
    st = rules_pkg.status(force=True, bank_root=bank)
    must(not st["ready"] and st["mode"] == "keys", "未知键应判不通过：%r" % st)
    must(any("draw_cost_starz" in str(r.get("key")) for r in st["selftest"]),
         "未知键要指出来：%r" % st["selftest"])
    ok += 1

    # ---------- 7. 删包 → 内置；补丁钩子可被包覆盖 ----------
    shutil.rmtree(bank / ".rules")
    rules_pkg._CACHE.clear()
    st = rules_pkg.status(force=True, bank_root=bank)
    must(not st["present"], "删包后应回到内置：%r" % st)
    must(rules_pkg.bankdata_patcher(bank_root=bank) is rule_patch.patch_bankdata,
         "无包时补丁钩子应是内置 rule_patch")

    hook_src = "VALUES = " + repr(rules_pkg.builtin_values()) + "\n" + (
        "def patch_bankdata(bd):\n"
        "    bd.__dict__['xk_marker'] = 'pack'\n")
    write_pack(bank, hook_src, {"version": "r7",
                                "selftest": {"draw_cost_stars":
                                             pet_rules.DRAW_COST_STARS}})
    st = rules_pkg.status(force=True, bank_root=bank)
    must(st["ready"], "带补丁钩子的包应加载成功：%r" % st)

    class _BD:
        pass

    bd = _BD()
    rules_pkg.patch_bankdata(bd, bank_root=bank)
    must(getattr(bd, "xk_marker", "") == "pack", "包里的 patch_bankdata 未被调用")
    ok += 1

    # 坏包的补丁不能让题库加载炸掉：钩子抛异常时静默退回内置
    write_pack(bank, "VALUES = {}\n" + "def patch_bankdata(bd):\n    raise RuntimeError('x')\n",
               {"version": "r8", "selftest": {}})
    st = rules_pkg.status(force=True, bank_root=bank)
    bd2 = _BD()
    try:
        rules_pkg.patch_bankdata(bd2)
    except Exception as exc:  # noqa: BLE001
        raise AssertionError("补丁钩子抛异常不该冒到题库加载：%s" % exc)

    print("620 规则包回归：%d/7 组通过" % ok)
    print("  · 无包回退 / 装包生效 / 换值热更 / 语法错回退 / 自检回退 / 未知键回退 / 删包与钩子")
    return 0


if __name__ == "__main__":
    sys.exit(main())

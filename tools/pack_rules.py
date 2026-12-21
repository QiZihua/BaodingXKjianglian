# -*- coding: utf-8 -*-
"""620 规则包安装/卸载工具：把内置规则落成 ``<题库>/.rules/``（或撤掉）。

为什么要有这个工具
------------------
规则包是**本地数据**（不进 git，随题库走），但它的初始内容必须与内置那份一致，
否则一装完就"规则漂移"。所以包由 ``src/pet_rules.py``（唯一真源）**生成**，
不手抄一份数字。

两种用法：
    # 生成/刷新（装完就有包，之后老师直接改 .rules/rules.py 里的数字即可热更）
    .venv\\Scripts\\python.exe tools\\pack_rules.py --install

    # 卸掉，验证"删包自动回退内置"
    .venv\\Scripts\\python.exe tools\\pack_rules.py --remove

    # 看当前包与生效值
    .venv\\Scripts\\python.exe tools\\pack_rules.py --show

``--install`` 会把 ``.rules.json`` 的 version 递增（r1 → r2 …），内容指纹随之变化，
学生端下次开机就会重拉 —— 不需要另做版本协商。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pprint
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RULES_DIR = ".rules"
META_FILE = ".rules.json"

_INIT_PY = '''# -*- coding: utf-8 -*-
"""规则包（620）：由 tools/pack_rules.py 生成，可随内容包热更新。

边界（详见 docs/620-内核与壳拆分及规则热更方案.md）：
    · 只有数据与纯函数，不碰文件系统 / Office COM / 网络 / 数据库；
    · rues.py 的 VALUES 覆盖内置值，缺键自动回退内置；
    · 改完记得升 .rules.json 的 version（内容指纹会跟着变）。
"""
'''

_RULES_PY = '''# -*- coding: utf-8 -*-
"""规则值（620 规则包）。改数字改这里，升 .rules.json 的 version 即热更。

★ 这里由 tools/pack_rules.py 从 src/pet_rules.py 生成，初始值与内置一致；
  之后老师可以直接改下面的数字 —— 教师端重载题库/重启内核即生效，
  学生端下次开机自动拉取（内容指纹变化）。
"""

VALUES = {values}
'''


def _bank_dir(explicit: str = "") -> Path:
    """当前题库目录：命令行优先，否则取 config.current_bank()。"""
    if explicit:
        return Path(explicit)
    from src import config
    d = config.current_bank()
    if not d:
        raise SystemExit("找不到当前题库（先用教师端点「题库与判分」选一套）")
    return Path(d)


def _dump_values() -> str:
    """把内置规则值渲染成稳定的 Python 字面量（键序固定，便于 diff）。"""
    from src.rules_pkg import builtin_values
    vals = builtin_values()
    text = pprint.pformat(vals, width=88, sort_dicts=False)
    # 每一层再缩进 4 格，贴合 `VALUES = {...}` 的写法
    return "\n".join(("    " + ln) if i else ln for i, ln in enumerate(text.splitlines()))


def _selftest(vals: dict) -> dict:
    """抽三个"改错了会立刻发现"的键做自检期望值。"""
    keys = ("draw_cost_stars", "draw_pity", "egg_limit_seconds")
    return {k: vals[k] for k in keys if k in vals}


def install(bank_dir: Path) -> dict:
    from src.rules_pkg import builtin_values

    d = bank_dir / RULES_DIR
    d.mkdir(parents=True, exist_ok=True)
    vals = builtin_values()

    meta_path = d / META_FILE
    old_ver = ""
    try:
        old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        old_ver = str(old_meta.get("version") or "")
    except Exception:  # noqa: BLE001
        old_meta = {}
    n = 1
    if old_ver.startswith("r") and old_ver[1:].isdigit():
        n = int(old_ver[1:]) + 1

    (d / "__init__.py").write_text(_INIT_PY, encoding="utf-8", newline="")
    (d / "rules.py").write_text(_RULES_PY.format(values=_dump_values()),
                               encoding="utf-8", newline="")

    files = sorted(p for p in d.rglob("*.py"))
    sha = hashlib.sha256()
    for p in files:
        sha.update(p.relative_to(d).as_posix().encode("utf-8"))
        sha.update(p.read_bytes())
    meta = {
        "version": "r%d" % n,
        "at": int(time.time()),
        "files": len(files),
        "sha256": sha.hexdigest(),
        "selftest": _selftest(vals),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8", newline="")
    return {"dir": str(d), **meta}


def remove(bank_dir: Path) -> dict:
    import shutil
    d = bank_dir / RULES_DIR
    if not d.exists():
        return {"removed": False, "dir": str(d), "msg": "本来就没有规则包"}
    shutil.rmtree(d)
    return {"removed": True, "dir": str(d)}


def show(bank_dir: Path) -> int:
    from src import rules_pkg
    st = rules_pkg.status(force=True, bank_root=bank_dir)
    print("题库：%s" % bank_dir)
    print("规则包：%s" % ("有" if st.get("present") else "无（用内置）"))
    for k in ("present", "ready", "engine", "version", "files", "mode", "msg"):
        print("  %-8s %s" % (k, st.get(k)))
    if st.get("selftest"):
        bad = [r for r in st["selftest"] if not r.get("ok")]
        print("  自检：%d 项，失败 %d 项" % (len(st["selftest"]), len(bad)))
        for r in bad:
            print("    - %s：%s" % (r.get("key"), r.get("msg")))
    vals = rules_pkg.values(bank_root=bank_dir)
    print("  生效值（抽样）：draw_cost_stars=%s  draw_pity=%s  egg_limit_seconds=%s"
          % (vals.get("draw_cost_stars"), vals.get("draw_pity"),
             vals.get("egg_limit_seconds")))
    return 0 if (not st.get("present") or st.get("ready")) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="620 规则包安装/卸载/查看")
    ap.add_argument("--install", action="store_true", help="生成或刷新规则包")
    ap.add_argument("--remove", action="store_true", help="删除规则包（验证回退内置）")
    ap.add_argument("--show", action="store_true", help="显示规则包状态与生效值")
    ap.add_argument("--bank", default="", help="指定题库目录（默认取当前题库）")
    args = ap.parse_args(argv)

    bank = _bank_dir(args.bank)
    if args.install:
        r = install(bank)
        print("已安装规则包：%s" % r["dir"])
        print("  version=%s files=%s sha256=%s" % (r["version"], r["files"],
                                                   r["sha256"][:16]))
        return show(bank)
    if args.remove:
        r = remove(bank)
        print(("已删除：" if r["removed"] else "无需删除：") + r["dir"])
        return show(bank)
    return show(bank)


if __name__ == "__main__":
    sys.exit(main())

"""题库运行态体检：走真实加载链路（mdbload → BankData → rule_patch → _group_steps），
按**判分实际口径**统计每题的满分，与题面声明分值对照。

为什么要单独一个脚本、而不是直接 sum(rule_pnt)：
1. 项目有内存补丁 `src/rule_patch.py`（0502023/026/11042/11047/011/0610001/0612001），
   会改分值、删过时断言、补漏掉的考点——只看磁盘数据会把已修好的题误报成缺陷。
2. 判分口径是「同一执行步内按 rule_oper='OR' 切组、组内取 max、其余相加」
   （`src/bank.py::_group_steps`）。直接 sum(rule_pnt) 会把「插入文本框」这类
   一条考点两条断言的题算成 11 分，误报「超过满分」。

用法：
  .venv\\Scripts\\python.exe tools\\audit_bank_runtime.py        # 只报不一致
  .venv\\Scripts\\python.exe tools\\audit_bank_runtime.py -v     # 逐题
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
sys.path.insert(0, str(ROOT))

from src import bank  # noqa: E402


def main() -> int:
    verbose = "-v" in sys.argv
    ok, msg = bank.load_bank(BANK)
    if not ok:
        print(f"题库加载失败：{msg}")
        return 1

    rows = []
    for q in bank.all_questions():
        if not q.get("steps"):
            continue
        total = round(sum(float(s.get("score") or 0) for s in q["steps"]), 2)
        rows.append((q["code"], q["type"], float(q.get("pnt") or 0), total, len(q["steps"])))

    print(f"操作题 {len(rows)} 题（补丁后、按判分口径）")
    bad = [r for r in rows if abs(r[2] - r[3]) > 1e-6]
    print(f"满分与题面声明不一致：{len(bad)} 题")
    for code, subj, decl, total, n in bad:
        print(f"  {code} [{subj}] 声明 {decl:g} / 判分满分 {total:g} / 执行步 {n}")

    if verbose:
        print(f"\n{'题号':<12}{'科目':<7}{'声明':>5}{'满分':>6}{'步数':>5}")
        for code, subj, decl, total, n in rows:
            print(f"{code:<12}{subj:<7}{decl:>5g}{total:>6g}{n:>5}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

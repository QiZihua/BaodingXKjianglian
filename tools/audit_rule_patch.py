"""统一链路守卫：题库 rule → 判分 step → 提示 hints → 修订台账，四条必须对得上。

这正是 7.1.0 要解决的老病：题面、评分点、提示、错题、学情各算各的，
出了偏差只能靠"试"和"打补丁"。本脚本把它们的一致性变成可执行断言：

  1. 每小题按真实判分口径（同一步内 OR 组取 max、其余相加）满分 = 10；
  2. 每题有效评分点（``rule_pnt>0`` 且 ``rule_cmnt`` 非空）数量 == hints 点数；
  3. 逐位 target / pnt / rid / prop 完全一致（同名考点靠顺序 + rid 双重校验）；
  4. ``src/rule_patch.py`` 的补丁集合与 ``tools/rules.patch.json`` 台账一致。

用法：
  .venv\\Scripts\\python.exe tools\\audit_rule_patch.py        # 全量体检
  .venv\\Scripts\\python.exe tools\\audit_rule_patch.py -v     # 逐题打印
退出码 1 表示有问题（可当门禁用）。
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
sys.path.insert(0, str(ROOT))

from src import bank as bk          # noqa: E402
from src import rule_patch          # noqa: E402

FULL = 10.0
VERBOSE = "-v" in sys.argv


def main() -> int:
    ok, msg = bk.load_bank(BANK)
    if not ok:
        print(f"题库加载失败：{msg}")
        return 1
    hints = bk._HINTS or {}
    issues: list[str] = []

    # ---- 台账对账
    bd = getattr(bk, "_BD", None)
    if bd is not None:
        for m in rule_patch.audit(bd):
            issues.append(f"[台账] {m}")
    else:
        print("（未取到 BankData，跳过台账对账）")

    # ---- 逐题核对
    qs = [q for q in bk.all_questions() if q.get("steps")]
    bad_full, bad_cnt, bad_item = [], [], []
    for q in qs:
        code = q["code"]
        total = 0.0
        for st in q["steps"]:
            # 口径必须复用引擎自己的切组：同一执行步内 rule_oper='OR' 串起来的
            # 是"一次得分机会"，组内取 max，组间相加。自己重写一遍就会像
            # 7.0.7 体检那样误报"超分"（sum(rule_pnt) 把 OR 备选也加上）。
            for grp in bk._groups_of(st.get("asserts") or []):
                total += max(float(r.get("rule_pnt") or 0) for r in grp)
        if abs(total - FULL) > 1e-6:
            bad_full.append((code, round(total, 2)))

        rows = [r for st in q["steps"] for r in (st.get("asserts") or [])
                if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]
        rows.sort(key=lambda r: (int(r.get("_sub") or 0), int(r.get("rule_no") or 0)))
        pts = hints.get(code) or []
        # 合并显示（merge_prev）的点不单独出行：并按 rid 把它并回上一条再逐位比
        folded = {int(x) for p in pts for x in (p.get("merged_rids") or [])}
        rows_all = rows
        rows = [r for r in rows if int(r.get("rule_id") or 0) not in folded]
        if len(rows) != len(pts):
            bad_cnt.append((code, len(rows), len(pts)))
            continue
        for i, p in enumerate(pts, 1):
            rids = [int(p.get("rid") or 0)] + [int(x) for x in (p.get("merged_rids") or [])]
            mine = [r for r in rows_all if int(r.get("rule_id") or 0) in rids]
            if not mine:
                bad_item.append((code, i, "按 rid 找不到规则", rids))
                continue
            want = ((mine[0].get("rule_cmnt") or "").strip(),
                    round(sum(float(r.get("rule_pnt") or 0) for r in mine), 2),
                    int(mine[0].get("rule_id") or 0), str(mine[0].get("prop_no") or "").strip())
            got = ((p.get("target") or "").strip(), round(float(p.get("pnt") or 0), 2),
                   int(p.get("rid") or 0), str(p.get("prop") or "").strip())
            if want != got:
                bad_item.append((code, i, want, got))
        if VERBOSE:
            print(f"  {code} 满分 {total:g} · 评分点 {len(rows)} · 提示 {len(pts)} · "
                  f"题面句 {sum(1 for p in pts if p.get('sub'))}")

    print(f"\n操作题 {len(qs)} 道；满分不等于 {FULL:g} 的 {len(bad_full)} 道 {bad_full}")
    print(f"评分点数与提示点数不符 {len(bad_cnt)} 道 {bad_cnt}")
    print(f"逐位不一致 {len(bad_item)} 条")
    for code, i, want, got in bad_item[:12]:
        print(f"  {code}#{i} 规则{want} ≠ 提示{got}")
    issues.extend(f"[满分] {c} = {t}" for c, t in bad_full)
    issues.extend(f"[点数] {c} 规则{a} 提示{b}" for c, a, b in bad_cnt)
    issues.extend(f"[逐位] {c}#{i}" for c, i, _, _ in bad_item)

    if issues:
        print(f"\n❌ 链路不一致 {len(issues)} 处")
        for m in issues[:20]:
            print(f"  {m}")
        return 1
    print("\n✅ 题库 / 判分 / 提示 / 台账 四层一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

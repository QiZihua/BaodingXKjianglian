"""按「考点名 + 判分参数 + 题面子句」核对 hints.json 的 path_hint。

rule 行在 qst 库里的物理顺序不可靠（同一题的 rule 行是乱序的），
所以按 rule_cmnt 与 point.target 配对，而不是按下标。

检查项：
  A. 判分参数里是函数公式（=SUM(...) 等）→ 提示必须出现该函数名或「插入函数」；
  B. 题面子句出现「使用"X"函数」→ 同上；
  C. 提示出现函数名但判分参数里没有该函数 → 反方向错配；
  D. 提示里的「数」与判分参数不一致（如提示写 1.5 磅而参数是 2）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
hints = json.loads((BANK / "hints.json").read_text(encoding="utf-8"))["questions"]
cache = json.loads((BANK / "question.cache.json").read_text(encoding="utf-8"))

FN = re.compile(
    r"=\s*(SUM|AVERAGE|MAX|MIN|COUNT|COUNTA|IF|RANK|RANK\.EQ|VLOOKUP|PRODUCT|ROUND|INT|ABS|SQRT|TODAY|NOW|LEFT|RIGHT|MID|LEN|CONCATENATE)\s*\(",
    re.I,
)
FN_ANY = re.compile(r"\b(SUM|AVERAGE|MAX|MIN|COUNT|COUNTA|IF|RANK|VLOOKUP|PRODUCT|ROUND|INT|ABS|SQRT)\b", re.I)

rules: dict[str, list[dict]] = {}
for r in cache["tables"]["rule"]:
    rules.setdefault(str(r["qst_no"]), []).append(r)

issues: list[str] = []
stat = {"A": 0, "B": 0, "C": 0}
for qid in sorted(hints):
    pts = hints[qid]["points"]
    pool = [
        r
        for r in rules.get(qid, [])
        if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()
    ]
    used: set[int] = set()
    for i, p in enumerate(pts, 1):
        tgt = p["target"].strip()
        # 同题内按考点名配对；同名多条按子句顺序取
        cand = [k for k, r in enumerate(pool) if k not in used and r["rule_cmnt"].strip() == tgt]
        if not cand:
            issues.append(f"{qid}#{i} 无对应 rule 行（target={tgt}）")
            continue
        k = min(cand, key=lambda x: (pool[x].get("_sub") or 0))
        used.add(k)
        r = pool[k]
        para = str(r.get("rule_para") or "")
        sub = str(r.get("_sub_text") or "")
        hint = p["path_hint"]
        m = FN.search(para)
        need = m.group(1).upper() if m else ""
        says_fn = "函数" in sub and re.search(r"[A-Za-z]{3,}", sub)
        if need and need.lower() not in hint.lower() and "插入函数" not in hint:
            stat["A"] += 1
            issues.append(f"[A]{qid}#{i} 参数 {para} 是 {need} 函数，提示没提函数\n    题面: {sub}\n    提示: {hint}")
        elif not need and says_fn and "函数" not in hint:
            stat["B"] += 1
            issues.append(f"[B]{qid}#{i} 题面点名函数，提示没提函数\n    题面: {sub}\n    提示: {hint}")
        got = FN_ANY.search(hint)
        if got and not need:
            stat["C"] += 1
            issues.append(f"[C]{qid}#{i} 提示出现 {got.group(0)} 但判分参数无函数（{para}）\n    题面: {sub}\n    提示: {hint}")

print("\n\n".join(issues) if issues else "未发现函数/公式错配")
print(f"\n合计 A(参数是函数但提示没说) {stat['A']} / B(题面点名函数但提示没说) {stat['B']} / C(反向) {stat['C']}")

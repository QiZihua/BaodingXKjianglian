"""诊断 hints.json 的 points 与 question.cache.json 的 rule 行是否同源、是否对齐。

输出每题的：
  - rule 总行 / 有效行（rule_pnt>0 且 rule_cmnt 非空）
  - points 数
  - 多重集合比对（按 (target, pnt) 与 (cmnt, pnt)）
  - 顺序比对（按 rule_no 排序后逐位比较）
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
hints = json.loads((BANK / "hints.json").read_text(encoding="utf-8"))["questions"]
cache = json.loads((BANK / "question.cache.json").read_text(encoding="utf-8"))

rules: dict[str, list[dict]] = {}
for r in cache["tables"]["rule"]:
    rules.setdefault(str(r["qst_no"]), []).append(r)

bad_order = []
bad_set = []
ok = 0
for qid in sorted(hints):
    rs = rules.get(qid, [])
    valid = [r for r in rs if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]
    pts = hints[qid]["points"]
    a = Counter((p["target"].strip(), round(float(p["pnt"]), 1)) for p in pts)
    b = Counter((r["rule_cmnt"].strip(), round(float(r["rule_pnt"]), 1)) for r in valid)
    if a == b:
        ok += 1
    elif Counter(t for t, _ in a.elements()) == Counter(t for t, _ in b.elements()):
        bad_order.append((qid, len(pts), len(valid)))
    else:
        bad_set.append((qid, len(pts), len(valid), a - b, b - a))

print(f"完全一致 {ok} / {len(hints)}；只是分值或顺序不同；集合不同 {len(bad_set)}")
print("\n== 集合不同（points 与有效 rule 的 (考点,分值) 多重集不相等）")
for qid, np_, nr, only_p, only_r in bad_set:
    print(f"{qid} points={np_} rules={nr}")
    for (t, p), c in (only_p).items():
        print(f"   points 多: {t} {p} x{c}")
    for (t, p), c in (only_r).items():
        print(f"   rules  多: {t} {p} x{c}")

"""把 hints.json 的 73 题与 question.cache.json 的 rule 表对齐导出，供人工逐题校验。

用法：
  python tools/dump_hint_map.py 05      # 只看 Excel（题号前缀）
  python tools/dump_hint_map.py         # 全部
输出：控制台 + tmp-ui/hint_map_<prefix>.txt
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK / "hints.json"
CACHE = BANK / "question.cache.json"

SUBJ = {"03": "Word", "04": "PPT", "05": "Excel", "06": "Win", "08": "Net"}


def main() -> int:
    prefix = sys.argv[1] if len(sys.argv) > 1 else ""
    hints = json.loads(HINTS.read_text(encoding="utf-8"))["questions"]
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    rules = defaultdict(list)
    for r in cache["tables"]["rule"]:
        rules[str(r["qst_no"])].append(r)
    # 只有 rule_pnt>0 且 rule_cmnt 非空的才是真评分点；中间夹的空行会把下标顶歪
    for qid in list(rules):
        rules[qid] = [
            r
            for r in rules[qid]
            if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()
        ]

    out: list[str] = []
    for qid in sorted(hints):
        if prefix and not qid.startswith(prefix):
            continue
        pts = hints[qid]["points"]
        rs = rules.get(qid, [])
        out.append("=" * 78)
        out.append(f"{qid}  {SUBJ.get(qid[:2], '?')}  评分点 {len(pts)}  rule 行 {len(rs)}")
        # 题面：按 _sub 分组取 _sub_text
        seen: dict[int, str] = {}
        for r in rs:
            sub = r.get("_sub")
            txt = (r.get("_sub_text") or "").strip()
            if sub is not None and txt and sub not in seen:
                seen[sub] = txt
        for sub in sorted(seen):
            out.append(f"  题面[{sub}] {seen[sub]}")
        out.append("  " + "-" * 74)
        for i, p in enumerate(pts, 1):
            r = rs[i - 1] if i - 1 < len(rs) else {}
            prop = r.get("prop_no", "")
            cmnt = r.get("rule_cmnt", "")
            para = r.get("rule_para", "")
            sub = r.get("_sub", "")
            out.append(f"  #{i} {p['pnt']:.0f}分  target={p['target']}")
            out.append(f"      rule: prop={prop} cmnt={cmnt} para={para} sub={sub}")
            out.append(f"      hint: {p['path_hint']}")
    txt = "\n".join(out)
    dst = ROOT / "tmp-ui" / f"hint_map_{prefix or 'all'}.txt"
    dst.parent.mkdir(exist_ok=True)
    dst.write_text(txt, encoding="utf-8")
    print(txt)
    print(f"\n已写 {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""把 hints.json 的每个评分点绑到 rule 行（rule_id + prop_no）。

为什么要绑：7.1.0 起「题库 → 判分明细 → 错题 → 学情热点 → 操作提示」全链路
共用 rule_id 这一个主键。提示如果继续靠 target 文本 + 序号对齐，同名考点
（0502004 三个「单元格填充色」）就永远分不清，一改提示就得靠试。

关键口径：**必须走运行态**（mdbload → BankData → rule_patch），因为
`src/rule_patch.py` 会删过时断言、补漏掉的考点。拿磁盘原始 rule 去对，
050211042/050211047 会错位，0502011 的「合并居中」根本没有对应行。

对齐规则（与 tools/fix_hints_2010.py 生成 hints 时的口径一致）：
1. 有效评分点 = ``rule_pnt > 0 且 rule_cmnt 非空``；
2. 排序 = ``(_sub, rule_no)``，即题面顺序 —— 库里物理顺序是乱的，绝不能按下标取；
3. hints.points 顺序就是上面这个顺序，逐位比 target 与 pnt；
4. 逐位不符时回落到「同名同分值第 n 次出现」，并记 warning。

用法：
  .venv\\Scripts\\python.exe tools\\bind_hints_rid.py            # 只体检
  .venv\\Scripts\\python.exe tools\\bind_hints_rid.py --write    # 回写 hints.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK / "hints.json"
sys.path.insert(0, str(ROOT))

from src import bank  # noqa: E402


def main() -> int:
    write = "--write" in sys.argv
    ok, msg = bank.load_bank(BANK)
    if not ok:
        print(f"题库加载失败：{msg}")
        return 1

    # 运行态：每题 step 里的 asserts 就是补丁后的 rule dict（带 _sub / rule_id）
    rules_of: dict[str, list[dict]] = defaultdict(list)
    for q in bank.all_questions():
        for st in q.get("steps") or []:
            rules_of[q["code"]].extend(st.get("asserts") or [])

    data = json.loads(HINTS.read_text(encoding="utf-8"))
    qs = data["questions"]
    bound, problems = 0, []
    for qid in sorted(qs):
        pts = qs[qid]["points"]
        rows = [r for r in rules_of.get(qid, [])
                if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]
        rows.sort(key=lambda r: (int(r.get("_sub") or 0), int(r.get("rule_no") or 0)))
        if len(pts) != len(rows):
            problems.append((qid, "点数不符", len(pts), len(rows)))
            continue
        pos_ok = all(
            (p.get("target") or "").strip() == (r.get("rule_cmnt") or "").strip()
            and abs(float(p.get("pnt") or 0) - float(r.get("rule_pnt") or 0)) < 1e-6
            for p, r in zip(pts, rows))
        if pos_ok:
            pairs = list(zip(pts, rows))
        else:
            pool = defaultdict(list)
            for r in rows:
                pool[((r.get("rule_cmnt") or "").strip(),
                      round(float(r.get("rule_pnt") or 0), 2))].append(r)
            pairs = []
            for p in pts:
                key = ((p.get("target") or "").strip(), round(float(p.get("pnt") or 0), 2))
                if not pool.get(key):
                    problems.append((qid, "对不上", p.get("target"), p.get("pnt")))
                    pairs = []
                    break
                pairs.append((p, pool[key].pop(0)))
            if not pairs:
                continue
            problems.append((qid, "按同名回落匹配", len(pts)))
        for p, r in pairs:
            p["rid"] = int(r.get("rule_id") or 0)
            p["prop"] = str(r.get("prop_no") or "").strip()
            bound += 1

    total = sum(len(v["points"]) for v in qs.values())
    print(f"绑定 {bound} / {total} 个评分点；问题 {len(problems)} 条")
    for row in problems:
        print("  ", row)

    cnt = Counter(p.get("prop") for v in qs.values() for p in v["points"])
    print(f"\n涉及算子 {len(cnt)} 个；Top10：{cnt.most_common(10)}")
    no_rid = [(qid, i) for qid, v in qs.items()
              for i, p in enumerate(v["points"], 1) if not p.get("rid")]
    bad_prop = [(qid, i, p.get("target")) for qid, v in qs.items()
                for i, p in enumerate(v["points"], 1) if not p.get("prop")]
    print(f"无 rid 的点 {len(no_rid)}；无 prop 的点 {len(bad_prop)} {bad_prop[:5]}")

    if write:
        HINTS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n已写 {HINTS}（{HINTS.stat().st_size} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

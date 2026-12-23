"""把 hints_review.json 的人工结论从「题号#第几点」迁到「题号#考点名#同名第n次」。

为什么迁：`#第几点` 是下标，只要 hints 结构一动（7.1.0 给 0502011 补了
官方漏掉的「合并居中」），后面所有结论就整体错一位 —— 7.1.0 预演里
「单元格字体」被填成了「字号框填 16」就是这么来的。按考点名 + 同名序号
定位，插点/调序都不会错位。

用法：
  .venv\\Scripts\\python.exe tools/migrate_review_key.py           # 预演
  .venv\\Scripts\\python.exe tools/migrate_review_key.py --write
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
OLD_HINTS = TOOLS / "hints_7.0.7_backup.json"   # 迁移基准：7.0.7 时的 hints 结构
REVIEW = TOOLS / "hints_review.json"


def main() -> int:
    write = "--write" in sys.argv
    hints = json.loads(OLD_HINTS.read_text(encoding="utf-8"))["questions"]
    data = json.loads(REVIEW.read_text(encoding="utf-8"))
    bp: dict[str, str] = data.get("by_point") or {}

    out: dict[str, str] = {}
    lost: list[str] = []
    for key, txt in bp.items():
        qid, _, idx = key.partition("#")
        pts = (hints.get(qid) or {}).get("points") or []
        try:
            i = int(idx)
        except ValueError:
            lost.append(key)
            continue
        if not (1 <= i <= len(pts)):
            lost.append(key)
            continue
        tgt = (pts[i - 1].get("target") or "").strip()
        nth = sum(1 for p in pts[:i] if (p.get("target") or "").strip() == tgt)
        out[f"{qid}#{tgt}#{nth}"] = txt

    print(f"迁移 {len(out)} / {len(bp)} 条；无法定位 {len(lost)} 条 {lost}")
    dup = Counter(k for k in out)
    clash = [k for k, n in dup.items() if n > 1]
    print(f"重名冲突 {len(clash)}：{clash[:5]}")

    if write:
        data["_comment"] = (
            "人工逐条校验结论。key = <题号>#<考点名>#<同名第n次>（7.1.0 起；"
            "旧格式 <题号>#<第几点> 已废弃——下标会随结构变化整体错位）。"
        )
        data["by_point"] = out
        REVIEW.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                          encoding="utf-8")
        print(f"已写 {REVIEW}")
    else:
        print("预演模式，未写（加 --write）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

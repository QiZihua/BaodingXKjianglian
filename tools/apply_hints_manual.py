# -*- coding: utf-8 -*-
"""把 `tools/hints_manual.json` 里的人手改动重新盖回 hints.json。

什么时候要跑：`tools/fix_hints_2010.py` 会按规则整体重写 hints.json（术语表复算），
重写完人手改过的措辞会被冲掉。**先跑本脚本再收工**，或者每次重写后跑一遍。
顺序固定：题库规则 → fix_hints_2010 重算 → bind_hints_rid --write → 本脚本。

用法：
  .venv\\Scripts\\python.exe tools\\apply_hints_manual.py          # 只报差异
  .venv\\Scripts\\python.exe tools\\apply_hints_manual.py --write  # 写回
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK / "hints.json"
MANUAL = ROOT / "tools" / "hints_manual.json"
FIELDS = (("path_hint", "path_hint"), ("target", "target"), ("sub", "sub"))


def main() -> int:
    write = "--write" in sys.argv
    if not MANUAL.exists():
        print("没有 tools/hints_manual.json，人手改动为 0，无需回盖")
        return 0
    manual = json.loads(MANUAL.read_text(encoding="utf-8"))
    items = manual.get("items") or {}
    data = json.loads(HINTS.read_text(encoding="utf-8"))
    qs = data.get("questions") or {}

    todo, missing = [], []
    for key, rec in sorted(items.items()):
        code, _, idx = key.partition("#")
        block = qs.get(code)
        i = int(idx or 0)
        if not block or not (1 <= i <= len(block.get("points") or [])):
            missing.append(key)
            continue
        p = block["points"][i - 1]
        for fld, fkey in FIELDS:
            if fld in rec and str(p.get(fkey) or "").strip() != str(rec[fld] or "").strip():
                todo.append((key, fkey, str(p.get(fkey) or ""), rec[fld]))

    print(f"人手改动 {len(items)} 条；需要回盖 {len(todo)} 处；对不上题号 {len(missing)} 条")
    for key, fld, old, new in todo:
        print(f"  {key} {fld}\n    现在: {old[:80]}\n    应为: {new[:80]}")
    if missing:
        print("  对不上（题号/序号变了，请人工确认）:", missing)

    if write and todo:
        for key, rec in items.items():
            code, _, idx = key.partition("#")
            i = int(idx or 0)
            block = qs.get(code) or {}
            pts = block.get("points") or []
            if not (1 <= i <= len(pts)):
                continue
            for fld, fkey in FIELDS:
                if fld in rec:
                    pts[i - 1][fkey] = rec[fld]
        tmp = HINTS.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(HINTS)
        print(f"已写 {HINTS}")
    elif todo:
        print("（只体检，没有写；加 --write 才落盘）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

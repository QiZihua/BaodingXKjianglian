# -*- coding: utf-8 -*-
"""把「插入文本框」那 5 个被合并掉的评分点，按 rid 原位补回 hints.json。

背景（7.2.0，详见 docs/项目记忆.md）：0407001 / 0414001 / 0417001 / 0421001 /
0430001 各有一处官方 bug —— 同一个文本框被写成两条 ``Ppt-选定对象`` 断言
（``prop 27041``、``rule_para`` 以 ``17//`` 开头），一条带文字约束、一条空，
两条都计分，规则合计 11~12 而小题满分 10。

7.2.0 曾用「把空文字那条 ``rule_pnt`` 置 0」去重，这是**错的**：``rule_pnt == 0``
在本系统里是选定器，会自成一步并接管其后的断言，学生端步骤列表被改坏（金标
``golden_grade.py`` 当场报 ``.steps got=5 want=4``）。去重已撤销，`rule_patch`
不再注册该补丁，于是提示侧要把这 5 个点补回来，否则 ``audit_rule_patch.py``
报「评分点数与提示点数不符」。

措辞不新造：``path_hint`` / ``sub`` 一律沿用同题同 prop 已有点的原文。

用法：
  .venv\\Scripts\\python.exe tools\\restore_dup_hints.py          # 空跑看会补什么
  .venv\\Scripts\\python.exe tools\\restore_dup_hints.py --write  # 落盘
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import bank as bk  # noqa: E402

BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK / "hints.json"
CODES = ["0407001", "0414001", "0417001", "0421001", "0430001"]


def main(write: bool) -> int:
    ok, msg = bk.load_bank(BANK)
    if not ok:
        print("题库加载失败", msg)
        return 1
    doc = json.loads(HINTS.read_text(encoding="utf-8"))
    qs = doc["questions"]
    total_added = 0
    for code in CODES:
        q = [x for x in bk.all_questions() if x["code"] == code][0]
        rows = [r for st in q["steps"] for r in (st.get("asserts") or [])
                if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]
        rows.sort(key=lambda r: (int(r.get("_sub") or 0), int(r.get("rule_no") or 0)))
        pts = (qs.get(code) or {}).get("points") or []
        have = {int(p.get("rid") or 0) for p in pts}
        if len(rows) == len(pts):
            print(f"  OK   {code} 已对齐（{len(pts)} 条），不动")
            continue
        new_pts = []
        for r in rows:
            rid = int(r.get("rule_id") or 0)
            if rid in have:
                new_pts.append(next(p for p in pts if int(p.get("rid") or 0) == rid))
                continue
            prop = int(r.get("prop_no") or 0)
            twin = next((p for p in pts if int(p.get("prop") or 0) == prop), None) or (pts[0] if pts else {})
            item = {
                "target": (r.get("rule_cmnt") or "").strip(),
                "pnt": float(r.get("rule_pnt") or 0),
                "path_hint": twin.get("path_hint") or "插入 → 文本 → 文本框 → 横排文本框 → 绘制",
                "sub": twin.get("sub") or "",
                "rid": rid,
                "prop": str(prop),
            }
            new_pts.append(item)
            total_added += 1
            print(f"  +    {code} 补 rid={rid} pnt={item['pnt']} target={item['target']}"
                  f"（沿用 rid={twin.get('rid')} 的路径）")
        if len(new_pts) != len(rows):
            print(f"  !!   {code} 补后 {len(new_pts)} 条，规则 {len(rows)} 条，仍未对齐")
        qs[code]["points"] = new_pts
    if write and total_added:
        HINTS.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"写入 hints.json，共补 {total_added} 条")
    else:
        print(f"[dry-run] 将补 {total_added} 条；加 --write 落盘")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--write" in sys.argv))

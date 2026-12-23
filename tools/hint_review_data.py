# -*- coding: utf-8 -*-
"""「操作提示」校对数据的唯一来源（运行态，含 rule_patch）。

为什么不再读 question.cache.json 的磁盘 rule 表：
``src/rule_patch.py`` 会删掉重复 / 过时的断言、补题库缺掉的考点
（0502011 的「合并居中」是补丁规则 ``rule_id=-101``，磁盘表里根本没有这一行）。
拿磁盘原始表去对，0502011 / 050211042 / 050211047 三题会凭空"点数不一致"——
这是 7.1.0 那版核对表报出的假警报，本模块走 ``bank.load_bank`` 后同一口径。

输出：
  questions[]  {code, subj, name, stem, desc, pnt, file, pts[]}
  pts[]        {i, target, pnt, path, sub, rid, prop, cmnt, para, flags[], bound}
用法：
  .venv\\Scripts\\python.exe tools\\hint_review_data.py [--json out.json]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
MANUAL = ROOT / "tools" / "hints_manual.json"

sys.path.insert(0, str(ROOT))

SUBJ = {"word": "Word", "excel": "Excel", "ppt": "PPT", "win": "Windows",
        "net": "因特网", "single": "单选", "judge": "判断"}

# 与 tools/audit_hint_paths.py 同一套体检口径（改一处要同步另一处）
GROUP_WORDS = ("字体组", "段落组", "文本组", "对齐方式组", "合并组", "边框组",
               "幻灯片组", "动画组", "链接组", "图像组", "插图组", "样式组",
               "表格样式组", "形状样式组", "排列组", "大小组", "编辑组",
               "页面设置组", "页眉和页脚组", "切换到此幻灯片组")
VAGUE = ("填数值", "选字体", "选颜色", "按题面选", "视情况", "……", "...")


def flags_of(path: str) -> list[str]:
    """一条提示路径的体检标签；空列表 = 没看出毛病。"""
    out = []
    if any(w in path for w in GROUP_WORDS):
        out.append("术语")
    if any(w in path for w in VAGUE):
        out.append("空值含糊")
    if "输入 = " in path or "输入=" in path:
        out.append("口径")
    if len([s for s in path.split("→") if s.strip()]) <= 2:
        out.append("过简")
    return out


def build(bank_dir: Path = BANK) -> dict:
    from src import bank  # 延迟导入：--json 直接跑时不加载题库

    ok, msg = bank.load_bank(bank_dir)
    if not ok:
        raise SystemExit(f"题库加载失败：{msg}")

    rows = []
    raw_qs = json.loads((bank_dir / "hints.json").read_text(encoding="utf-8")).get("questions") or {}
    for q in bank.all_questions():
        code = str(q.get("code") or "")
        # 提示点按 hints.json 的**原始顺序**取（不取运行态合并后的结果），
        # 这样页面上的序号永远等于文件里的下标，保存时不会写到错位的那一点上。
        hints = (raw_qs.get(code) or {}).get("points") or []
        if not hints:
            continue
        rule_of: dict[int, dict] = {}
        for st in q.get("steps") or []:
            for a in st.get("asserts") or []:
                if float(a.get("rule_pnt") or 0) > 0 and (a.get("rule_cmnt") or "").strip():
                    rule_of[int(a.get("rule_id") or 0)] = a
        pts = []
        display: dict[int, str] = {}          # i → 学生实际看到的那一行（含并入的后半段）
        merged_from: dict[int, list] = {}
        for i, h in enumerate(hints, 1):
            rid = int(h.get("rid") or 0)
            r = rule_of.get(rid) or {}
            path = (h.get("path_hint") or "").strip()
            fl = flags_of(path)
            if rid not in rule_of:
                fl.append("未绑规则")
            merge = bool(h.get("merge_prev")) and i > 1
            pts.append({
                "i": i,
                "target": (h.get("target") or "").strip(),
                "pnt": float(h.get("pnt") or 0),
                "path": path,
                "sub": (h.get("sub") or "").strip(),
                "rid": rid,
                "prop": (h.get("prop") or "").strip(),
                "cmnt": (r.get("rule_cmnt") or "").strip(),
                "para": (r.get("rule_para") or "").strip(),
                "flags": fl,
                "merge_prev": merge,
            })
            display.setdefault(i, path)
            if merge:
                prev = i - 1
                base = display.get(prev, "")
                # merge_silent = 只并分值、不接路径（上一句已经把这一步说完了）
                if not h.get("merge_silent"):
                    steps = [s.strip() for s in path.split("→") if s.strip()]
                    if steps and not all(s in base for s in steps):
                        base = base + " → " + path
                display[prev] = base
                display[i] = base
                merged_from.setdefault(prev, []).append(i)
        for p in pts:
            p["display"] = display.get(p["i"], p["path"])
            if p.get("merge_prev"):
                # 合并点不单独显示：按合并后的整句体检，免得判它「过简」
                p["flags"] = flags_of(p["display"])
        for i, src in merged_from.items():
            pts[i - 1]["merged_from"] = src
        rows.append({
            "code": code,
            "subj": SUBJ.get(str(q.get("type") or ""), "其他"),
            "name": str(q.get("qtype") or ""),
            "stem": str(q.get("stem") or "").replace("\r\n", "\n").replace("\r", "\n").strip(),
            "desc": str(q.get("desc") or "").strip(),
            "pnt": float(q.get("pnt") or 0),
            "file": str(q.get("target") or ""),
            "pts": pts,
        })

    rows.sort(key=lambda r: (r["code"]))
    manual = {}
    if MANUAL.exists():
        try:
            manual = json.loads(MANUAL.read_text(encoding="utf-8"))
        except Exception:
            manual = {}
    n_pts = sum(len(r["pts"]) for r in rows)
    flagged = sum(1 for r in rows for p in r["pts"] if p["flags"])
    unbound = sum(1 for r in rows for p in r["pts"] if "未绑规则" in p["flags"])
    return {
        "built": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "bank": bank_dir.name,
        "questions": rows,
        "stats": {"q": len(rows), "pts": n_pts, "flagged": flagged, "unbound": unbound},
        "review": (manual.get("review") or {}),
        "manual_n": len(manual.get("items") or {}),
    }


def main() -> int:
    data = build()
    s = data["stats"]
    print(f"题库 {data['bank']}：{s['q']} 题 / {s['pts']} 个提示点 / 可疑 {s['flagged']} / 未绑规则 {s['unbound']}"
          f" / 人工改动 {data['manual_n']} 条")
    if "--json" in sys.argv:
        dst = Path(sys.argv[sys.argv.index("--json") + 1])
        dst.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写 {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

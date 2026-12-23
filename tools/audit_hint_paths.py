"""提示路径的可疑项体检：哪些路径还像"猜的"，哪些已经能照做。

不看不知道、一看一堆的几类（都是 7.0.7 课堂截图暴露出来的形态）：
  - ``术语``：还带"字体组/段落组"这类 Office 2010 不存在的组名；
  - ``空值``：写"填数值/选字体/选颜色"，学生不知道该填什么；
  - ``口径``：判分是函数（rule_para 里有 ``=SUM(``）但提示说"输入 = 开头的公式"；
  - ``过简``：只有 1~2 段路径，等于没说；
  - ``含糊``：带"……""按题面选""视情况"。

用法：
  .venv\\Scripts\\python.exe tools\\audit_hint_paths.py           # 汇总 + 前 30 条
  .venv\\Scripts\\python.exe tools\\audit_hint_paths.py -a        # 全部可疑项
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"

GROUP_WORDS = ("字体组", "段落组", "文本组", "对齐方式组", "合并组", "边框组",
               "幻灯片组", "动画组", "链接组", "图像组", "插图组", "样式组",
               "表格样式组", "形状样式组", "排列组", "大小组", "编辑组",
               "页面设置组", "页眉和页脚组", "切换到此幻灯片组")
VAGUE = ("填数值", "选字体", "选颜色", "按题面选", "视情况", "……", "...")
FN_RE = re.compile(r"=\s*([A-Za-z]{2,})\s*\(")


def main() -> int:
    show_all = "-a" in sys.argv
    data = json.loads((BANK / "hints.json").read_text(encoding="utf-8"))
    qs = data["questions"]
    issues: list[tuple[str, str, str, str]] = []
    total = 0
    for qid in sorted(qs):
        pts = qs[qid]["points"]
        i = 0
        while i < len(pts):
            p = pts[i]
            total += 1
            t = p.get("path_hint") or ""
            # 合并态的下一条不单独显示，句子接在上一条末尾，一起体检
            j = i + 1
            while j < len(pts) and pts[j].get("merge_prev"):
                t = (t + " → " + (pts[j].get("path_hint") or "")).strip(" →")
                j += 1
            i = j
            tag = []
            if any(w in t for w in GROUP_WORDS):
                tag.append("术语")
            if any(w in t for w in VAGUE):
                tag.append("空值/含糊")
            if "输入 = " in t or "输入=" in t:
                tag.append("口径")
            if len([s for s in t.split("→") if s.strip()]) <= 2:
                tag.append("过简")
            for tg in tag:
                issues.append((qid, str(i), tg, t))
    cnt: dict[str, int] = {}
    for _, _, tg, _ in issues:
        cnt[tg] = cnt.get(tg, 0) + 1
    print(f"提示点 {total} 条；可疑 {len(issues)} 条（按类：{cnt}）")
    rows = issues if show_all else issues[:30]
    for qid, i, tg, t in rows:
        print(f"[{tg}] {qid}#{i} {t[:90]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

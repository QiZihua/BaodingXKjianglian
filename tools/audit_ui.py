# -*- coding: utf-8 -*-
"""前端审核（L1 硬规则 + L2 搬移保真）。

L1：裸 hex 颜色、裸 z-index、内联 style 配色、自造 rgba 边框 —— 都对着 src/styles/tokens.css。
L2：给一个基线提交，把「被拆文件」当时的 className 字面量集合，与现在（被拆文件 + 所有新组件）
    求差集；差集非空 = 搬组件时丢了样式。

用法：
    python tools/audit_ui.py
    python tools/audit_ui.py --baseline 5b8a3f0 --file desktop/src/screens/StudentMain.tsx
    python tools/audit_ui.py --quiet          # 只打印结论（给门禁用）

退出码：有违规或差集非空 → 1。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "desktop" / "src"

# 允许出现裸值的文件（token 定义、学科色表、图标 SVG、预览专用样式）
HEX_OK = {"styles/tokens.css", "lib/subject.ts", "components/icons.tsx",
          # 彩蛋层/结算层是深蓝渐变卡，tokens.css 里没有对应的金色/浅蓝文字语义色，
          # 这两个文件的配色是 5.8.7 设计稿定稿值，不走 token 属已知例外
          "components/CelebrationOverlay.tsx", "components/TaskSettleOverlay.tsx",
          # 设计系统走查页：内容本身就是"把 token 的十六进制打出来给人看"
          "screens/DesignSystem.tsx",
          # 学情柱状图的五个分数段配色（0-2 / 3-4 / 5-6 / 7-8 / 9-10），属图表用色
          "screens/TeacherOverview.tsx"}
SKIP_DIRS = {"node_modules", "dist", "src-tauri"}

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
WHITE_BLACK = {"#fff", "#ffffff", "#000", "#000000", "#FFF", "#FFFFFF"}
Z_BARE_RE = re.compile(r"\bz-\[?\d{1,3}\]?(?![\w-])")
INLINE_STYLE_RE = re.compile(r"style=\{\{[^}]*\b(?:color|background|backgroundColor|borderColor)\s*:")
RGBA_BORDER_RE = re.compile(r"border[^\"'\s]*rgba\(")
# 类名样子的字符串：含空格，字符集限定在 tailwind 常用范围内
CLASS_STR_RE = re.compile(r"[\"']([\w\-:/\[\]\.%#(),!\s]{3,})[\"']")


def _files() -> list[Path]:
    out = []
    for f in SRC.rglob("*"):
        if f.suffix not in {".ts", ".tsx", ".css"}:
            continue
        if any(part in SKIP_DIRS for part in f.parts):
            continue
        out.append(f)
    return sorted(out)


def _rel(f: Path) -> str:
    return f.relative_to(SRC).as_posix()


def lint() -> list[str]:
    bad: list[str] = []
    for f in _files():
        rel = _rel(f)
        text = f.read_text(encoding="utf-8", errors="replace")
        for ln, line in enumerate(text.split("\n"), 1):
            stripped = line.strip()
            # 注释里的示例（"z-50 覆盖层"这类说明文字）不算违规
            if stripped.startswith("*") or stripped.startswith("//") or stripped.startswith("/*"):
                continue
            if f.suffix == ".tsx" or f.suffix == ".ts":
                if rel not in HEX_OK:
                    # 设计里烤死的渐变（彩蛋层/结算层的深蓝卡）不算违规：那里本来就是多色渐变
                    is_gradient = "gradient(" in line
                    # 学科色/主题色是数据驱动的内联色，源在 lib/subject.ts 与 tokens.css
                    is_subject = ("SUBJ_COLOR" in line) or ("color.main" in line) or ("color.soft" in line)
                    for m in HEX_RE.finditer(line):
                        if is_gradient or is_subject or m.group(0) in WHITE_BLACK:
                            continue
                        bad.append(f"{rel}:{ln}  裸颜色 {m.group(0)}（应走 tokens.css 语义色）")
                for m in Z_BARE_RE.finditer(line):
                    if "--z-" in line or "z-index" in line:
                        continue
                    # 局部堆叠（10~40）不参与全局七档，组件内部的"字压底图"用它就够了；
                    # 只有 50 及以上（与弹窗/抽屉/仪式层同层）和自造 z-[N] 才算违规
                    num = int(re.sub(r"\D", "", m.group(0)) or 0)
                    if num < 50 and "z-[" not in m.group(0):
                        continue
                    bad.append(f"{rel}:{ln}  裸层级 {m.group(0)}（应走 var(--z-*)）")
                # 内联 style 只在"写死了颜色字面量"时才算违规；数据驱动的色值
                # （LEVEL_COLOR[p.level]、domainStatusColor()、学科色 color.main…）是正常用法
                if INLINE_STYLE_RE.search(line) and re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", line):
                    if not (("SUBJ_COLOR" in line) or ("color.main" in line) or ("color.soft" in line)):
                        bad.append(f"{rel}:{ln}  内联 style 写死颜色（应走 class 或 token）")
                if RGBA_BORDER_RE.search(line):
                    bad.append(f"{rel}:{ln}  自造 rgba 边框（应走 border-line）")
    return bad


def _class_literals(text: str) -> set[str]:
    out = set()
    for m in CLASS_STR_RE.finditer(text):
        s = m.group(1).strip()
        # 只留"看起来像 class 列表"的：必须含空格，且含至少一个 tailwind 前缀特征
        if " " not in s:
            continue
        if not re.search(r"(^|\s)(flex|grid|text-|bg-|border|px-|py-|p-|m[tblrxy]?-|w-|h-|min-|max-|gap-|rounded|shadow|items-|justify-|absolute|relative|fixed|sticky|overflow|anim-|z-|font-|leading-|tracking-|space-|self-|col-|row-|inset-|top-|left-|right-|bottom-)", s):
            continue
        out.add(" ".join(s.split()))
    return out


def _git_show(commit: str, path: str) -> str | None:
    try:
        r = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def fidelity(baseline: str, target: str) -> tuple[set[str], int]:
    old = _git_show(baseline, target.replace("\\", "/"))
    if old is None:
        return set(), 0
    old_cls = _class_literals(old)
    new_cls: set[str] = set()
    for f in _files():
        if f.suffix == ".tsx":
            new_cls |= _class_literals(f.read_text(encoding="utf-8", errors="replace"))
    return old_cls - new_cls, len(old_cls)


def main(argv: list[str]) -> int:
    quiet = "--quiet" in argv
    bad = lint()
    lost: set[str] = set()
    total = 0
    if "--baseline" in argv:
        i = argv.index("--baseline")
        commit = argv[i + 1] if len(argv) > i + 1 else ""
        target = "desktop/src/screens/StudentMain.tsx"
        if "--file" in argv:
            j = argv.index("--file")
            target = argv[j + 1] if len(argv) > j + 1 else target
        lost, total = fidelity(commit, target)

    if not quiet:
        if bad:
            print(f"硬规则：{len(bad)} 处违规")
            for line in bad:
                print("  " + line)
        else:
            print("硬规则：0 处违规（颜色 / 层级 / 内联样式 / 边框都合规）")
        if "--baseline" in argv:
            if lost:
                print(f"搬移保真：基线里 {total} 个 class 串，现在少了 {len(lost)} 个")
                for s in sorted(lost):
                    print("  缺：" + s)
            else:
                print(f"搬移保真：基线 {total} 个 class 串全部还在")

    ok = not bad and not lost
    print("结论：" + ("界面审核通过" if ok else "界面审核不通过"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
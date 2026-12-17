# -*- coding: utf-8 -*-
"""依赖边界检查（5.9.0 P1）

只做一件事：挡住"下往上"的 import，让四层结构（screens → features → lib → components-ui）
不会在几次改动后又糊成一团。规则用"目录 → 禁止引用的目录"表达，不引 eslint、不联网。

    components/  不许引 screens/          组件不认识页面
    lib/         不许引 screens/、features/、components/   纯工具不认识任何上层
    features/    不许引 screens/          业务 hook 不认识页面

为什么不用 eslint：机房网络不便装依赖，而这条规则用 30 行 grep 就能守住；
真要更细的规则（比如禁止在 components 里发请求）再补。

用法：
    python tools/check_layers.py            # 有违规 → 退出码 1，逐条列出文件:行
    python tools/check_layers.py --quiet    # 只给结论
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "desktop" / "src"

# 目录 → 禁止引用的前缀（@/ 别名口径）
RULES: dict[str, tuple[str, ...]] = {
    "components": ("@/screens/",),
    "lib": ("@/screens/", "@/features/", "@/components/"),
    "features": ("@/screens/",),
}

IMPORT_RE = re.compile(r"""^\s*(?:import|export)[^;]*?from\s+["']([^"']+)["']""", re.M)


def scan() -> list[str]:
    bad: list[str] = []
    for top, forbidden in RULES.items():
        base = SRC / top
        if not base.is_dir():
            continue
        for f in base.rglob("*"):
            if f.suffix not in {".ts", ".tsx"}:
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            for m in IMPORT_RE.finditer(text):
                spec = m.group(1)
                if spec.startswith(forbidden):
                    line = text.count("\n", 0, m.start()) + 1
                    rel = f.relative_to(ROOT).as_posix()
                    bad.append(f"{rel}:{line}  {top}/ 不许引 {spec}")
    return bad


def main(argv: list[str]) -> int:
    quiet = "--quiet" in argv
    bad = scan()
    if bad:
        print(f"依赖边界：{len(bad)} 处违规")
        for line in bad:
            print("  " + line)
        print("（规则：components 只向下；lib 不引 features/components/screens；features 不引 screens）")
        return 1
    if not quiet:
        print("依赖边界：OK（components / lib / features 三层没有向上引用）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
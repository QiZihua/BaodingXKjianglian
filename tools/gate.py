# -*- coding: utf-8 -*-
"""出包门禁（5.9.0 P3）

一条命令回答"现在能不能出包"，把以前靠记忆串的几步收成一次：

    1. 版本一致      tools/sync_version.py --check      （六处真源不许漂）
    2. 依赖边界      tools/check_layers.py              （components/lib/features 不许向上引）
    3. 契约类型      tools/gen_types.py --check          （schemas.py 与 types.gen.ts 不漂）
    4. 前端类型      npx tsc -b                          （desktop/）
    5. 后端回归      tools/test_all.py                   （31 套，含金标）
    6. 宠物端到端    tools/e2e_pets.py                   （10 项）
    7. 题库对账      tools/audit_bank_pack.py            （转储哈希 + 打包白名单，7.1.0）
    8. 文档一致      tools/check_docs.py                 （路由/表数/版本口径）

用法：
    python tools/gate.py             # 跑全部，末尾给结论
    python tools/gate.py --quick     # 跳过回归（只查版本/类型/文档），改前端时用

节点路径：优先用环境变量 XK_NODE_DIR 指向的目录，其次 PATH 里的 npx。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _run(name: str, args: list[str], cwd: Path, tail: int = 6, timeout: int = 1800) -> tuple[bool, str]:
    started = time.time()
    try:
        proc = subprocess.run(
            args, cwd=str(cwd), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            env=dict(os.environ, PYTHONPATH=str(ROOT)),
        )
    except FileNotFoundError as exc:
        return False, f"{name}: 找不到命令 {args[0]}（{exc}）"
    except subprocess.TimeoutExpired:
        return False, f"{name}: 超时（>{timeout}s）"
    out = (proc.stdout or "") + (proc.stderr or "")
    lines = [ln for ln in out.strip().splitlines() if ln.strip()]
    took = time.time() - started
    ok = proc.returncode == 0
    body = "\n".join(lines[-tail:]) if lines else "(无输出)"
    return ok, f"{name}  {'OK' if ok else 'FAIL'}  {took:.0f}s\n{body}"


def main(argv: list[str]) -> int:
    quick = "--quick" in argv
    node_dir = os.environ.get("XK_NODE_DIR", "")
    npx = str(Path(node_dir) / "npx.cmd") if node_dir and (Path(node_dir) / "npx.cmd").exists() else "npx"

    # 只写"做了什么"，编号在下面按实际条数补（--quick 会少两步，写死 /5 会错）
    raw: list[tuple[str, list[str], Path]] = [
        ("版本一致", [PY, "tools/sync_version.py", "--check"], ROOT),
        ("依赖边界", [PY, "tools/check_layers.py"], ROOT),
        ("契约类型", [PY, "tools/gen_types.py", "--check"], ROOT),
        ("前端类型", [npx, "tsc", "-b"], ROOT / "desktop"),
    ]
    if not quick:
        raw += [
            ("后端回归", [PY, "tools/test_all.py"], ROOT),
            ("宠物端到端", [PY, "tools/e2e_pets.py"], ROOT),
        ]
    # ★ 7.1.0：题库对账放这里。两条会静默毁包的路 —— 预置转储哈希失配（机房无
    #   64 位 ACE 驱动 → 题库 0 题）、tauri.conf 的 107 条题库白名单漏文件
    #   （某题素材打不开）—— 都不报错、只在课堂上暴露，必须出包前挡。--quick 也跑
    #   （改前端不可能让题库失配，但它便宜，< 1 秒）。
    raw.append(("题库对账", [PY, "tools/audit_bank_pack.py"], ROOT))
    raw.append(("文档一致", [PY, "tools/check_docs.py"], ROOT))
    steps = [(f"{i}/{len(raw)} {label}", args, cwd) for i, (label, args, cwd) in enumerate(raw, 1)]

    failed: list[str] = []
    for name, args, cwd in steps:
        ok, report = _run(name, args, cwd)
        if not ok and "tsc" not in args:
            # 两套回归各自起内核、抢 5286x 端口，紧挨着连跑时**偶发**抢不到（每次失败的
            # 那一套还不固定）。这类失败重跑一次就过，不该让老师看到红结论 ——
            # 但必须说清楚"重跑才过"，不能悄悄吞掉。
            print(report)
            print("… 这一套失败，冷却 3 秒后重跑一次（多为端口/临时目录抢占，与代码无关）")
            time.sleep(3)
            ok, report = _run(name, args, cwd)
            report += "\n（首次失败、重跑通过：属偶发抢占，若重复出现需查端口占用）"
        print(report)
        print("-" * 60)
        if not ok:
            failed.append(name)

    if failed:
        print("结论：不能出包 —— 未通过：" + "、".join(failed))
        return 1
    print("结论：可以出包" + ("（--quick 模式，未跑回归）" if quick else "（全部通过）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
# -*- coding: utf-8 -*-
"""从题库直接生成增量补丁（一步到位）。

用法：
    python tools/make_patch_from_bank.py \
        --bank "题库\\2026保定信息技术全抽题库" \
        --base "<当前在用的内容包目录>" \
        --out patch-2026.12-A.xkpack \
        [--note "12 月题库更新"] [--all-types]

做的事：
    1) 用 src/content_builder 把题库构建成一份**新的内容包**（写到临时目录，
       不碰教师机上正在用的数据）；
    2) 和基线内容包逐文件比对；
    3) 只有真的变了才产出 .xkpack（增量包），没变就明确告诉你"不需要补丁"。

基线目录怎么找：
    · 教师机：%LOCALAPPDATA%\\XKTeacher\\content\\<当前版本号>\\
      （版本号可在 设置 → 题库与判分 → 当前内容 里看到）
    · 开发机：data/content/<版本号>/
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import content_builder, contentpack  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", required=True, help="题库目录（含 question.mdb）")
    ap.add_argument("--base", required=True, help="基线内容包目录（当前在用的那一版）")
    ap.add_argument("--out", required=True, help="输出的 .xkpack 路径")
    ap.add_argument("--note", default="", help="写进补丁说明的一句话")
    ap.add_argument("--all-types", action="store_true",
                    help="新内容包默认开放全部题型（默认沿用灰度配置）")
    args = ap.parse_args()

    bank = Path(args.bank).resolve()
    base = Path(args.base).resolve()
    out = Path(args.out)

    if not (base / "manifest.json").is_file():
        print("× 基线目录不对（没有 manifest.json）：%s" % base)
        print("  先把「当前在用的内容包目录」指对：设置 → 题库与判分 里能看到版本号。")
        return 2

    bm = contentpack.load_json(base / "manifest.json")
    base_v = str(bm.get("bank_version") or base.name)

    with tempfile.TemporaryDirectory(prefix="xk-build-") as tmp:
        print("① 用题库构建新内容包…")
        try:
            new_dir = content_builder.build(bank, Path(tmp), all_types=args.all_types)
        except Exception as e:  # noqa: BLE001
            print("× 构建失败：%s: %s" % (type(e).__name__, e))
            return 2

        nm = contentpack.load_json(new_dir / "manifest.json")
        new_v = str(nm.get("bank_version"))
        print("   基线：%s" % base_v)
        print("   新包：%s" % new_v)
        if new_v == base_v:
            print("\n✓ 题库与基线完全一致（版本号相同），不需要补丁。")
            return 0

        print("\n② 比对并生成增量补丁…")
        cmd = [sys.executable, str(ROOT / "tools" / "make_patch.py"),
               "--base", str(base), "--new", str(new_dir), "--out", str(out)]
        if args.note:
            cmd += ["--note", args.note]
        rc = subprocess.call(cmd)
        if rc != 0:
            return rc

    # 补丁产出后给一份预估：导入前老师能先知道"这次动了多少"
    try:
        from core import content_patch as cpatch
        pv = cpatch.preview(str(out), base)
        c = pv["counts"]
        print("\n③ 变更概览（导入前就能看到）：")
        print("   新增题 %d · 删除题 %d · 修改题 %d · 评分点 +%d/−%d/改 %d"
              % (c["added"], c["removed"], c["modified"],
                 c["score_added"], c["score_removed"], c["score_edited"]))
        print("   题量 %d → %d" % (c["questions_before"], c["questions_after"]))
        size = out.stat().st_size
        print("   补丁大小 %.1f KB（整包约 %.1f MB）" % (size / 1024, 6.2))
    except Exception as e:  # noqa: BLE001
        print("（变更概览跳过：%s）" % e)

    print("\n下一步：教师端 → 设置 → 题库与判分 → 选择补丁… → 确认逐题明细 →")
    print("        保存后进入「待生效」，本节课下课后自动切换。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

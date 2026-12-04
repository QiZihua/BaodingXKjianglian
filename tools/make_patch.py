# -*- coding: utf-8 -*-
"""生成增量内容补丁（xkpack/2）。

用法：
    python tools/make_patch.py --base <旧版本目录> --new <新版本目录> --out patch-xxx.xkpack

说明：
    · 只把「内容有变化」的文件打进包（含 manifest.json）；
    · 旧版本里有、新版本里没有的文件写进 removes（通常是被删掉的素材）；
    · base/new 都必须是校验通过的完整内容目录（新目录的 manifest 要提前重算好）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import contentpack  # noqa: E402

CONTENT_FILES = set(contentpack.CONTENT_FILES) | {"manifest.json"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def walk(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.name.endswith(".part"):
            rel = p.relative_to(root).as_posix()
            out[rel] = sha(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--lineage", default="",
                    help="逗号分隔的版本链（如 v1,v2,v3）。留空则默认 [base, target]。"
                         "用来声明这个补丁是从哪条链一路叠出来的，便于链式补齐校验。")
    args = ap.parse_args()

    base, new, out = Path(args.base), Path(args.new), Path(args.out)
    for name, d in (("base", base), ("new", new)):
        if not (d / "manifest.json").is_file():
            print("× %s 目录缺 manifest.json：%s" % (name, d))
            return 2

    bm = contentpack.load_json(base / "manifest.json")
    nm = contentpack.load_json(new / "manifest.json")
    base_v = str(bm.get("bank_version") or base.name)
    target_v = str(nm.get("bank_version") or new.name)
    if base_v == target_v:
        print("× 新旧版本的 bank_version 相同（%s），补丁没有意义" % base_v)
        return 2

    check = contentpack.validate_manifest(nm, new, strict=True)
    if not check["ok"]:
        print("× 新目录校验失败：")
        for p in check["problems"][:8]:
            print("   -", p)
        return 2

    bfiles, nfiles = walk(base), walk(new)
    changed = [rel for rel, h in nfiles.items() if bfiles.get(rel) != h]
    removed = [rel for rel in bfiles if rel not in nfiles]

    missing = [rel for rel in CONTENT_FILES if rel not in nfiles]
    if missing:
        print("× 新目录缺内容文件：%s" % ", ".join(sorted(missing)))
        return 2

    if args.lineage.strip():
        lineage = [x.strip() for x in args.lineage.split(",") if x.strip()]
        if not lineage or lineage[0] != base_v or lineage[-1] != target_v:
            print("× --lineage 必须从基线开始、到目标结束：%s … %s" % (base_v, target_v))
            return 2
    else:
        lineage = [base_v, target_v]

    desc = {
        "format": "xk-xkpack/2",
        "kind": "patch",
        "base_version": base_v,
        "target_version": target_v,
        # lineage：有序版本链，从最早基线到目标。链式补齐时用它判断
        # 「这个补丁接在哪一版后面」，也便于人工核对。
        "lineage": lineage,
        "created_at": nm.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": args.note or "",
        "removes": sorted(removed),
    }

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("patch.json", json.dumps(desc, ensure_ascii=False, indent=2))
        for rel in changed:
            z.write(new / rel, rel)

    size = out.stat().st_size
    print("✓ 已生成 %s（%.1f KB）" % (out, size / 1024))
    print("  基线 %s → 目标 %s" % (base_v, target_v))
    print("  lineage %d 步：%s" % (len(lineage), " → ".join(v[-8:] for v in lineage)))
    print("  变更文件 %d 个，删除 %d 个" % (len(changed), len(removed)))
    for rel in changed[:12]:
        print("    ~ %s" % rel)
    if len(changed) > 12:
        print("    … 另有 %d 个" % (len(changed) - 12))
    for rel in removed[:8]:
        print("    - %s" % rel)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

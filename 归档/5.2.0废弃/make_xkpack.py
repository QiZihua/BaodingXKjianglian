# -*- coding: utf-8 -*-
"""把内容目录打成可导入教师端的 xkpack 补丁包。

用法：
    python tools/make_xkpack.py
    python tools/make_xkpack.py data/content/<bank_version> -o data/xkpack
"""
import argparse
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import contentpack  # noqa: E402


def pack(content_dir: Path, out_dir: Path) -> Path:
    content_dir = Path(content_dir)
    manifest_path = content_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    manifest = contentpack.load_json(manifest_path)
    check = contentpack.validate_manifest(manifest, content_dir, strict=True)
    if not check["ok"]:
        raise RuntimeError("内容包校验失败：" + "；".join(check["problems"][:8]))

    out_dir.mkdir(parents=True, exist_ok=True)
    version = str(manifest["bank_version"]).replace("/", "_").replace("\\", "_")
    patch_ver = str(manifest.get("rule_patch_version") or "0")
    name = "bank-%s-rules-%s.xkpack" % (version, patch_ver)
    out = out_dir / name
    tmp = out.with_suffix(out.suffix + ".part")

    files = ["manifest.json"] + sorted(manifest["files"].keys())
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6) as z:
        for rel in files:
            rel = contentpack.safe_rel(rel)
            p = content_dir / rel
            if not p.is_file():
                raise FileNotFoundError(p)
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (p.stat().st_mode & 0xFFFF) << 16
            z.writestr(info, p.read_bytes())
    os.replace(tmp, out)

    digest = contentpack.sha256_file(out)
    (out_dir / (out.name + ".sha256")).write_text(
        digest + "  " + out.name + "\n", encoding="utf-8")
    print("xkpack：%s" % out)
    print("文件数：%d" % len(files))
    print("SHA256：%s" % digest)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成教师端 xkpack 内容补丁")
    ap.add_argument("content_dir", nargs="?", default="",
                    help="内容目录；缺省取 data/content 下最新一个")
    ap.add_argument("-o", "--out", default=str(ROOT / "data" / "xkpack"),
                    help="xkpack 输出目录")
    a = ap.parse_args(argv)
    if a.content_dir:
        content_dir = Path(a.content_dir)
    else:
        base = ROOT / "data" / "content"
        dirs = sorted((p for p in base.iterdir() if p.is_dir()),
                      key=lambda p: p.stat().st_mtime, reverse=True) if base.exists() else []
        if not dirs:
            print("找不到内容目录，请先跑 tools/make_content_pack.py")
            return 2
        content_dir = dirs[0]
    try:
        pack(content_dir, Path(a.out))
    except Exception as e:  # noqa: BLE001
        print("打包失败：%s: %s" % (type(e).__name__, e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

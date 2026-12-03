# -*- coding: utf-8 -*-
"""从当前题库生成 5.2.0 教师端内容包（不是安装包补丁）。

产物：data/content/<bank_version>/
    manifest.json          版本、哈希、协议、题型开关
    question_index.json    学生端启动拉取的最小索引
    question_public.json   点题时拉取的公开题面（绝不含答案/规则）
    question_private.json  教师端私有规则与判分路径（绝不下发）
    asset_file.json        素材包内文件清单与 hash
    assets/<sha256>.zip    按题打包的素材

用法：
    python tools/make_content_pack.py
    python tools/make_content_pack.py "题库/2026保定信息技术全抽题库"
    python tools/make_content_pack.py --force --out data/content/custom
"""
import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import time
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import bank as bank_mod  # noqa: E402
from src import bankdata, config, contentpack, deploy, mdbload, rule_patch, version  # noqa: E402

DEFAULT_OUT = ROOT / "data" / "content"
# ★ 5.2.0 灰度：新生成的内容包默认只开 win/net；Office 对拍通过后再打开。
#   教师端 SettingsPage 的开关会覆盖 manifest，不需要学生端更新。
ALL_TYPES = ["word", "excel", "ppt", "win", "net", "single", "judge"]
DEFAULT_TYPES = ["win", "net"]


def _rule_patch_version() -> str:
    p = ROOT / "src" / "rule_patch.py"
    return contentpack.sha256_file(p)[:12]


def _grader_engine_version() -> str:
    p = ROOT / "src" / "ruleengine.py"
    return "%s-%s" % (version.VERSION, contentpack.sha256_file(p)[:12])


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _zip_asset(src: Path, out_dir: Path) -> tuple:
    """把素材目录压成确定性 zip，返回 (zip_sha256, {files, dirs})。

    ★ 空文件夹是一等素材：Windows 题的「在 EXAM9-2 下新建文件夹」、
      「在 EXAM38-1 下新建 班级成绩」这类判分点依赖目录本身存在。
      只写文件会丢掉空目录，远程发卷后判分必错（历史踩坑）。
      这里把所有目录都写成显式 zip entry（含空目录与多级目录），
      并在 asset_file.json 里记录 dirs 清单，供答案快照做差异比对。
    """
    if not src.is_dir():
        raise FileNotFoundError("素材目录不存在：%s" % src)
    files = sorted((p for p in src.rglob("*") if p.is_file()),
                   key=lambda p: p.relative_to(src).as_posix())
    dirs = sorted((p for p in src.rglob("*") if p.is_dir()),
                  key=lambda p: p.relative_to(src).as_posix())
    if not files:
        raise ValueError("素材目录为空：%s" % src)

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / ("tmp-%d.zip" % os.getpid())
    file_list = []
    dir_list = []
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6) as z:
        # 先写目录项，确保空目录也在 zip 里
        for p in dirs:
            rel = p.relative_to(src).as_posix() + "/"
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = ((p.stat().st_mode & 0xFFFF) | 0x10) << 16
            z.writestr(info, b"")
            dir_list.append({
                "path": rel[:-1],
                "empty": not any(p.iterdir()),
            })
        for p in files:
            rel = p.relative_to(src).as_posix()
            data = p.read_bytes()
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (p.stat().st_mode & 0xFFFF) << 16
            z.writestr(info, data)
            file_list.append({
                "path": rel,
                "sha256": _sha(data),
                "size": len(data),
            })
    digest = contentpack.sha256_file(tmp)
    final = out_dir / (digest + ".zip")
    os.replace(tmp, final)
    return digest, {"files": file_list, "dirs": dir_list}


def _deploy_hints(q: dict, bank_root: Path) -> dict:
    """模拟发卷，记录必须补建的目录与初始对象（不含评分规则）。

    ★ 0611001 / 0619001 / 0616001 这类题题库里没有素材目录，靠的是
      src/deploy.py 的两步兜底。远程瘦壳没有私有规则，不能自己重算，
      所以在这里把结果算好放进公开题面，发卷时照单创建。
    """
    made_dirs = []
    made_objects = []
    with tempfile.TemporaryDirectory(prefix="xk-hints-") as td:
        root = Path(td)
        rel = q.get("asset_dir")
        if rel:
            src = bank_root / str(rel).replace("\\", "/").strip("/")
            if src.is_dir():
                shutil.copytree(src, root, dirs_exist_ok=True)
        made_dirs = deploy._ensure_rule_dirs(q, root)
        raw_objects = deploy._ensure_initial_objects(q, root)
        for rel in raw_objects:
            p = root.joinpath(*[x for x in str(rel).replace("/", "\\").split("\\") if x])
            made_objects.append({
                "path": rel,
                "kind": "dir" if p.is_dir() else "file",
            })
    return {"rule_dirs": made_dirs, "initial_objects": made_objects}


def build(bank: Path, out: Path, bank_version: str = "", force: bool = False,
          all_types: bool = False) -> Path:
    if not config.is_bank(bank):
        raise ValueError("不是有效题库（缺 %s）：%s" % (config.BANK_MDB_NAME, bank))
    mdb = mdbload.mdb_path(bank)
    source_hash = mdbload.file_hash(mdb)
    patch_ver = _rule_patch_version()
    bank_version = bank_version or ("%s-p%s" % (source_hash, patch_ver[:8]))

    target = Path(out) / bank_version
    if target.exists():
        if not force:
            raise FileExistsError("内容版本已存在：%s（加 --force 覆盖）" % target)
        for child in sorted(target.iterdir(), reverse=True):
            if child.is_dir():
                import shutil
                shutil.rmtree(child)
            else:
                child.unlink()
    target.mkdir(parents=True, exist_ok=True)
    assets_dir = target / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    dump = mdbload.load(bank)
    bd = bankdata.BankData(bank, dump)
    rule_patch.patch_bankdata(bd)

    index = []
    public = []
    private = {}
    asset_files = {}
    counts = Counter()

    for qd in bd.questions.values():
        q = bank_mod._question_dict(qd, bd)
        qid = int(q["id"])
        qtype = q.get("type") or ""
        counts[qtype] += 1

        pkg_hash = ""
        if q.get("asset_dir"):
            rel = str(q["asset_dir"]).replace("\\", "/").strip("/")
            if rel.startswith("/") or ".." in rel.split("/") or ":" in rel.split("/")[0]:
                raise ValueError("非法素材路径：%s" % rel)
            pkg_hash, listing = _zip_asset(bank / rel, assets_dir)
            asset_files.setdefault(pkg_hash, {
                "asset_dir": rel,
                **listing,
            })

        index.append({
            "qid": qid,
            "code": q.get("code"),
            "no": q.get("no"),
            "type": qtype,
            "qtype": q.get("qtype"),
            "title": getattr(qd, "title", "") or "",
            "pnt": float(q.get("pnt") or 0),
            "bank_version": bank_version,
            "asset_pkg_hash": pkg_hash,
        })
        public.append({
            "qid": qid,
            "code": q.get("code"),
            "no": q.get("no"),
            "type": qtype,
            "qtype": q.get("qtype"),
            "subject": bank_mod.subject_label(q),
            "title": getattr(qd, "title", "") or "",
            "stem": q.get("stem", "") or "",
            "desc": q.get("desc", "") or "",
            "pnt": float(q.get("pnt") or 0),
            "options": q.get("options") or [],
            "target": q.get("target") or "",
            "exam_dir": q.get("exam_dir") or "",
            "answer_dir": q.get("answer_dir") or "",
            "asset_pkg_hash": pkg_hash,
            "bank_version": bank_version,
            "deploy_hints": _deploy_hints(q, bank),
        })
        # 私有：完整题面字典（含 answer/steps/asset_dir/target）+ 原始规则行。
        # 这个文件只进教师端 xkpack，内容服务不得提供任何读取入口。
        private[str(qid)] = {
            "question": q,
            "raw_rules": bd.rules.get(str(q.get("code")), [])
                         or bd.rules.get(q.get("code"), []),
            "bank_version": bank_version,
        }

    index.sort(key=lambda x: x["qid"])
    public.sort(key=lambda x: x["qid"])

    contentpack.write_json(target / "question_index.json", index)
    contentpack.write_json(target / "question_public.json", public)
    contentpack.write_json(target / "question_private.json", private)
    contentpack.write_json(target / "asset_file.json", asset_files)

    meta = {
        "bank_version": bank_version,
        "source_hash": source_hash,
        "rule_patch_version": patch_ver,
        "grader_engine_version": _grader_engine_version(),
        "question_count": len(index),
        "counts": dict(counts),
        "enabled_remote_types": ALL_TYPES if all_types else DEFAULT_TYPES,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    manifest = contentpack.manifest_for_dir(target, meta)
    contentpack.write_json(target / "manifest.json", manifest)
    check = contentpack.validate_manifest(manifest, target, strict=True)
    if not check["ok"]:
        raise RuntimeError("生成后校验失败：" + "；".join(check["problems"][:5]))

    print("题库：%s" % bank)
    print("版本：%s" % bank_version)
    print("题目：%d 道（%s）" % (len(index), ", ".join(
        "%s=%d" % (k, v) for k, v in sorted(counts.items()))))
    print("素材包：%d 个" % len(asset_files))
    print("已写入：%s" % target)
    return target


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成 5.2.0 教师端内容包")
    ap.add_argument("bank", nargs="?", default="",
                    help="题库目录；缺省用当前生效题库")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="内容包根目录")
    ap.add_argument("--version", default="", help="覆盖 bank_version（一般不用）")
    ap.add_argument("--force", action="store_true", help="覆盖同名版本目录")
    ap.add_argument("--all-types", action="store_true",
                    help="manifest 直接打开全部题型（正式发布前使用；默认只开 win/net）")
    a = ap.parse_args(argv)
    bank = Path(a.bank) if a.bank else config.current_bank()
    if not bank:
        print("找不到题库")
        return 2
    try:
        build(bank, Path(a.out), a.version, a.force, a.all_types)
    except Exception as e:  # noqa: BLE001
        print("生成失败：%s: %s" % (type(e).__name__, e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

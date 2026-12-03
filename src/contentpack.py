# -*- coding: utf-8 -*-
"""5.2.0 内容补丁（xkpack）的公共格式与校验。

设计红线：
    · question_private.json 只能留在教师端，学生端接口永不暴露；
    · manifest 必须绑定题库哈希、规则补丁版本、判分引擎版本；
    · 任何文件 hash 不匹配都拒绝导入（旧代码 source_hash 为空放行的坑不再重演）。
"""
import hashlib
import json
import os
from pathlib import Path

CONTENT_FORMAT = "xk-content/1"
XKPACK_FORMAT = "xk-xkpack/1"
STUDENT_PROTOCOL = "remote/1"

CONTENT_FILES = (
    "question_index.json",
    "question_public.json",
    "question_private.json",
    "asset_file.json",
)

REQUIRED_MANIFEST_KEYS = (
    "format",
    "bank_version",
    "source_hash",
    "rule_patch_version",
    "grader_engine_version",
    "required_student_protocol",
    "files",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=True).encode("utf-8")
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def safe_rel(rel: str) -> str:
    """统一成相对 POSIX 路径，拒绝绝对路径与 .. 越界。"""
    s = str(rel).replace("\\", "/").strip()
    if not s or s.startswith("/") or ":" in s.split("/")[0]:
        raise ValueError("非法路径：%s" % rel)
    parts = [p for p in s.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError("非法路径（包含 ..）：%s" % rel)
    return "/".join(parts)


def validate_manifest(manifest: dict, root: Path, strict: bool = True) -> dict:
    """校验 manifest 与内容目录一致性，返回问题列表。"""
    problems = []
    if not isinstance(manifest, dict):
        return {"ok": False, "problems": ["manifest 不是对象"]}
    for k in REQUIRED_MANIFEST_KEYS:
        if k not in manifest or manifest[k] in (None, "", {}):
            problems.append("manifest 缺字段：%s" % k)
    if manifest.get("format") != CONTENT_FORMAT:
        problems.append("内容格式不匹配：%s" % manifest.get("format"))
    if manifest.get("required_student_protocol") != STUDENT_PROTOCOL:
        problems.append("学生端协议不匹配：%s" % manifest.get("required_student_protocol"))
    files = manifest.get("files") or {}
    if not isinstance(files, dict) or not files:
        problems.append("manifest.files 为空")
        return {"ok": False, "problems": problems}
    for rel, want in files.items():
        try:
            r = safe_rel(rel)
        except ValueError as e:
            problems.append(str(e))
            continue
        p = Path(root) / r
        if not p.is_file():
            problems.append("缺文件：%s" % r)
            continue
        got = sha256_file(p)
        if strict and got != str(want):
            problems.append("hash 不匹配：%s（期望 %s，实际 %s）" % (r, want, got))
    return {"ok": not problems, "problems": problems}


def manifest_for_dir(root: Path, meta: dict) -> dict:
    """为已写好的内容目录生成 manifest（manifest 自身不进 files）。"""
    files = {}
    for rel in CONTENT_FILES:
        p = Path(root) / rel
        if not p.is_file():
            raise FileNotFoundError(p)
        files[rel] = sha256_file(p)
    for p in sorted((Path(root) / "assets").glob("*.zip")) if (Path(root) / "assets").exists() else []:
        files["assets/" + p.name] = sha256_file(p)
    m = {
        "format": CONTENT_FORMAT,
        "required_student_protocol": STUDENT_PROTOCOL,
        "files": files,
    }
    m.update(meta)
    return m

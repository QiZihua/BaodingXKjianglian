# -*- coding: utf-8 -*-
"""操作题「空文件夹 + 评分点算子」逐题核对门禁。

检查内容：
    1. 私有题面里每个计分断言/选择算子都已实现；
    2. 素材包保留了 asset_file.json 里的全部目录（含空目录/多级目录）；
    3. 模拟发卷（素材 + _ensure_rule_dirs + _ensure_initial_objects）后，
       学生要自己新建的文件夹没有被预先造出来（白送分风险）；
    4. 移动/重命名题模拟「复制保留源」「只删不搬」两种作弊卷，
       确认 _move_gates 会拦住对应评分点。

用法：
    python tools/verify_content_ops.py [content_dir]
"""
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import bankdata, config, deploy, mdbload, rule_patch, ruleengine  # noqa: E402

AUDIT_DIR = ROOT / "data" / "ops_audit"
KW = re.compile(r"移动|重命名|新建|删除|复制到")


def _load_latest_content(arg):
    if arg:
        return Path(arg)
    base = ROOT / "data" / "content"
    dirs = sorted((p for p in base.iterdir() if p.is_dir()),
                  key=lambda p: p.stat().st_mtime, reverse=True) if base.exists() else []
    if not dirs:
        raise FileNotFoundError("找不到内容目录")
    return dirs[0]


def _para(rule):
    bits = str(rule.get("rule_para") or "").split("//")
    if len(bits) < 2:
        return None, ""
    rel = bits[0].strip().replace("/", "\\").strip("\\")
    want = bits[1].strip().upper()
    return rel, want


def _kind(rule):
    return "dir" if str(rule.get("prop_no") or "") == "21002" else "file"


def _norm(rel):
    return os.path.normcase(str(rel or "").replace("/", "\\").strip("\\"))


def _object_path(root, rel, kind, create=True):
    parts = [p for p in str(rel).replace("/", "\\").split("\\") if p]
    if not parts or ".." in parts or ":" in parts[0]:
        return None
    p = root.joinpath(*parts)
    if create:
        p.parent.mkdir(parents=True, exist_ok=True)
        if kind == "dir":
            p.mkdir(exist_ok=True)
        elif not p.exists():
            p.write_bytes(b"")
    return p


def _extract_and_deploy(q, pkg_hash, content_dir, workdir):
    root = Path(workdir) / "root"
    root.mkdir(parents=True, exist_ok=True)
    if pkg_hash:
        zp = content_dir / "assets" / (pkg_hash + ".zip")
        with zipfile.ZipFile(zp) as z:
            z.extractall(root)
    deploy._ensure_rule_dirs(q, root)
    deploy._ensure_initial_objects(q, root)
    return root


def _move_cases(q):
    """返回 (类型, step, 源规则, 目标规则)。"""
    out = []
    for st in q.get("steps") or []:
        sels = list(st.get("select") or [])
        asserts = list(st.get("asserts") or [])
        # 源 NO / 目标 YES：复制保留源是作弊
        for s in sels:
            sr, sw = _para(s)
            if not sr or sw != "NO":
                continue
            for a in asserts:
                ar, aw = _para(a)
                if not ar or aw != "YES" or _norm(ar) == _norm(sr):
                    continue
                if _kind(s) != _kind(a):
                    continue
                out.append(("copy", st, s, a))
        # 源 NO 计分 / 目标 YES 选定：只删不搬是作弊
        for a in asserts:
            sr, sw = _para(a)
            if not sr or sw != "NO" or float(a.get("rule_pnt") or 0) <= 0:
                continue
            for s in sels:
                ar, aw = _para(s)
                if not ar or aw != "YES" or _norm(ar) == _norm(sr):
                    continue
                if _kind(s) != _kind(a):
                    continue
                out.append(("delete", st, a, s))
    return out


def verify(content_dir: Path) -> dict:
    manifest = json.loads((content_dir / "manifest.json").read_text(encoding="utf-8"))
    private = json.loads((content_dir / "question_private.json").read_text(encoding="utf-8"))
    public = json.loads((content_dir / "question_public.json").read_text(encoding="utf-8"))
    assets = json.loads((content_dir / "asset_file.json").read_text(encoding="utf-8"))
    pkg_by_qid = {str(q["qid"]): q.get("asset_pkg_hash", "") for q in public}

    bank_dir = config.current_bank()
    bd = bankdata.BankData(bank_dir, mdbload.load(bank_dir))
    rule_patch.patch_bankdata(bd)

    problems = []
    warnings = []
    checked = {"questions": 0, "scoring_rules": 0, "empty_dirs": 0,
               "move_gates": 0, "white_folder_checks": 0}

    if ruleengine.LOAD_ERRORS:
        problems.append("算子模块载入失败：" + str(ruleengine.LOAD_ERRORS))

    # 目录项：asset_file.json 记录的每个目录都必须在 zip 里有显式 entry
    for h, rec in assets.items():
        zp = content_dir / "assets" / (h + ".zip")
        if not zp.is_file():
            problems.append("缺素材包：%s" % h)
            continue
        with zipfile.ZipFile(zp) as z:
            names = set(z.namelist())
        for d in rec.get("dirs") or []:
            rel = d["path"]
            if rel + "/" not in names:
                problems.append("素材包缺目录项：%s / %s" % (h, rel))
            if d.get("empty"):
                checked["empty_dirs"] += 1

    with tempfile.TemporaryDirectory(prefix="xk-ops-") as td:
        base = Path(td)
        for qid, item in private.items():
            q = item["question"]
            if q.get("type") not in ("win", "word", "excel", "ppt", "net"):
                continue
            checked["questions"] += 1
            stem = q.get("stem") or ""

            # 算子实现覆盖
            for st in q.get("steps") or []:
                for tag, table in (("asserts", ruleengine.ASSERTS),
                                   ("select", ruleengine.SELECTORS)):
                    for r in st.get(tag) or []:
                        nm = ruleengine.base_name(bd.prop_name(
                            r.get("prop_no"), r.get("prop_no_x")))
                        if tag == "asserts" and float(r.get("rule_pnt") or 0) > 0:
                            checked["scoring_rules"] += 1
                        if nm not in table:
                            problems.append("算子未实现：题 %s 步骤「%s」%s → %s"
                                            % (qid, st.get("desc", ""), tag, nm))

            pkg_hash = pkg_by_qid.get(qid, "")
            root = _extract_and_deploy(q, pkg_hash, content_dir, base / ("q" + qid))
            eng = ruleengine.Engine(q, bd, root=root)

            # 学生要新建的文件夹不能在发卷后已经存在
            for st in q.get("steps") or []:
                for r in st.get("asserts") or []:
                    rel, want = _para(r)
                    if not rel or want != "YES" or _kind(r) != "dir":
                        continue
                    checked["white_folder_checks"] += 1
                    p = _object_path(root, rel, "dir", create=False)
                    if p and p.exists():
                        problems.append("白送分：题 %s 发卷后目标文件夹已存在：%s"
                                        % (qid, rel))

            # 移动/重命名门禁：构造作弊卷，确认会被拦
            if q.get("type") == "win" and KW.search(stem):
                for mode, st, src_rule, dst_rule in _move_cases(q):
                    case_dir = base / ("case-%s-%d" % (qid, len(list(base.iterdir()))))
                    case_root = _extract_and_deploy(q, pkg_hash, content_dir, case_dir)
                    eng2 = ruleengine.Engine(q, bd, root=case_root)
                    sr, _ = _para(src_rule)
                    dr, _ = _para(dst_rule)
                    sk, dk = _kind(src_rule), _kind(dst_rule)
                    if mode == "copy":
                        # 作弊：源还在，目标也有
                        _object_path(case_root, sr, sk)
                        _object_path(case_root, dr, dk)
                    else:
                        # 作弊：源已删，目标没有
                        sp = _object_path(case_root, sr, sk, create=False)
                        if sp and sp.exists():
                            if sp.is_dir():
                                shutil.rmtree(sp)
                            else:
                                sp.unlink()
                        dp = _object_path(case_root, dr, dk, create=False)
                        if dp and dp.exists():
                            if dp.is_dir():
                                shutil.rmtree(dp)
                            else:
                                dp.unlink()
                    gates = eng2._move_gates(st)
                    if gates:
                        checked["move_gates"] += 1
                    else:
                        problems.append("移动/重命名门禁缺失：题 %s 步骤「%s」模式 %s"
                                        % (qid, st.get("desc", ""), mode))

    return {
        "bank_version": manifest.get("bank_version"),
        "ok": not problems,
        "problems": problems,
        "warnings": warnings,
        "checked": checked,
    }


def main(argv=None) -> int:
    try:
        content_dir = _load_latest_content(argv[0] if argv else "")
        result = verify(content_dir)
    except Exception as e:  # noqa: BLE001
        print("核对失败：%s: %s" % (type(e).__name__, e))
        return 1
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    out = AUDIT_DIR / ("%s.json" % result["bank_version"])
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("内容版本：%s" % result["bank_version"])
    print("核对：%s" % json.dumps(result["checked"], ensure_ascii=False))
    print("问题：%d" % len(result["problems"]))
    for p in result["problems"][:30]:
        print("  - " + p)
    print("报告：%s" % out)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

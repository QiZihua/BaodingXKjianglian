# -*- coding: utf-8 -*-
"""本地判分 vs 教师端集中判分对拍（5.2.0 灰度门禁）。

对拍语义：
    · 同一份题库、同一道题；
    · 本地：src/deploy 发卷 → grade_question；
    · 远程：内容包素材 + deploy_hints + 从练习盘差异生成的 answer_snapshot
      → core.services.teacher_grade.grade_now()；
    · 逐字段比较分数、步骤、每个评分点的 ok/label/op/expect/actual/pnt。

用法：
    python tools/diff_remote_grade.py                 # 全部 win/net
    python tools/diff_remote_grade.py --office        # Word/Excel/PPT
    python tools/diff_remote_grade.py 607001 801001   # 指定题号
"""
import base64
import json
import os
import re
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MUTATE = False
TMP = Path(tempfile.mkdtemp(prefix="xk_remote_diff_"))
os.environ["LOCALAPPDATA"] = str(TMP)   # 必须在 import src 之前
sys.path.insert(0, str(ROOT))


def pack_path() -> Path:
    base = ROOT / "data" / "xkpack"
    packs = sorted(base.glob("*.xkpack"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not packs:
        raise SystemExit("找不到 xkpack，请先跑 tools/make_xkpack.py")
    return packs[0]


def init_content():
    from core import content_service as cs
    st = cs.import_xkpack(str(pack_path()))
    if not st.get("version"):
        raise SystemExit("内容导入失败：%s" % st.get("error"))
    return cs


def mutate(q):
    """Word 题改一处正文格式，制造非零得分（对齐 diff_grade 口径）。"""
    if not MUTATE or q.get("type") != "word":
        return
    from src import deploy
    tp = deploy.target_path(q)
    if not tp or not Path(tp).exists():
        return
    try:
        from docx import Document
        doc = Document(str(tp))
        paras = [p for p in doc.paragraphs if p.text.strip()]
        if len(paras) < 2:
            return
        for r in paras[1].runs:
            r.bold = True
            r.italic = True
        doc.save(str(tp))
    except Exception as e:  # noqa: BLE001
        print("（改文档失败：%s）" % e)


def qids_for(kind: str):
    from src import bank
    if kind == "office":
        return [q["id"] for q in bank.all_questions()
                if q.get("type") in ("word", "excel", "ppt")]
    return [q["id"] for q in bank.all_questions()
            if q.get("type") in ("win", "net")]


def make_snapshot(q, public, baseline, version):
    from src import deploy
    root = deploy.q_base(q)
    if not root.exists():
        raise RuntimeError("答题目录不存在：%s" % root)
    base_files = {str(x.get("path", "")).replace("\\", "/"): x.get("sha256")
                  for x in baseline.get("files", [])}
    base_dirs = {str(x.get("path", "")).replace("\\", "/")
                 for x in baseline.get("dirs", [])}

    files, dirs = [], []
    current = {}
    for p in sorted(root.rglob("*"), key=lambda x: str(x)):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            if rel not in base_dirs:
                dirs.append({"path": rel, "op": "add"})
            continue
        if not p.is_file() or p.name.startswith("~$"):
            continue
        data = p.read_bytes()
        import hashlib
        digest = hashlib.sha256(data).hexdigest()
        current[rel] = digest
        op = "" if base_files.get(rel) == digest else ("modify" if rel in base_files else "add")
        if op:
            files.append({"path": rel, "op": op, "sha256": digest,
                          "size": len(data),
                          "content_b64": base64.b64encode(data).decode("ascii")})
    for rel in base_files:
        if rel not in current:
            files.append({"path": rel, "op": "delete", "sha256": "", "size": 0,
                          "content_b64": ""})
    for rel in base_dirs:
        if not (root / rel).is_dir():
            dirs.append({"path": rel, "op": "delete"})
    return {
        "attempt_id": uuid.uuid4().hex,
        "qid": q["id"],
        "type": q.get("type"),
        "klass": "对拍",
        "student": "对拍",
        "host": "diff",
        "bank_version": version,
        "answer": "",
        "files": files,
        "dirs": dirs,
        "client_ts": time.time(),
    }


def local_report(q):
    from src import deploy
    from src.checker import grade_question
    from core.services.report import report_dict
    deploy.ensure_deployed(q)
    tp = deploy.target_path(q)
    op = deploy.original_path(q)
    root = str(deploy.judge_root(q)) if q.get("type") in ("win", "net") else None
    rep = grade_question(q, str(tp) if tp else None,
                         str(op) if op and op.exists() else None, root=root)
    return report_dict(rep, q)


def norm(rep):
    return {
        "qid": rep.get("qid"),
        "subject": rep.get("subject"),
        "total": round(float(rep.get("total") or 0), 3),
        "got": round(float(rep.get("got") or 0), 3),
        "error": rep.get("error") or "",
        "unimplemented": sorted(rep.get("unimplemented") or [], key=lambda x: str(x)),
        "steps": [{
            "desc": s.get("desc", ""),
            "score": round(float(s.get("score") or 0), 3),
            "got": round(float(s.get("got") or 0), 3),
            "checks": [{
                "ok": bool(c.get("ok")), "op": c.get("op", ""),
                "label": c.get("label", ""), "expect": c.get("expect", ""),
                "actual": c.get("actual", ""), "pnt": round(float(c.get("pnt") or 0), 3),
                "sub": c.get("sub"), "group": c.get("group"),
            } for c in s.get("checks", [])],
        } for s in rep.get("steps", [])],
    }


def main():
    global MUTATE
    argv = sys.argv[1:]
    office = "--office" in argv
    MUTATE = "--mutate" in argv
    argv = [x for x in argv if not x.startswith("--")]
    qids = [int(x) for x in argv] or qids_for("office" if office else "winnet")
    print("对拍题号：%s（%s）" % (qids, "Office" if office else "Windows/Net"))
    cs = init_content()
    version = cs.STATE.version
    from src import bank
    from core.services.teacher_grade import grade_now

    fails = []
    for qid in qids:
        q = bank.get_question(qid)
        if not q:
            print("跳过：题库没有 %s" % qid)
            continue
        try:
            public = cs.STATE.public.get(str(qid))
            if not public:
                raise RuntimeError("内容包没有公开题面")
            pkg = public.get("asset_pkg_hash") or ""
            baseline = {}
            if pkg:
                all_assets = json.loads(
                    (cs.STATE.root / version / "asset_file.json").read_text(encoding="utf-8"))
                baseline = all_assets.get(pkg) or {}
            from src import deploy as _deploy
            _deploy.ensure_deployed(q)
            mutate(q)
            local = local_report(q)
            snap = make_snapshot(q, public, baseline, version)
            remote = grade_now(snap)["report"]
            a, b = norm(local), norm(remote)
            if a != b:
                fails.append(qid)
                print("✗ %s  %s/%s → 远程 %s/%s" %
                      (qid, a["got"], a["total"], b["got"], b["total"]))
                for k in a:
                    if a[k] != b.get(k):
                        print("   %s 不一致" % k)
            else:
                print("✓ %s  %s/%s  完全一致的评分点" % (qid, a["got"], a["total"]))
        except Exception as e:  # noqa: BLE001
            fails.append(qid)
            print("✗ %s  %s: %s" % (qid, type(e).__name__, e))

    print("-" * 60)
    print("通过 %d/%d" % (len(qids) - len(fails), len(qids)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""增量内容补丁（xkpack/2）—— 读包、试算差异、应用。

设计要点
    · **只传变化**：补丁包里只放改动过的文件（多为 1~2 个素材 + 两个 json），
      未变的文件沿用基线版本；体积从整包 6MB 级降到几百 KB 级。
    · **基线必须对得上**：patch.json 里写明 base_version，导入时按当前版本校验，
      对不上就明确报错，不允许"糊上去再说"。
    · **应用方式是叠加**：把基线版本目录整体复制到 staging，覆盖补丁里的文件、
      删掉 removes 列出的文件，再用目标版本的 manifest 做严格校验。
      校验通过才落成新版本目录 —— 因此本地永远留着完整版本，回滚才有东西可回。
    · 逐题差异（新增/删除/修改 + 评分点增删改）在这里统一算，前端只负责展示。

包布局：
    patch.json          补丁描述（format/kind/base_version/target_version/removes）
    manifest.json       目标版本的完整 manifest（会被覆盖进新版本目录）
    question_*.json …   仅变更的内容文件
    assets/<hash>.zip   仅变更的素材
"""
from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from pathlib import Path


def _cp():
    from src import contentpack  # 延迟导入：core 包被冻结时也能正常找到
    return contentpack


PATCH_FORMAT = "xk-xkpack/2"
PATCH_DESC = "patch.json"


# --------------------------------------------------------------------------- 读包
def read(path: str | Path) -> dict:
    """解析补丁包，返回 {descriptor, files}（files 已排除 patch.json）。"""
    src = Path(str(path or ""))
    if not src.is_file():
        raise FileNotFoundError("找不到补丁包：%s" % src)
    cp = _cp()
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        if PATCH_DESC not in names:
            raise ValueError("这不是增量补丁（缺 patch.json）")
        desc = json.loads(z.read(PATCH_DESC).decode("utf-8"))
        if str(desc.get("format") or "") != PATCH_FORMAT:
            raise ValueError("补丁格式不支持：%s" % desc.get("format"))
        if str(desc.get("kind") or "") != "patch":
            raise ValueError("补丁 kind 必须是 patch，收到：%s" % desc.get("kind"))
        if not desc.get("base_version") or not desc.get("target_version"):
            raise ValueError("补丁缺 base_version / target_version")
        files: dict[str, bytes] = {}
        for rel in names:
            if rel == PATCH_DESC or rel.endswith("/"):
                continue
            safe = cp.safe_rel(rel)          # 拒绝 zip slip
            files[safe] = z.read(rel)
    if "manifest.json" not in files:
        raise ValueError("补丁里没有目标版本的 manifest.json")
    return {"descriptor": desc, "files": files, "path": str(src)}


# --------------------------------------------------------------------------- 叠加
def overlay(dst: Path, patch: dict) -> None:
    """把一个补丁叠加到已经存在的目录上（不复制基线，供链式补齐连续调用）。"""
    for rel, data in patch["files"].items():
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for rel in patch["descriptor"].get("removes") or []:
        safe = _cp().safe_rel(str(rel))
        p = dst / safe
        try:
            if p.is_file():
                p.unlink()
        except OSError:
            pass
    # 清掉可能残留的 .part（write_json 的临时文件）
    for p in dst.rglob("*.part"):
        try:
            p.unlink()
        except OSError:
            pass


def apply_to(base_dir: Path, patch: dict, dst: Path) -> None:
    """把 base_dir 完整复制到 dst，再叠加补丁的文件、删除 removes。"""
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(base_dir, dst)
    overlay(dst, patch)


# --------------------------------------------------------------------------- 差异
def _assert_sig(st: dict) -> tuple:
    """判定条件签名：规则路径 / 说明 / 目标 / 操作符。

    ★ 只比"文案+分值"会漏掉「判定路径从 A 改成 B」这类规则修订 ——
      0610001 的复制+重命名修复就属于这种，必须能看出来。
    """
    out = []
    for a in st.get("asserts") or []:
        out.append((
            str(a.get("rule_para") or ""),
            str(a.get("rule_cmnt") or ""),
            str(a.get("prop_no") or a.get("prop_id") or ""),
            str(a.get("rule_oper") or ""),
            str(a.get("rule_pnt") or ""),
        ))
    return tuple(out)


def _para_text(value: str) -> str:
    """判定路径的可读形式：规则里是 ``路径//比较符``，老师只需要看路径部分。"""
    v = str(value or "")
    if "//" in v:
        head = v.split("//")[0].strip()
        if head:
            return head
    return v


def _para_diff(sig0: tuple, sig1: tuple) -> list[tuple[str, str]]:
    """把两版判定条件压成 [(旧, 新)]，只保留真正变了的字段。"""
    diffs = []
    for a0, a1 in zip(sig0, sig1):
        for x, y in zip(a0, a1):
            if x != y:
                diffs.append((x, y))
    return diffs


def _steps_of(priv_item: dict) -> list[tuple[str, str, float, tuple]]:
    """把一道题的评分点压成 [(键, 描述, 分值, 断言数)]。

    键优先用 sub 序号：同一个位置的评分点即使改了文案/分值，也算「修改」，
    不会被误报成一删一增（老师看明细时最容易被这种情况吓到）。
    """
    q = (priv_item or {}).get("question") or {}
    out = []
    for idx, st in enumerate(q.get("steps") or [], start=1):
        desc = str(st.get("sub_text") or st.get("desc") or "").strip()
        key = str(st.get("sub") or idx)
        try:
            score = float(st.get("score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        out.append((key, desc, round(score, 2), _assert_sig(st)))
    return out


def _norm(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        return str(value)


def _pub_view(item: dict) -> dict:
    """参与"题目是否被改动"判断的公开字段。"""
    keys = ("title", "stem", "desc", "type", "qtype", "pnt",
            "exam_dir", "answer_dir", "target", "asset_pkg_hash", "options")
    return {k: item.get(k) for k in keys}


_FIELD_LABEL = {
    "title": "标题",
    "stem": "题干",
    "desc": "说明",
    "type": "题型",
    "qtype": "作答形式",
    "pnt": "分值",
    "exam_dir": "考场目录",
    "answer_dir": "答卷目录",
    "target": "目标文件",
    "asset_pkg_hash": "素材包",
    "options": "选项",
    "answer": "答案",
}

# 展示用：太长的值截断，避免一屏塞不下
_TRUNC = 160


def _title_of(item: dict) -> str:
    """列表里给人看的「题名」：优先题干，其次 title。

    题库里 title 经常是「单项选择题」这类类型标签，用它做明细标题
    老师根本认不出是哪道题。
    """
    stem = _short(item.get("stem"))
    if stem:
        return stem
    return _short(item.get("title")) or "（无题干）"


def _short(value) -> str:
    if isinstance(value, (list, tuple)):
        parts = []
        for x in value:
            if isinstance(x, (list, tuple)) and len(x) == 2:
                parts.append("%s. %s" % (x[0], x[1]))
            else:
                parts.append(str(x))
        text = " ｜ ".join(parts)
    else:
        text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ")
    return text if len(text) <= _TRUNC else text[:_TRUNC] + "…"


def diff_dirs(old_root: Path, new_root: Path, limit: int = 200) -> dict:
    """逐题比对两个内容版本目录，产出前端能直接渲染的差异。"""
    cp = _cp()
    old_pub = {str(q["qid"]): q for q in cp.load_json(old_root / "question_public.json")}
    new_pub = {str(q["qid"]): q for q in cp.load_json(new_root / "question_public.json")}
    old_pri = cp.load_json(old_root / "question_private.json") or {}
    new_pri = cp.load_json(new_root / "question_private.json") or {}

    added = sorted(set(new_pub) - set(old_pub), key=lambda x: int(x))
    removed = sorted(set(old_pub) - set(new_pub), key=lambda x: int(x))
    common = sorted(set(old_pub) & set(new_pub), key=lambda x: int(x))

    items: list[dict] = []
    mod_n = 0
    sc_add = sc_del = sc_edit = 0

    for qid in added:
        it = new_pub[qid]
        steps = _steps_of(new_pri.get(qid))
        items.append({
            "qid": int(qid), "code": it.get("no") or it.get("code"),
            "type": it.get("type"), "qtype": it.get("qtype"),
            "title": _title_of(it),
            "change": "add", "fields": [],
            "scores": [{"op": "plus", "text": d, "from": "", "to": "%.1f 分" % s}
                       for _, d, s, _sig in steps],
        })

    for qid in removed:
        it = old_pub[qid]
        steps = _steps_of(old_pri.get(qid))
        items.append({
            "qid": int(qid), "code": it.get("no") or it.get("code"),
            "type": it.get("type"), "qtype": it.get("qtype"),
            "title": _title_of(it),
            "change": "del", "fields": [],
            "scores": [{"op": "minus", "text": d, "from": "%.1f 分" % s, "to": ""}
                       for _, d, s, _sig in steps],
        })

    for qid in common:
        a, b = old_pub[qid], new_pub[qid]
        va, vb = _pub_view(a), _pub_view(b)
        fields = []
        for k, label in _FIELD_LABEL.items():
            if k in va and _norm(va.get(k)) != _norm(vb.get(k)):
                fields.append({"name": label,
                               "old": _short(va.get(k)), "new": _short(vb.get(k))})

        # 选择题/判断题的答案存在 private 里
        qa = ((old_pri.get(qid) or {}).get("question") or {})
        qb = ((new_pri.get(qid) or {}).get("question") or {})
        if _norm(qa.get("answer")) != _norm(qb.get("answer")):
            fields.append({"name": "答案", "old": _short(qa.get("answer")),
                           "new": _short(qb.get("answer"))})
        if _norm(qa.get("judge_rel")) != _norm(qb.get("judge_rel")):
            fields.append({"name": "判定关系", "old": _short(qa.get("judge_rel")),
                           "new": _short(qb.get("judge_rel"))})

        sa = {k: (d, s, sig) for k, d, s, sig in _steps_of(old_pri.get(qid))}
        sb = {k: (d, s, sig) for k, d, s, sig in _steps_of(new_pri.get(qid))}
        scores = []
        for k, (d1, s1, sig1) in sb.items():
            if k not in sa:
                scores.append({"op": "plus", "text": d1, "from": "", "to": "%.1f 分" % s1})
                sc_add += 1
                continue
            d0, s0, sig0 = sa[k]
            if d0 == d1 and s0 == s1 and sig0 == sig1:
                continue
            if s0 != s1:
                # 分值变了：最直观，先报分值
                scores.append({"op": "edit", "text": d1, "from": "%.1f 分" % s0,
                               "to": "%.1f 分" % s1, "was": d0 if d0 != d1 else ""})
            else:
                # 分值没变，是判定条件变了（例如判定路径从 数据.xlsx 改成 统计.xlsx）
                pairs = _para_diff(sig0, sig1)
                if pairs:
                    old_txt = "；".join(
                        _short(_para_text(p[0])) for p in pairs[:2] if p[0]) or "（空）"
                    new_txt = "；".join(
                        _short(_para_text(p[1])) for p in pairs[:2] if p[1]) or "（空）"
                    if len(pairs) > 2:
                        new_txt += " 等 %d 处" % len(pairs)
                else:
                    old_txt, new_txt = "判定条件", "已调整"
                scores.append({"op": "edit", "text": d1, "from": old_txt, "to": new_txt,
                               "was": d0 if d0 != d1 else ""})
            sc_edit += 1
        for k, (d0, s0, _sig0) in sa.items():
            if k not in sb:
                scores.append({"op": "minus", "text": d0, "from": "%.1f 分" % s0, "to": ""})
                sc_del += 1

        if not fields and not scores:
            continue
        mod_n += 1
        if fields:
            change = "mod"
        else:
            change = "score"     # 只改评分口径，题目本身没动
        items.append({
            "qid": int(qid),
            "code": b.get("no") or b.get("code"),
            "type": b.get("type"), "qtype": b.get("qtype"),
            "title": _title_of(b),
            "change": change, "fields": fields, "scores": scores,
        })

    total = len(items)
    return {
        "counts": {
            "added": len(added),
            "removed": len(removed),
            "modified": mod_n,
            "score_added": sc_add,
            "score_removed": sc_del,
            "score_edited": sc_edit,
            "questions_before": len(old_pub),
            "questions_after": len(new_pub),
        },
        "items": items[:limit],
        "truncated": max(0, total - limit),
        "total": total,
    }


# --------------------------------------------------------------------------- 预览 / 应用
def preview(path: str | Path, base_dir: Path) -> dict:
    """在临时目录里试算：不改动任何正式数据。"""
    cp = _cp()
    patch = read(path)
    desc = patch["descriptor"]
    base_version = str(desc.get("base_version") or "")
    target_version = str(desc.get("target_version") or "")
    cur = cp.load_json(base_dir / "manifest.json")
    cur_version = str(cur.get("bank_version") or "")
    if base_version != cur_version:
        raise ValueError(
            "补丁基线不匹配：当前是 %s，补丁要求先升到 %s。请先导入对应的前置补丁。"
            % (cur_version or "（空）", base_version))

    with tempfile.TemporaryDirectory(prefix="xk-patch-preview-") as tmp:
        staging = Path(tmp) / "staging"
        apply_to(base_dir, patch, staging)
        manifest = cp.load_json(staging / "manifest.json")
        if str(manifest.get("bank_version") or "") != target_version:
            raise ValueError("补丁 manifest 的 bank_version 与 patch.json 的 target_version 不一致")
        check = cp.validate_manifest(manifest, staging, strict=True)
        if not check["ok"]:
            raise RuntimeError("补丁校验失败：" + "；".join(check["problems"][:5]))
        diff = diff_dirs(base_dir, staging)

    return {
        "descriptor": {
            "base_version": base_version,
            "target_version": target_version,
            "created_at": desc.get("created_at") or "",
            "note": desc.get("note") or "",
            "removes": len(desc.get("removes") or []),
            "files": len(patch["files"]),
            "size": Path(str(path)).stat().st_size,
            "name": Path(str(path)).name,
        },
        "counts": diff["counts"],
        "items": diff["items"],
        "truncated": diff["truncated"],
        "total": diff["total"],
    }

# -*- coding: utf-8 -*-
"""判分金标回归（P0-2）。

用临时 LOCALAPPDATA + 临时工作目录跑真实 `grade_question`，不依赖教师机、
不污染真实成绩库。用例在 `tests/golden/cases.json`，期望值在
`tests/golden/expected/<题号>_<状态>.json`。

用法：
    python tools/golden_grade.py --record      # 首次录制/题库升级后重录（需人工核对分数）
    python tools/golden_grade.py               # 回归比对（已登记进 test_all.py）
    python tools/golden_grade.py --qid 301001  # 只跑一题

**录制不是免责声明**：录完要抽查 got 是否合理，尤其是 partial 用例必须
0 < got < total，否则说明 mutator 没命中评分点，这条金标没有覆盖部分得分。
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="xk_golden_"))
os.environ["LOCALAPPDATA"] = str(TMP)      # ★ 必须在 import src 之前
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import bank, deploy                 # noqa: E402
from src.checker import grade_question       # noqa: E402

GOLDEN = ROOT / "tests" / "golden"
EXPECTED = GOLDEN / "expected"


# ---------------------------------------------------------------- 答卷改造
def _word_bold_para1(tp, _cfg):
    """301001：正文第一段加粗 + 倾斜（对应题面第 2 条）。"""
    from docx import Document
    doc = Document(str(tp))
    paras = [p for p in doc.paragraphs if p.text.strip()]
    if len(paras) < 2:
        return False
    for run in paras[1].runs:
        run.bold = True
        run.italic = True
    doc.save(str(tp))
    return True


def _excel_rename_sheet(tp, cfg):
    """Excel 题面第 1 条：重命名 Sheet1。"""
    from openpyxl import load_workbook
    wb = load_workbook(str(tp))
    wb.active.title = str(cfg.get("title") or "收费表")
    wb.save(str(tp))
    return True


def _ppt_title_font(tp, cfg):
    """PPT 题：首页标题改字体/字号/颜色。"""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Pt
    prs = Presentation(str(tp))
    shape = prs.slides[0].shapes.title
    if shape is None or not shape.has_text_frame:
        return False
    for para in shape.text_frame.paragraphs:
        for run in para.runs:
            if cfg.get("font"):
                run.font.name = str(cfg["font"])
            if cfg.get("size"):
                run.font.size = Pt(int(cfg["size"]))
            if cfg.get("color"):
                run.font.color.rgb = RGBColor.from_string(str(cfg["color"]))
    prs.save(str(tp))
    return True


MUTATORS = {
    "word_bold_para1": _word_bold_para1,
    "excel_rename_sheet": _excel_rename_sheet,
    "ppt_title_font": _ppt_title_font,
}


def apply_mutator(tp, cfg):
    if not cfg:
        return True
    fn = MUTATORS.get(str(cfg.get("name") or ""))
    if not fn:
        raise SystemExit("未知 mutator：%s" % cfg.get("name"))
    return bool(fn(tp, cfg))


def extract(rep):
    steps = []
    for st in getattr(rep, "steps", []) or []:
        checks = []
        for c in getattr(st, "checks", []) or []:
            if getattr(c, "kind", "") == "sel":
                continue
            checks.append({
                "ok": bool(getattr(c, "ok", False)),
                "label": getattr(c, "label", "") or "",
                "op": getattr(c, "op", "") or "",
                "expect": str(getattr(c, "expect", "") or ""),
                "actual": str(getattr(c, "actual", "") or ""),
            })
        steps.append({
            "desc": getattr(st, "desc", "") or "",
            "score": round(float(getattr(st, "score", 0) or 0), 2),
            "got": round(float(getattr(st, "got", 0) or 0), 2),
            "checks": checks,
        })
    return {
        "total": round(float(rep.total or 0), 2),
        "got": round(float(rep.got or 0), 2),
        "error": getattr(rep, "error", "") or "",
        "steps": steps,
    }


def judge_one(case, state):
    qid = int(case["qid"])
    q = bank.get_question(qid)
    if not q:
        raise RuntimeError("题库里没有这道题：%s" % qid)
    deploy.reset(q)                       # 每个状态都从原始素材重新开始
    tp = deploy.target_path(q)
    name = state if isinstance(state, str) else str(state.get("name") or "empty")
    cfg = None if isinstance(state, str) else state.get("mutator")
    if cfg and not apply_mutator(tp, cfg):
        raise RuntimeError("%s/%s 的答卷改造没生效" % (qid, name))
    op = deploy.original_path(q)
    rep = grade_question(q, str(tp) if tp else None,
                         str(op) if op and op.exists() else None)
    return name, extract(rep)


def diff(got, want, path=""):
    out = []
    for key in ("total", "got", "error"):
        if got.get(key) != want.get(key):
            out.append("%s.%s: got=%r want=%r" % (path, key, got.get(key), want.get(key)))
    gs, ws = got.get("steps") or [], want.get("steps") or []
    if len(gs) != len(ws):
        out.append("%s.steps: got=%d want=%d" % (path, len(gs), len(ws)))
    for i, (g, w) in enumerate(zip(gs, ws)):
        p = "%s.steps[%d]" % (path, i)
        if g.get("got") != w.get("got"):
            out.append("%s.got: got=%r want=%r" % (p, g.get("got"), w.get("got")))
        gc, wc = g.get("checks") or [], w.get("checks") or []
        if len(gc) != len(wc):
            out.append("%s.checks: got=%d want=%d" % (p, len(gc), len(wc)))
        for j, (a, b) in enumerate(zip(gc, wc)):
            for k in ("ok", "label", "op", "expect", "actual"):
                if a.get(k) != b.get(k):
                    out.append("%s.checks[%d].%s: got=%r want=%r" %
                               (p, j, k, a.get(k), b.get(k)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="录制期望值（需人工核对）")
    ap.add_argument("--qid", type=int, default=0, help="只跑指定题号")
    args = ap.parse_args()

    cases = json.loads((GOLDEN / "cases.json").read_text(encoding="utf-8"))["cases"]
    if args.qid:
        cases = [c for c in cases if int(c["qid"]) == args.qid]
    if not cases:
        raise SystemExit("没有匹配的用例")

    EXPECTED.mkdir(parents=True, exist_ok=True)
    failures = []
    total_states = 0
    for case in cases:
        for state in case["states"]:
            name = state if isinstance(state, str) else str(state.get("name") or "empty")
            total_states += 1
            try:
                got_name, actual = judge_one(case, state)
                tag = "%s/%s" % (case["qid"], got_name)
                dest = EXPECTED / ("%s_%s.json" % (case["qid"], got_name))
                if args.record:
                    dest.write_text(json.dumps(actual, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
                    flag = "REC  partial" if name == "partial" and not (
                        0 < actual["got"] < actual["total"]) else "REC"
                    print("  %-5s %-16s got=%s/%s steps=%d" %
                          (flag, tag, actual["got"], actual["total"],
                           len(actual["steps"])))
                else:
                    if not dest.exists():
                        failures.append("%s: 缺少期望值，先跑 --record" % tag)
                        continue
                    want = json.loads(dest.read_text(encoding="utf-8"))
                    problems = diff(actual, want)
                    if problems:
                        failures.append("%s: %s" % (tag, "; ".join(problems[:4])))
                        print("  FAIL  %-16s got=%s want=%s" %
                              (tag, actual["got"], want.get("got")))
                    else:
                        print("  OK    %-16s got=%s/%s" %
                              (tag, actual["got"], actual["total"]))
            except Exception as e:
                failures.append("%s/%s: 判分异常 %r" % (case["qid"], name, e))
        shutil.rmtree(TMP / "XKPractice" / "workspace", ignore_errors=True)

    if failures:
        for f in failures:
            print("  " + f)
        print("FAILED: %d/%d 状态" % (len(failures), total_states))
        return 1
    print("金标全绿：%d 题 / %d 状态" % (len(cases), total_states))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

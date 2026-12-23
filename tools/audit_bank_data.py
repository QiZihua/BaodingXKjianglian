"""题库核心数据体检：题面 / 评分点 / 提示 三者的一致性与可维护性。

只读，不改任何数据。输出：
  1 概览（题量、题型、声明总分、有效评分点总量）
  2 分值不一致（题面声明 qst_pnt != 有效评分点合计）
  3 题面有要求但无评分点（按句）
  4 评分点异常（有分无注释 / 有注释无分 / 参数空 / 同题同名考点）
  5 提示覆盖（hints 点数 vs 有效评分点、sub 覆盖率、缺失）
  6 元数据（难度、知识点号、名称分布）
  7 素材覆盖（Exam/<题号> 与 qst_asw 文件是否落地）

用法：
  .venv\\Scripts\\python.exe tools\\audit_bank_data.py            # 只看概览与问题清单
  .venv\\Scripts\\python.exe tools\\audit_bank_data.py --full      # 打印逐题明细
  .venv\\Scripts\\python.exe tools\\audit_bank_data.py --json out.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
CACHE = BANK / "question.cache.json"
HINTS = BANK / "hints.json"

SENT_RE = re.compile(r"^\s*(\d+)\s*[．.、]\s*(.+)$")
OP_TYPES = {21, 22, 23, 25, 27}  # Windows / Word / Excel / PPT / 因特网


def load() -> tuple[dict, dict]:
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    hints = json.loads(HINTS.read_text(encoding="utf-8"))["questions"]
    return cache, hints


def split_sentences(prm: str) -> list[tuple[int, str]]:
    """按「行首编号 + 全角点」切题面，返回 [(序号, 句子)]。"""
    out: list[tuple[int, str]] = []
    for line in (prm or "").replace("\r\n", "\n").split("\n"):
        m = SENT_RE.match(line)
        if m:
            out.append((int(m.group(1)), m.group(2).strip()))
    return out


def valid_rules(rows: list[dict]) -> list[dict]:
    return [r for r in rows if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]


def main() -> int:
    full = "--full" in sys.argv
    cache, hints = load()
    tables = cache["tables"]
    questions = tables["question"]
    rules: dict[str, list[dict]] = defaultdict(list)
    for r in tables["rule"]:
        rules[str(r["qst_no"])].append(r)

    # 操作题按题型号判定（21 Windows / 22 Word / 23 Excel / 25 PPT / 27 因特网）；
    # 选择题的 qst_asw 存的是答案文本，不能作为判据。
    ops = [q for q in questions if q.get("qst_type") in OP_TYPES]
    ops.sort(key=lambda q: str(q["qst_no"]))

    print("=== 1 概览 ===")
    print(f"题库：{cache.get('bank', {}).get('name', BANK.name)}")
    print(f"question {len(questions)} / rule {len(tables['rule'])} / hints {len(hints)} 题")
    print(f"操作题（有 qst_asw）{len(ops)} 题；题型分布 {dict(Counter(q.get('qst_type') for q in questions))}")
    print(f"题名分布 {dict(Counter(q.get('qst_name') for q in ops))}")
    tot_decl = sum(float(q.get("qst_pnt") or 0) for q in ops)
    tot_valid = sum(float(r["rule_pnt"]) for q in ops for r in valid_rules(rules[str(q["qst_no"])]))
    print(f"题面声明总分 {tot_decl:.0f} / 有效评分点合计 {tot_valid:.0f}")

    print("\n=== 2 分值不一致（声明 != 有效评分点合计）===")
    bad_pnt = []
    for q in ops:
        qid = str(q["qst_no"])
        decl = float(q.get("qst_pnt") or 0)
        s = sum(float(r["rule_pnt"]) for r in valid_rules(rules[qid]))
        if abs(decl - s) > 1e-6:
            bad_pnt.append((qid, decl, s, s - decl))
    print(f"共 {len(bad_pnt)} / {len(ops)} 题")
    for qid, decl, s, d in bad_pnt:
        print(f"  {qid}  声明 {decl:g}  实得 {s:g}  差 {d:+g}")

    print("\n=== 3 题面有要求但无评分点的句子 ===")
    orphan = []
    for q in ops:
        qid = str(q["qst_no"])
        sents = split_sentences(q.get("qst_prm") or "")
        hit = {int(r.get("_sub") or 0) for r in valid_rules(rules[qid])}
        for no, text in sents:
            if no not in hit:
                orphan.append((qid, no, text))
    print(f"共 {len(orphan)} 句（含「题面无编号说明句」，需人工判是否为背景语）")
    for qid, no, text in orphan:
        print(f"  {qid} 第{no}句：{text[:56]}")

    print("\n=== 4 评分点异常 ===")
    no_cmnt = []      # 有分无注释：提示无从生成
    no_pnt = []       # 有注释无分：被当无效点忽略
    empty_para = []   # 有分但判分参数空
    dup_cmnt = []     # 同题同名考点
    for q in ops:
        qid = str(q["qst_no"])
        rows = rules[qid]
        for r in rows:
            pnt = float(r.get("rule_pnt") or 0)
            cmnt = (r.get("rule_cmnt") or "").strip()
            para = (r.get("rule_para") or "").strip()
            if pnt > 0 and not cmnt:
                no_cmnt.append((qid, r.get("rule_no"), pnt, para))
            if pnt <= 0 and cmnt:
                no_pnt.append((qid, r.get("rule_no"), cmnt))
            if pnt > 0 and not para:
                empty_para.append((qid, r.get("rule_no"), cmnt))
        c = Counter((r["rule_cmnt"] or "").strip() for r in valid_rules(rows))
        for name, n in c.items():
            if n > 1:
                dup_cmnt.append((qid, name, n))
    print(f"有分无注释 {len(no_cmnt)} 行 / 有注释无分 {len(no_pnt)} 行 / 有分参数空 {len(empty_para)} 行")
    print(f"同题同名考点 {len(dup_cmnt)} 组（这些题折叠态只能靠序号区分）")
    for row in no_cmnt[:12]:
        print(f"  无注释 {row}")
    for row in empty_para[:12]:
        print(f"  参数空 {row}")
    for qid, name, n in dup_cmnt:
        print(f"  同名 {qid} 「{name}」x{n}")

    print("\n=== 5 提示覆盖 ===")
    miss_hint = [str(q["qst_no"]) for q in ops if str(q["qst_no"]) not in hints]
    no_sub, bad_set, ok_set = [], [], 0
    for q in ops:
        qid = str(q["qst_no"])
        if qid not in hints:
            continue
        pts = hints[qid]["points"]
        valid = valid_rules(rules[qid])
        a = Counter((p["target"].strip(), round(float(p["pnt"]), 1)) for p in pts)
        b = Counter((r["rule_cmnt"].strip(), round(float(r["rule_pnt"]), 1)) for r in valid)
        if a == b:
            ok_set += 1
        else:
            bad_set.append((qid, len(pts), len(valid), a - b, b - a))
        ns = sum(1 for p in pts if not (p.get("sub") or "").strip())
        if ns:
            no_sub.append((qid, len(pts), ns))
    print(f"无提示的题 {len(miss_hint)}；提示点集与有效评分点集一致 {ok_set} 题；不一致 {len(bad_set)} 题")
    print(f"带 sub（题面句）覆盖不足的题 {len(no_sub)}")
    for row in miss_hint:
        print(f"  缺提示 {row}")
    for qid, np_, nr, only_p, only_r in bad_set:
        print(f"  不一致 {qid} points={np_} rules={nr} points多={dict(only_p)} rules多={dict(only_r)}")
    for qid, tot, ns in no_sub:
        print(f"  sub 缺 {qid} {ns}/{tot}")

    print("\n=== 6 元数据 ===")
    lvl = Counter(q.get("qst_lvl") for q in ops)
    kn = sum(1 for q in ops if not str(q.get("knowledge_no") or "").strip())
    print(f"难度分布 {dict(sorted(lvl.items(), key=lambda kv: (kv[0] is None, kv[0])))}")
    print(f"知识点号为空 {kn} 题；课程号分布 {dict(Counter(q.get('crs_no') for q in ops))}")

    print("\n=== 7 素材覆盖 ===")
    exam = BANK / "Exam"
    miss_dir, miss_file = [], []
    for q in ops:
        qid = str(q["qst_no"])
        d = exam / qid
        if not d.is_dir():
            miss_dir.append(qid)
            continue
        asw = (q.get("qst_asw") or "").strip().replace("\\", "/")
        if asw and not (d / asw).is_file() and not (d / asw.replace(" ", "")).is_file():
            # 大小写不敏感兜底
            low = {p.relative_to(d).as_posix().lower() for p in d.rglob("*") if p.is_file()}
            if asw.lower() not in low:
                miss_file.append((qid, asw))
    print(f"Exam 下无题号目录 {len(miss_dir)}；目录在但 qst_asw 文件找不到 {len(miss_file)}")
    for qid in miss_dir:
        print(f"  无目录 {qid}")
    for qid, asw in miss_file:
        print(f"  文件缺 {qid} -> {asw}")

    if full:
        print("\n=== 逐题明细 ===")
        print(f"{'题号':<10}{'名':<6}{'声明':>5}{'有效':>5}{'点数':>5}{'句数':>5}{'提示':>5}{'sub缺':>6}{'同名':>5}{'无判据句':>9}")
        for q in ops:
            qid = str(q["qst_no"])
            decl = float(q.get("qst_pnt") or 0)
            valid = valid_rules(rules[qid])
            s = sum(float(r["rule_pnt"]) for r in valid)
            sents = split_sentences(q.get("qst_prm") or "")
            hit = {int(r.get("_sub") or 0) for r in valid}
            orph = sum(1 for no, _ in sents if no not in hit)
            pts = hints.get(qid, {}).get("points", [])
            ns = sum(1 for p in pts if not (p.get("sub") or "").strip())
            dup = sum(1 for _, n in Counter((r["rule_cmnt"] or "").strip() for r in valid).items() if n > 1)
            print(f"{qid:<10}{str(q.get('qst_name'))[:4]:<6}{decl:>5g}{s:>5g}{len(valid):>5}{len(sents):>5}{len(pts):>5}{ns:>6}{dup:>5}{orph:>9}")

    if "--json" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--json") + 1])
        out.write_text(json.dumps({
            "bad_pnt": bad_pnt,
            "orphan": orphan,
            "no_cmnt": no_cmnt,
            "no_pnt": no_pnt,
            "empty_para": empty_para,
            "dup_cmnt": dup_cmnt,
            "miss_hint": miss_hint,
            "bad_set": [[q, a, b, {str(k): v for k, v in c.items()}, {str(k2): v2 for k2, v2 in d.items()}]
                        for q, a, b, c, d in bad_set],
            "no_sub": no_sub,
            "miss_dir": miss_dir,
            "miss_file": miss_file,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nJSON 已写 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

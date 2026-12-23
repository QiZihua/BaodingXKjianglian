"""把判分参数里的"值"翻译成学生看得懂的词（题库自带枚举字典，别自己编）。

题库 ``question.cache.json`` 的 ``prop_para`` 表里，每个算子每一步都有
``prop_label``（这一步要填什么）和 ``fill_list``（可选值 → 中文名），例如：

    prop=23033 step3  EXCEL单元格填充色颜色索引值  list=5//蓝色//3//红色//10//绿色//6//黄色…

所以「选颜色」不该只写"选颜色"——参数里明明写着 10，学生需要看到"绿色"。
同理 22022 段落对齐（0 居左/1 居中/2 居右/3 两端/4 分散）。

**这些字典是题库一手数据，不是我们总结的**，跟着题库走才不会说错。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "题库" / "2026保定信息技术全抽题库" / "question.cache.json"

_DICT: dict[tuple[str, int], dict[str, str]] | None = None
_LABEL: dict[tuple[str, int], str] | None = None


def _load() -> None:
    global _DICT, _LABEL
    if _DICT is not None:
        return
    _DICT, _LABEL = {}, {}
    try:
        rows = json.loads(CACHE.read_text(encoding="utf-8"))["tables"]["prop_para"]
    except Exception:
        return
    for r in rows:
        prop = str(r.get("prop_no") or "").strip()
        try:
            step = int(r.get("step_no") or 0)
        except (TypeError, ValueError):
            continue
        if not prop or not step:
            continue
        _LABEL[(prop, step)] = str(r.get("prop_label") or "").strip()
        raw = str(r.get("fill_list") or "").strip()
        if not raw:
            continue
        parts = [p.strip() for p in raw.split("//")]
        pairs = {}
        for i in range(0, len(parts) - 1, 2):
            pairs[parts[i]] = parts[i + 1]
        if pairs:
            _DICT[(prop, step)] = pairs


def label_of(prop: str, step: int) -> str:
    _load()
    return (_LABEL or {}).get((str(prop), step), "")


def name_of(prop: str, step: int, value: str) -> str:
    """``23033`` 第 3 步填 ``10`` → "绿色"；查不到返回空串。"""
    _load()
    return (_DICT or {}).get((str(prop), step), {}).get(str(value).strip(), "")


def steps_of(prop: str) -> list[int]:
    _load()
    return sorted({s for (p, s) in (_DICT or {}) if p == str(prop)})


def segments(para: str) -> list[str]:
    return [p.strip() for p in str(para or "").split("//")]


def color_name(prop: str, para: str) -> str:
    """在参数里找"颜色"那一步的值并翻译；找不到返回空串。

    颜色类算子的命名里都带"颜色/填充色/文字颜色"，直接按 label 命中，
    不硬编码 step 号（不同算子把颜色放在第 1 或第 3 步）。
    """
    segs = segments(para)
    for step in range(1, len(segs) + 1):
        lab = label_of(prop, step)
        if not lab:
            continue
        if "颜色" in lab or "填充色" in lab:
            nm = name_of(prop, step, segs[step - 1])
            if nm:
                return nm
    return ""


def enum_name(prop: str, para: str) -> str:
    """参数里唯一一步带枚举字典时，直接把值翻成中文名（用于对齐方式等）。"""
    segs = segments(para)
    hits: list[str] = []
    for step in range(1, len(segs) + 1):
        nm = name_of(prop, step, segs[step - 1])
        if nm:
            hits.append(nm)
    return hits[-1] if len(hits) == 1 else ""

# -*- coding: utf-8 -*-
"""评分结果的**展示层**计算（无界面依赖，Tk 与 Qt 两端共用）。

原来这几个函数写在 Tk 主界面 ``src/ui/app.py`` 里，学生端迁 Qt 后 Qt 版也要用；
分成两份迟早会漂移（改了这头忘了那头，两边报告长得不一样），
所以抽到这里：**只依赖标准库**，两端都从这里取。

★ 搬运时逐字复制，行为一点没变 —— 报告文案属于"显示内容"，不许改。
"""
import re


def sub_blocks(steps):
    """把评分明细按**题面小题**归并，供"评分详情"分条显示。

    官方 rule 表只有考点、没有小题，判分的执行单元（选定→断言）也可能把两个
    小题的考点装进同一步，所以这里在**展示层**按考点的 ``sub`` 标记归并。
    返回 [(小题号, 题面原文, [检查项…], 满分, 得分), …]；题面结构不认识时返回
    None，调用方退回"逐步骤"显示。

    得分按**备选组**（``group``）取最大值累加，与判分口径一致（一组只算一个）。
    """
    first_sub = {}        # 备选组 → 它归属的小题（一组只归一处，避免重复计分）
    order, blocks = [], {}
    for st in steps:
        for c in st.checks:
            if getattr(c, "kind", "") == "sel" or c.sub is None:
                continue
            sub = first_sub.setdefault(c.group, c.sub)
            b = blocks.get(sub)
            if b is None:
                b = blocks[sub] = {"text": c.sub_text, "groups": {}}
                order.append(sub)
            b["groups"].setdefault(c.group, []).append(c)
    if not order:
        return None
    out = []
    for sub in order:
        b = blocks[sub]
        full = sum(max((x.pnt for x in g), default=0.0) for g in b["groups"].values())
        got = sum(max((x.pnt for x in g if x.ok), default=0.0)
                  for g in b["groups"].values())
        checks = [x for g in b["groups"].values() for x in g]
        out.append((sub, b["text"], checks, full, got))
    return out


def failed_of(rep):
    """判分报告 → ``(failed_ops, failed_items)``。

    ``failed_ops`` 是扁平的算子名列表，给**旧版教师端**用（兼容，别删）。
    ``failed_items`` 带**小题号与考点中文名**，教师端的
    「题目 → 小题 → 考点」三级薄弱考点排行全靠它 —— 只有算子名的话，
    老师看到的是一串 `文本块-文本块BOLD`，根本没法讲评。

    定位类（``kind=="sel"``）不计分也不是考点，两个列表都不进。
    """
    ops, items = [], []
    for st in rep.steps:
        step_sub = getattr(st, "sub", None)
        step_text = getattr(st, "sub_text", "") or ""
        for c in st.checks:
            if c.ok or getattr(c, "kind", "") == "sel":
                continue
            op = (getattr(c, "op", "") or "").strip()
            if not op:
                continue
            ops.append(op)
            sub = step_sub if step_sub is not None else getattr(c, "sub", None)
            try:
                sub = int(sub) if sub is not None else None
            except Exception:
                sub = None
            text = getattr(c, "sub_text", "") or step_text
            items.append({
                "op": op,
                "label": (getattr(c, "label", "") or op).strip(),
                "sub": sub,
                # ★ 7.1.0：评分点身份。rid=官方 rule_id，prop=算子编号。
                #   教师端错题/学情按它聚合，提示按它取路径；老数据缺这两项时
                #   解析侧回落到 label，兼容不破。
                "rid": int(getattr(c, "rule_id", 0) or 0),
                "prop": (getattr(c, "prop_no", "") or "").strip(),
                # 题面原文可能是一整段（带 HTML），教师端表格放不下，这里先压平
                "sub_text": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()[:60],
            })
    return ops, items


def qtitle(q, n=40):
    """题面短标题（上报给教师端，让老师知道"是哪道题"）。"""
    s = re.sub(r"<[^>]+>", " ", q.get("stem") or "")
    s = " ".join(s.split())
    return s[:n]


def check_lines(checks):
    """检查项的展示行（定位类不展示——它不计分，只会干扰阅读）。"""
    lines = []
    for c in checks:
        if getattr(c, "kind", "") == "sel":
            continue
        lines.append((f"       {'√' if c.ok else '×'} {c.label or c.op}\n",
                      "ok" if c.ok else "bad"))
        if c.expect or c.actual:
            lines.append((f"  期望 {c.expect}\n", "dim"))
            lines.append((f"  实际 {c.actual} {c.note}\n", "dim"))
    return lines

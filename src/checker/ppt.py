# -*- coding: utf-8 -*-
"""PPT(pptx) 判分算子。

高风险算子（动画/切换/渐变背景/图片阴影）采用"结构存在性"的宽松判定，
并在 actual 字段里回吐真实 XML 片段，便于用真实标准答案校准后收紧判据。
"""
import os
from pptx import Presentation
from .common import CheckResult, norm_color, size_match, ratio_ok

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

ANIM_FILTER = {"飞入": "fly", "擦除": "wipe", "出现": "appear", "淡出": "fade",
               "随机线条": "randomBar", "推进": "push", "盒状": "box", "菱形": "diamond",
               "棋盘": "checkerboard", "溶解": "dissolve", "劈裂": "split",
               "缩放": "zoom", "旋转": "rotate", "弹跳": "bounce"}

TRANSITION = {"随机线条": "randomBar", "推进": "push", "溶解": "dissolve",
              "淡出": "fade", "分割": "split", "擦除": "wipe", "覆盖": "cover",
              "盒状": "box", "菱形": "diamond", "百叶窗": "blinds", "平移": "push"}

DIR_ALIAS = {"底部": "b", "顶部": "t", "左侧": "l", "右侧": "r",
             "水平": "horz", "垂直": "vert"}


class PptCtx:
    def __init__(self, path, original_path=None):
        self.prs = Presentation(path)
        self.orig = Presentation(original_path) if original_path else None

    def slide(self, n):
        slides = self.prs.slides
        if 1 <= n <= len(slides):
            return slides[n - 1]
        # 题目里若含 delete_slide，被删页之后的索引会整体前移一位。
        # 当指定页不存在时，回退到前一页（仅容忍"前面少了一页"的情况），
        # 否则做对删除前的操作也会被误判为"无该幻灯片"。
        if n > 1 and 1 <= n - 1 <= len(slides):
            return slides[n - 2]
        return None


def _iter_text_shapes(shapes):
    """递归遍历形状（含组合形状内部的子形状）。"""
    for sh in shapes:
        yield sh
        if sh.shape_type is not None and "GROUP" in str(sh.shape_type).upper():
            inner = getattr(sh, "shapes", None)
            if inner is not None:
                for sub in _iter_text_shapes(inner):
                    yield sub


def _shape_text(sh):
    """形状的文字：文本框取 text_frame，表格拼接单元格文字。"""
    try:
        if sh.has_text_frame:
            return sh.text_frame.text
    except Exception:
        pass
    try:
        if getattr(sh, "has_table", False) and sh.has_table:
            return "\n".join(
                cell.text for row in sh.table.rows for cell in row.cells)
    except Exception:
        pass
    return ""


def _shape_texts(slide):
    out = []
    for sh in _iter_text_shapes(slide.shapes):
        if sh.has_text_frame or getattr(sh, "has_table", False):
            out.append((sh, _shape_text(sh)))
    return out


def _find_shape_by_text(slide, text):
    for sh, t in _shape_texts(slide):
        if text and text in t:
            return sh
    return None


def _font_names(run):
    """取 run 的字体名候选（latin/ea/cs）。

    python-pptx 的 `font.name` 只读 `a:latin`；WPS 设置中文字体时常只写
    `a:ea`（东亚字体），此时会读到 None，导致"设了黑体却判 0 分"。
    这里把三种 typeface 都取出来，任一匹配即视为符合。
    """
    names = []
    f = run.font
    try:
        if f.name:
            names.append(f.name)
    except Exception:
        pass
    try:
        rPr = run._r.find(A + "rPr")
    except Exception:
        rPr = None
    if rPr is not None:
        for tag in ("latin", "ea", "cs"):
            el = rPr.find(A + tag)
            if el is not None and el.get("typeface"):
                names.append(el.get("typeface"))
    # 兜底：字体写在文本框默认格式 defRPr / lstStyle 上（先设格式再输入文字）
    if not names:
        for anc in (run._r.getparent(), run._r.getparent().getparent()
                    if run._r.getparent() is not None else None):
            if anc is None:
                continue
            for el in anc.iter(A + "defRPr"):
                for tag in ("latin", "ea", "cs"):
                    t = el.find(A + tag)
                    if t is not None and t.get("typeface"):
                        names.append(t.get("typeface"))
            if names:
                break
    # 去重保序
    out, seen = [], set()
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _run_props_ok(shape, props):
    """检查 shape 内 run 的字体属性满足比例。"""
    runs = []
    try:
        if shape.has_text_frame:
            runs = [r for p in shape.text_frame.paragraphs for r in p.runs
                    if r.text.strip()]
    except Exception:
        runs = []
    if not runs and getattr(shape, "has_table", False):
        try:
            runs = [r for row in shape.table.rows for cell in row.cells
                    for p in cell.text_frame.paragraphs for r in p.runs
                    if r.text.strip()]
        except Exception:
            runs = []
    hit, total, sample = 0, 0, ""
    for r in runs:
        total += 1
        f = r.font
        names = _font_names(r)
        ok = True
        if props.get("name"):
            ok = ok and any(props["name"] in (n or "") for n in names)
        if props.get("size_pt") is not None:
            sz = f.size.pt if f.size else None
            ok = ok and size_match(sz, props["size_pt"], 0.8)
        if props.get("color"):
            try:
                ok = ok and norm_color(f.color.rgb) == props["color"]
            except Exception:
                ok = False
        if props.get("bold") is not None:
            ok = ok and bool(f.bold) == bool(props["bold"])
        if props.get("italic") is not None:
            ok = ok and bool(f.italic) == bool(props["italic"])
        hit += 1 if ok else 0
        nm = "/".join(names) if names else (f.name or "")
        sample = sample or f"{nm}/{f.size.pt if f.size else None}"
    return ratio_ok(hit, total, 0.8) if total else False, f"{hit}/{total} 符合 {sample}"


def _picture_names(slide):
    """取该页所有图片的文件名（media 文件名 + shape 记录名）。

    注意：Office/WPS 会把插入的图片重命名成 imageN.xxx，原始文件名通常丢失，
    所以文件名只作为弱证据，核心判据是"该页确实新增了图片"。
    """
    names = []
    rels = slide.part.rels
    for blip in slide._element.iter(A + "blip"):
        rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
        if rid and rid in rels:
            try:
                names.append(os.path.basename(str(rels[rid].target_part.partname)))
            except Exception:
                pass
    for sh in slide.shapes:
        try:
            names.append(os.path.basename(sh.image.filename or ""))
        except Exception:
            pass
    return [n for n in names if n]


def check_picture(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.picture", c.get("file", ""), "无该幻灯片")
    want = (c.get("file") or "").lower()
    stem = os.path.splitext(want)[0]
    names = _picture_names(sl)
    if not names:
        return CheckResult(False, "ppt.picture", c.get("file", ""), "该页无图片")
    for n in names:
        if want and (n.lower() == want or stem in n.lower()):
            return CheckResult(True, "ppt.picture", c.get("file", ""), n)
    # 文件名被 Office 重命名，退化为"该页确有图片"判定
    return CheckResult(True, "ppt.picture", c.get("file", ""),
                       f"该页有图片（{','.join(names[:2])}，文件名已被引擎重命名）")


def _animations(slide):
    """收集该页所有动画：[(kind, dir_hint, spids, tag)]

    PowerPoint 的动画在 OOXML 里有多种载体，只查 p:animEffect 会漏判：
      · p:animEffect  → 擦除/出现/盒状/菱形…（带 filter 属性）
      · p:animMotion  → 飞入（沿路径移动，filter 为空，方向在 path 里）
      · p:anim        → 飞入/缩放（属性动画，靠 attrName 判断）
      · p:animRot     → 旋转
    因此对 filter 为空的情况按载体与 attrName 反推动画类型。
    """
    out = []
    for el in slide._element.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("animEffect", "anim", "animMotion", "animRot", "animScale"):
            continue
        kind = (el.get("filter") or "").lower()
        attr = [a.text or "" for a in el.iter() if a.tag.split("}")[-1] == "attrName"]
        if not kind:
            if tag == "animMotion" or any("ppt_x" in a or "ppt_y" in a for a in attr):
                kind = "fly"
            elif tag == "animScale" or any("ppt_w" in a or "ppt_h" in a for a in attr):
                kind = "zoom"
            elif tag == "animRot":
                kind = "spin"
        d = (el.get("subtype") or el.get("dir") or "").lower()
        spids = {s.get("spid") for s in el.iter()
                 if s.tag.split("}")[-1] == "spTgt" and s.get("spid")}
        out.append((kind, d, spids, tag))
    return out


def _target_shape_ids(slide, c):
    """题目指定的动画对象（文字 / 图片）对应的 shape id。"""
    ids = set()
    tt = c.get("target_text")
    if tt:
        sh = _find_shape_by_text(slide, tt)
        if sh is not None:
            ids.add(str(sh.shape_id))
    if (c.get("target") or "") == "picture":
        for sh in slide.shapes:
            try:
                if sh.image is not None:
                    ids.add(str(sh.shape_id))
            except Exception:
                continue
    return ids


def check_animation(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.animation", str(c.get("effect")), "无该幻灯片")
    want_txt = (c.get("effect") or "").strip()
    want_keys = {k.lower() for k in
                 (ANIM_FILTER.get(want_txt), want_txt) if k}
    anims = _animations(sl)
    if not anims:
        return CheckResult(False, "ppt.animation", f"{want_txt} 自{c.get('dir')}",
                           "该页未检测到任何动画")

    # 只认作用在题面指定对象上的动画；定位不到时退化为整页判定
    tid = _target_shape_ids(sl, c)
    if tid:
        exact = [a for a in anims if a[2] & tid]
        if exact:
            anims = exact

    type_ok = [(k, d, sp, t) for (k, d, sp, t) in anims
               if not want_keys or any(w == k or (w and w in k) for w in want_keys)]
    if type_ok:
        # 方向仅作参考（各版本 dir/path 写法差异大），不作为否决条件
        kind, d, _, tag = type_ok[0]
        return CheckResult(True, "ppt.animation", f"{want_txt} 自{c.get('dir')}",
                           f"{kind or tag}（{tag}）方向={d or '未标注'}")
    actual = ",".join(f"{k or t}/{d}" for k, d, _, t in anims[:4])
    return CheckResult(False, "ppt.animation", f"{want_txt} 自{c.get('dir')}",
                       f"未找到该动画；实际：{actual}")


def check_textbox(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.textbox", c.get("text", ""), "无该幻灯片")
    text = c.get("text")
    shape = None
    if text:
        shape = _find_shape_by_text(sl, text)
    if shape is None and c.get("scope") == "title":
        title = sl.shapes.title
        if title is not None and (not text or text in _shape_text(title)):
            shape = title
    if shape is None:
        texts = [_shape_text(sh)[:12] for sh, _ in _shape_texts(sl)]
        return CheckResult(False, "ppt.textbox", text or "标题",
                           "未找到；现有 " + "｜".join(texts))
    if c.get("props"):
        ok, note = _run_props_ok(shape, c["props"])
        return CheckResult(ok, "ppt.textbox", f"{text} {c.get('props')}", note)
    return CheckResult(True, "ppt.textbox", text or "标题", "已找到文本框")


def _slide_no_from_rid(sl, rid):
    """把超链接的 r:id 解析成目标幻灯片页码。"""
    rels = sl.part.rels
    rel = rels[rid] if rid in rels else None
    if rel is None:
        return None
    part = getattr(rel, "target_part", None)
    cand = str(part.partname) if part is not None else str(getattr(rel, "target_ref", "") or "")
    import re as _re
    m = _re.search(r"slide(\d+)\.xml", cand)
    return int(m.group(1)) if m else None


def check_hyperlink(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.hyperlink", str(c.get("text")), "无该幻灯片")
    shape = _find_shape_by_text(sl, c.get("text", ""))
    if shape is None:
        return CheckResult(False, "ppt.hyperlink", f"“{c.get('text')}”超链接", "未找到该文字")
    target = None
    # ① 形状级超链接（选中整个文本框/形状插入超链接）
    try:
        ca = shape.click_action
        if ca is not None and ca.target_slide is not None:
            for i, s in enumerate(ctx.prs.slides, 1):
                if s is ca.target_slide:
                    target = i
                    break
    except Exception:
        target = None
    # ② 文字级超链接（选中若干文字插入超链接 → 落在 a:rPr/a:hlinkClick）
    #    Office 写入 <a:hlinkClick r:id="rIdN" action="ppaction://hlinksldjump"/>，
    #    关系目标为 slideK.xml；这里逐个 hlinkClick 解析，任一命中即算。
    if target is None:
        rid_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        for hl in shape._element.iter(A + "hlinkClick"):
            rid = hl.get(rid_attr)
            if rid:
                n = _slide_no_from_rid(sl, rid)
                if n is not None:
                    target = n
                    break
    # ③ 少数实现把关系挂在幻灯片部件上（内置 rels）
    want = c.get("to_slide")
    ok = target is not None and (want is None or target == want)
    return CheckResult(ok, "ppt.hyperlink", f"“{c.get('text')}”→第{want}张",
                       f"实际指向第{target}张")


def check_bg(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.bg", str(c.get("color")), "无该幻灯片")
    got = None
    try:
        fill = sl.background.fill
        if fill.type is not None and str(fill.type) == "MSO_FILL_TYPE.SOLID (1)":
            got = norm_color(fill.fore_color.rgb)
    except Exception:
        pass
    if got is None:
        xml = str(sl._element.xml)
        import re as _re
        m = _re.search(r'srgbClr val="([0-9A-Fa-f]{6})"', xml)
        if m:
            got = norm_color(m.group(1))
    return CheckResult(got == c.get("color"), "ppt.bg", str(c.get("color")), str(got))


def check_bg_gradient(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.bg_gradient", str(c.get("preset")), "无该幻灯片")
    xml = str(sl._element.xml)
    ok = "gradFill" in xml and ("p:bg" in xml or "bgPr" in xml)
    return CheckResult(ok, "ppt.bg_gradient", f"渐变 {c.get('preset')}",
                       "检测到渐变填充" if ok else "未检测到渐变背景")


def _local(tag):
    return tag.split("}")[-1]


def _transition_el(slide):
    """取该页的切换元素，兼容 Office 2010+ 的 mc:AlternateContent 包裹。

    Office 2010 及以后写"溶解"等新效果时，会把切换放进：
        <mc:AlternateContent><mc:Choice Requires="p14">
            <p:transition ...><p14:dissolve/></p:transition>
        </mc:Choice><mc:Fallback>
            <p:transition ...><p:dissolve/></p:transition>
        </mc:Fallback></mc:AlternateContent>
    旧实现只用 find(P+"transition") 找直接子元素，于是永远"无切换"（bug 收集：PPT30）。
    """
    root = slide._element
    el = root.find(P + "transition")
    if el is not None:
        return el
    for e in root.iter(P + "transition"):     # 含 mc:Choice / mc:Fallback 内部
        return e
    return None


def check_transition(ctx, c):
    want = TRANSITION.get(c.get("effect"), (c.get("effect") or "").lower())
    slides = list(ctx.prs.slides)
    targets = slides if c.get("scope") == "all" else (
        [ctx.slide(c.get("slide", 1))] if ctx.slide(c.get("slide", 1)) else [])
    if not targets:
        return CheckResult(False, "ppt.transition", str(c.get("effect")), "无幻灯片")
    hit, total, sample = 0, 0, ""
    for sl in targets:
        total += 1
        el = _transition_el(sl)
        if el is None:
            sample = sample or "无切换"
            continue
        names = [_local(ch.tag) for ch in el]
        good = want in names if want else bool(names)
        sub = None
        if good and c.get("dir"):
            want_dir = DIR_ALIAS.get(c["dir"], c["dir"])
            sub = next((ch for ch in el if _local(ch.tag) == want), None)
            attr = sub.get("dir") if sub is not None else None
            if attr and want_dir.lower() not in attr.lower():
                good = False
        hit += 1 if good else 0
        if not sample:
            sub = sub if sub is not None else next(
                (ch for ch in el if _local(ch.tag) == want), None)
            sample = ",".join(names[:3]) + (f"/dir={sub.get('dir')}"
                                            if sub is not None and sub.get("dir") else "")
    return CheckResult(ratio_ok(hit, total, 0.99) if total else False,
                       "ppt.transition", f"{c.get('effect')} {c.get('dir') or ''}",
                       f"{hit}/{total} 页符合，实际 {sample}")


def check_insert_slide(ctx, c):
    now = len(ctx.prs.slides)
    if ctx.orig is not None:
        base = len(ctx.orig.slides)
        ok = now == base + 1
        note = f"原{base}页，现{now}页"
    else:
        ok = bool(c.get("text")) and any(
            c["text"] in (sh.text_frame.text if sh.has_text_frame else "")
            for sl in ctx.prs.slides for sh in sl.shapes)
        note = f"现有{now}页（无原始素材，按内容判定）"
    if ok and c.get("text"):
        found = any(c["text"] in (sh.text_frame.text if sh.has_text_frame else "")
                    for sl in ctx.prs.slides for sh in sl.shapes)
        ok = found
        note += f"，新页文字={'有' if found else '无'}"
    return CheckResult(ok, "ppt.insert_slide", f"第{c.get('after')}页后插入新页", note)


def check_delete_slide(ctx, c):
    now = len(ctx.prs.slides)
    if ctx.orig is None:
        return CheckResult(False, "ppt.delete_slide", f"删除第{c.get('slide')}页",
                           f"现有{now}页（缺原始素材无法比对）")
    base = len(ctx.orig.slides)
    return CheckResult(now == base - 1, "ppt.delete_slide", f"删除第{c.get('slide')}页",
                       f"原{base}页，现{now}页")


def check_table(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.table", f"{c.get('rows')}×{c.get('cols')}", "无该幻灯片")
    for sh in sl.shapes:
        if sh.has_table:
            t = sh.table
            ok = (not c.get("rows") or len(t.rows) == c["rows"]) and \
                 (not c.get("cols") or len(t.columns) == c["cols"])
            return CheckResult(ok, "ppt.table", f"{c.get('rows')}行{c.get('cols')}列",
                               f"实际{len(t.rows)}行{len(t.columns)}列")
    return CheckResult(False, "ppt.table", f"{c.get('rows')}×{c.get('cols')}", "该页无表格")


def check_picture_effect(ctx, c):
    sl = ctx.slide(c.get("slide", 1))
    if sl is None:
        return CheckResult(False, "ppt.picture_effect", str(c.get("effect")), "无该幻灯片")
    xml = str(sl._element.xml)
    ok = "outerShdw" in xml
    return CheckResult(ok, "ppt.picture_effect", "阴影-外部-居中偏移",
                       "检测到外部阴影" if ok else "未检测到阴影效果")


OPS = {
    "ppt.picture": check_picture,
    "ppt.animation": check_animation,
    "ppt.textbox": check_textbox,
    "ppt.hyperlink": check_hyperlink,
    "ppt.bg": check_bg,
    "ppt.bg_gradient": check_bg_gradient,
    "ppt.transition": check_transition,
    "ppt.insert_slide": check_insert_slide,
    "ppt.delete_slide": check_delete_slide,
    "ppt.table": check_table,
    "ppt.picture_effect": check_picture_effect,
}


def dispatch(ctx, c):
    fn = OPS.get(c.get("op"))
    if fn is None:
        return CheckResult(False, c.get("op", "?"), "", "未实现的算子")
    try:
        return fn(ctx, c)
    except Exception as e:
        return CheckResult(False, c.get("op", "?"), "", f"判分异常：{e}")

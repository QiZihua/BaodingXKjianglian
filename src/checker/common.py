# -*- coding: utf-8 -*-
"""判分公共结构、颜色/单位归一化与容差比较。"""
from dataclasses import dataclass, field
from typing import Any

TWIPS_PER_PT = 20.0
EMU_PER_CM = 360000.0
TWIPS_PER_CM = 567.0


@dataclass
class CheckResult:
    ok: bool
    op: str = ""
    expect: str = ""
    actual: str = ""
    note: str = ""
    kind: str = ""           # "sel" = 定位到哪（不计分，界面不展示）
    label: str = ""          # 展示名（官方考点说明）；为空时界面用 op
    pnt: float = 0.0         # 该考点分值
    # ★ 7.1.0：评分点身份。官方 rule 表的主键，题库内稳定；整个
    #   「题库 → 判分明细 → 错题 → 学情热点 → 操作提示」链路都靠它对齐，
    #   不再靠 label 字符串（同名考点会串）。换题库时 rule_id 会变，
    #   所以台账侧必须绑 source_hash 校验。
    rule_id: int = 0
    prop_no: str = ""        # 算子编号（72 个），跨题聚合"哪类操作最弱"用
    group: int = -1          # 备选（OR）组编号：同组只算一个
    sub: int = None          # 题面第几小题（1 基）；题面结构不认识时 None
    sub_text: str = ""       # 该小题的题面原文


@dataclass
class StepResult:
    desc: str
    score: float
    got: float
    checks: list = field(default_factory=list)
    sub: int = None          # 题面第几小题（1 基）；题面结构不认识时为 None
    sub_text: str = ""       # 该小题的题面原文


@dataclass
class Report:
    qid: int
    subject: str
    total: float
    got: float
    steps: list = field(default_factory=list)
    error: str = ""

    @property
    def percent(self):
        return 0 if self.total == 0 else round(self.got / self.total * 100, 1)


def _classify(r, g, b):
    if r > 200 and g > 200 and b > 200:
        return "white"
    if r < 70 and g < 70 and b < 70:
        return "black"
    if r > 140 and g < 110 and b < 110:
        return "red"
    if g > 90 and r < 120 and b < 120 and g >= r and g >= b:
        return "green"
    if b > 140 and r < 120 and g < 130:
        return "blue"
    if r > 190 and g > 150 and b < 130:
        return "yellow"
    if r > 120 and b > 120 and g < 110:
        return "purple"
    if g > 140 and b > 140 and r < 130:
        return "cyan"
    if r > 190 and g > 100 and b < 110:
        return "orange"
    return None


THEME_COLOR = {
    "dark1": "black", "light1": "white", "dark2": "black", "light2": "white",
    "accent1": "blue", "accent2": "red", "accent3": "green", "accent4": "purple",
    "accent5": "cyan", "accent6": "orange", "hyperlink": "blue",
}

# Excel / WPS 常用"主题色板"按索引取色。
# 学生点"填充-红色"时，Office/WPS 可能写入 theme 索引而非直接 RGB，
# 旧版直接返回 None 导致"操作正确却判错"。
#
# ⚠️ 本表按 **Office 2010 默认主题**（学生机标准环境）取值。
# Office 2013+ 主题色完全不同（如 accent2 由红 C0504D 变为橙 ED7D31），
# 若直接套用 2013 色板会把"红色"误判成"橙色"。
# 索引顺序 = clrScheme：dk1 lt1 dk2 lt2 accent1..accent6 hlink folHlink
THEME_INDEX_COLORS = {
    0: "000000", 1: "FFFFFF",
    2: "1F497D", 3: "EEECE1",
    4: "4F81BD", 5: "C0504D", 6: "9BBB59",
    7: "8064A2", 8: "4BACC6", 9: "F79646",
    10: "0000FF", 11: "800080",
}

# Excel 传统索引色板（indexed）里最常用的基础色
INDEXED_COLORS = {
    0: "000000", 1: "FFFFFF", 2: "FF0000", 3: "00FF00",
    4: "0000FF", 5: "FFFF00", 6: "FF00FF", 7: "00FFFF",
    8: "000000", 9: "FFFFFF", 10: "FF0000", 11: "00FF00",
    12: "0000FF", 13: "FFFF00", 14: "FF00FF", 15: "00FFFF",
    16: "800000", 17: "008000", 18: "000080", 19: "808000",
    20: "800080", 21: "008080", 22: "C0C0C0", 23: "808080",
    24: "9999FF", 25: "993366", 26: "FFFFCC", 27: "CCFFFF",
}


def _as_int(v):
    """openpyxl 类型不符时不返回 None，而是返回提示字符串，这里需安全转换。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def color_from_theme_or_index(color, theme=None) -> Any:
    """把 openpyxl 的 Color（rgb / theme / indexed）统一成色名。

    theme 为文档自带主题色板（{索引: RRGGBB}），缺失时回退到内置默认表。
    """
    if color is None:
        return None
    t = getattr(color, "type", None)
    rgb = getattr(color, "rgb", None)
    if t == "rgb" and isinstance(rgb, str):
        s = rgb.strip().upper()
        if s and s != "00000000":
            got = norm_color(rgb)
            if got:
                return got
    if t == "theme":
        idx = _as_int(getattr(color, "theme", None))
        hexv = (theme or {}).get(idx) or THEME_INDEX_COLORS.get(idx)
        return norm_color(hexv)
    if t == "indexed":
        return norm_color(INDEXED_COLORS.get(_as_int(getattr(color, "indexed", None))))
    if isinstance(rgb, str) and len(rgb.strip()) >= 6:
        return norm_color(rgb)
    return None


def norm_color(v) -> Any:
    """把各种颜色写法（RGBColor / ARGB / 主题色 / 色名）归一成色名。"""
    if v is None:
        return None
    if isinstance(v, str) and v.lower() in THEME_COLOR.values():
        return v.lower()
    s = str(v).upper().lstrip("#")
    if s in THEME_COLOR:
        return THEME_COLOR[s]
    if len(s) == 8:
        s = s[2:]
    if len(s) != 6:
        return None
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None
    return _classify(r, g, b)


def color_hex_from_xml(elem) -> Any:
    """从 OOXML 颜色元素取 **RRGGBB**（取不到返回 None）。

    为什么不直接用 :func:`color_from_xml`：它把颜色归一成**色名**
    （``norm_color`` → red/blue/…），而 ``_classify`` 只认"红绿蓝黄橙紫青灰"，
    像 **青绿 008080、深蓝 1F497D** 这类会直接返回 None —— 于是
    "整段选中改字体颜色（颜色落在段落标记 ``w:pPr/w:rPr``）"会被判成"无颜色"。
    颜色判定要的是精确值，所以这里优先给 HEX，色名只作兜底。
    """
    if elem is None:
        return None
    val = elem.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")
    if val is None:
        val = elem.get("val")
    if not val:
        return None
    s = str(val).strip().upper().lstrip("#")
    if s in ("AUTO", "NONE", ""):
        return None
    if len(s) == 8:                      # ARGB
        s = s[2:]
    if len(s) == 6 and all(ch in "0123456789ABCDEF" for ch in s):
        return s
    return None


def color_from_xml(elem) -> Any:
    """从 OOXML 颜色元素取色名（w:color / a:solidFill 下的 srgbClr）。"""
    if elem is None:
        return None
    val = elem.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")
    if val is None:
        val = elem.get("val")
    theme = (elem.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}themeColor")
             or elem.get("themeColor"))
    if val and val.upper() not in ("AUTO", "000000"):
        return norm_color(val)
    if theme:
        return THEME_COLOR.get(theme.lower())
    return None


def size_match(actual_pt, expect_pt, tol=0.6):
    if expect_pt is None or actual_pt is None:
        return True
    return abs(float(actual_pt) - float(expect_pt)) <= tol


def num_match(actual, expect, tol=0.01):
    if expect is None or actual is None:
        return False
    try:
        return abs(float(actual) - float(expect)) <= tol
    except (TypeError, ValueError):
        return False


def ratio_ok(hit, total, threshold=0.8):
    """满足比例：学生的操作常不会覆盖每一个 run，用比例判定更贴合真实阅卷。"""
    return total > 0 and hit / total >= threshold


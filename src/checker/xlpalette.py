# -*- coding: utf-8 -*-
"""EXCEL 官方颜色索引表（VBA ``ColorIndex`` 1–56）。

⚠️ 这张表和 ``checker/common.py::INDEXED_COLORS`` **不是同一张**，别混用：

* 本表 = VBA ``Interior.ColorIndex`` / ``Font.ColorIndex`` 的 1–56 号调色板，
  官方题库的 ``rule_para`` 用的就是它
  （证据：官方说明里 3=红色 F F0000、5=蓝色 0000FF、10=绿色 008000、
   6=黄色 FFFF00、15=25%灰 C0C0C0、16=50%灰 808080，逐个对得上）；
* ``INDEXED_COLORS`` = OOXML ``<fgColor indexed="N"/>`` 引用的是
  ECMA-376 的 ``indexedColors`` 默认表（0 起、顺序不同，如 2=红、3=绿）。
  读文件时要用后者，比对官方参数时要用前者。
"""
import re

# 1–56：索引号 → RRGGBB
VBA_PALETTE = {
    1: "000000", 2: "FFFFFF", 3: "FF0000", 4: "00FF00", 5: "0000FF",
    6: "FFFF00", 7: "FF00FF", 8: "00FFFF", 9: "800000", 10: "008000",
    11: "000080", 12: "808000", 13: "800080", 14: "008080", 15: "C0C0C0",
    16: "808080", 17: "9999FF", 18: "993366", 19: "FFFFCC", 20: "CCFFFF",
    21: "660066", 22: "FF8080", 23: "0066CC", 24: "CCCCFF", 25: "000080",
    26: "FF00FF", 27: "FFFF00", 28: "00FFFF", 29: "800080", 30: "800000",
    31: "008080", 32: "0000FF", 33: "00CCFF", 34: "CCFFFF", 35: "CCFFCC",
    36: "FFFF99", 37: "99CCFF", 38: "FF99CC", 39: "CC99FF", 40: "FFCC99",
    41: "3366FF", 42: "33CCCC", 43: "99CC00", 44: "FFCC00", 45: "FF9900",
    46: "FF6600", 47: "666699", 48: "969696", 49: "003366", 50: "339966",
    51: "003300", 52: "333300", 53: "993300", 54: "993366", 55: "333399",
    56: "333333",
}

# 官方给中文名的只有这几个（其余"未列出的直接填写"）
INDEX_NAMES = {
    1: "黑色", 2: "白色", 3: "红色", 4: "亮绿色", 5: "蓝色", 6: "黄色",
    7: "紫红色", 8: "青色", 9: "深红色", 10: "绿色", 11: "深蓝色",
    12: "橄榄色", 13: "紫色", 14: "青绿色", 15: "25%灰", 16: "50%灰",
}

_RGB = re.compile(r"^[0-9A-Fa-f]{6}$")


def index_rgb(n):
    """索引号 → RRGGBB；无效返回 None。"""
    try:
        return VBA_PALETTE.get(int(n))
    except Exception:
        return None


def parse_want(text):
    """官方参数 → ("index", n) 或 ("rgb", "RRGGBB")。

    索引最大 56，所以 6 位纯数字里超过 56 的一律当 RGB 十六进制；
    ``RRGGBB`` / ``#RRGGBB`` 也认。
    """
    s = str(text or "").strip().lstrip("#").upper()
    if not s:
        return None, None
    if s.isdigit():
        n = int(s)
        if 1 <= n <= 56:
            return "index", n
        if len(s) == 6:
            return "rgb", s
        return "index", n
    if _RGB.match(s):
        return "rgb", s
    return None, None

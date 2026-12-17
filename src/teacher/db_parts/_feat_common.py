# -*- coding: utf-8 -*-
"""features 三个域模块（tasks / shop / bonds）共用的取值与判定小工具。

原来这些都是 features.py 里的模块级私有函数，拆文件后放这里，
三个域各自 ``from ._feat_common import _now, _s, _i, _loads, _audience_ok``，
不互相 import，也不回引 features（避免循环）。
"""
import json
import time

_DAY = 86400
_WEEK = 7 * _DAY

__all__ = ("_DAY", "_WEEK", "_now", "_s", "_i", "_loads", "_audience_ok")


def _now():
    return int(time.time())


def _s(v):
    return str(v if v is not None else "").strip()


def _i(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return int(default)


def _loads(raw, fallback):
    try:
        obj = json.loads(raw or "{}")
        return obj if isinstance(obj, dict) else dict(fallback)
    except (TypeError, ValueError):
        return dict(fallback)


def _audience_ok(audience, student):
    """audience='all' 或 JSON 数组字符串；数组空 = 无人。"""
    if audience == "all":
        return True
    try:
        arr = json.loads(audience or "[]")
    except (TypeError, ValueError):
        return False
    return isinstance(arr, list) and student in [_s(x) for x in arr]
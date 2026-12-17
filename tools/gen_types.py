# -*- coding: utf-8 -*-
"""从 pydantic 模型生成前端类型（5.9.0 P3）。

契约只有一个真源：``core/schemas.py``。前端不再手抄一遍字段名，而是由这里生成
``desktop/src/lib/types.gen.ts``。生成文件带"勿手改"抬头，改字段请改 schemas.py 后重跑。

用法：
    python tools/gen_types.py            # 生成 / 覆盖 types.gen.ts
    python tools/gen_types.py --check    # 只比对，不写；漂移时退出码 1（门禁用）

映射规则（够用即可，遇到不懂的类型退化成 unknown，绝不猜）：
    str→string  int/float→number  bool→boolean  Any→unknown  None→null
    list[X]→X[]  Optional[X]→X | null  Literal[...]→字面量联合
    dict/list 无参数→Record<string, unknown> / unknown[]

嵌套模型直接写模型名（同文件内已定义，TS 里后定义也能先引用）。
"""
from __future__ import annotations

import sys
import types as _pytypes
import typing as _typing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "desktop" / "src" / "lib" / "types.gen.ts"

HEADER = """/* 自动生成，勿手改 —— 源：core/schemas.py
 *
 * 重新生成：python tools/gen_types.py
 * 校验漂移：python tools/gen_types.py --check（门禁第 3 步会跑）
 *
 * 为什么要有这个文件：接口字段以前是前端手抄的，后端加个字段前端不知道、
 * 后端改个名字前端编译也不报错，等到上课才炸。现在字段只有一份定义。
 */
"""


def _ts(ann) -> str:
    """把 python 注解翻译成 TS 类型表达式（字符串）。"""
    if ann is None or ann is _pytypes.NoneType or ann is type(None):
        return "null"
    if ann is str:
        return "string"
    if ann in (int, float):
        return "number"
    if ann is bool:
        return "boolean"
    if ann is _typing.Any:
        return "unknown"
    if isinstance(ann, str):
        # 前向引用 / 字符串注解：原样当模型名用
        return ann.split("[")[0].strip().strip("'\"") or "unknown"

    origin = _typing.get_origin(ann)
    args = _typing.get_args(ann)

    if origin is _typing.Union:
        inner = [_ts(a) for a in args if a is not type(None)]
        nullable = any(a is type(None) for a in args)
        body = " | ".join(dict.fromkeys(inner))
        return f"{body} | null" if nullable else body
    if origin is _typing.Literal:
        return " | ".join(_literal(a) for a in args)
    if origin in (list, _typing.List, set, _typing.Set, tuple, _typing.Tuple):
        inner = _ts(args[0]) if args else "unknown"
        return f"({inner})[]" if (" | " in inner) else f"{inner}[]"
    if origin in (dict, _typing.Dict):
        if len(args) == 2 and args[0] is str:
            return f"Record<string, {_ts(args[1])}>"
        return "Record<string, unknown>"
    if isinstance(ann, type) and hasattr(ann, "model_fields"):
        return ann.__name__
    if ann in (list, _typing.List):
        return "unknown[]"
    if ann in (dict, _typing.Dict):
        return "Record<string, unknown>"
    return "unknown"


def _literal(v) -> str:
    if isinstance(v, str):
        return '"' + v.replace('"', '\\"') + '"'
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _models():
    sys.path.insert(0, str(ROOT))
    from core import schemas  # noqa: WPS433  （延迟导入：--check 也要走真实模型）

    out = []
    for name, obj in vars(schemas).items():
        if isinstance(obj, type) and hasattr(obj, "model_fields") and obj.__module__ == schemas.__name__:
            out.append((name, obj))
    return out


def render() -> str:
    parts = [HEADER]
    for name, model in _models():
        fields = model.model_fields
        required = getattr(model, "model_fields_set", None)
        lines = [f"export type {name} = {{"]
        if not fields:
            lines.append("  [k: string]: unknown;")
        for fname, info in fields.items():
            # 有默认值 = 可选；无默认值 = 必填（用 ?: 表达"可以不传"更贴近实际情况）
            is_opt = not info.is_required()
            lines.append(f"  {fname}{'?' if is_opt else ''}: {_ts(info.annotation)};")
        lines.append("};")
        _ = required  # 仅为可读性保留，pydantic v2 用 is_required() 判
        parts.append("\n".join(lines))
    parts.append("")
    return "\n\n".join(parts)


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        if not OUT.exists():
            print(f"契约类型：缺 {OUT.relative_to(ROOT).as_posix()}，请运行 tools/gen_types.py")
            return 1
        if OUT.read_text(encoding="utf-8") != text:
            print("契约类型：types.gen.ts 与 core/schemas.py 不一致 —— 请运行 tools/gen_types.py")
            return 1
        print("契约类型：OK（与 core/schemas.py 一致）")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    n = text.count("export type ")
    print(f"契约类型：已生成 {OUT.relative_to(ROOT).as_posix()}（{n} 个模型）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
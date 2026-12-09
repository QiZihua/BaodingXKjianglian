# -*- coding: utf-8 -*-
"""flags 表的 typed 读写（P2-1）。

flags.value 历史上是字符串化 JSON，直接 json.loads 后全是 dict，字段错了也只有
跑到界面才炸。这里用 Pydantic 模型包一层：解析失败一律回退默认值，绝不因为
一条脏 flag 让教师端启动不了。旧调用方式保留，逐步迁移即可。
"""
from pydantic import BaseModel


def get_model(db, name: str, model: type[BaseModel], default=None):
    """读一个 JSON flag 并校验为 Pydantic 模型；失败返回 default 的深拷贝。"""
    try:
        raw = db.get_flag(name)
    except Exception:
        raw = ""
    if not raw:
        return default.model_copy(deep=True) if isinstance(default, BaseModel) else default
    try:
        return model.model_validate_json(raw)
    except Exception:
        return default.model_copy(deep=True) if isinstance(default, BaseModel) else default


def set_model(db, name: str, value: BaseModel) -> None:
    """把 Pydantic 模型按 alias 序列化写回 flags。"""
    db.set_flag(name, value.model_dump_json(by_alias=True, exclude_none=True))

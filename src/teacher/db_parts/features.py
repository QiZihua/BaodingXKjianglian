# -*- coding: utf-8 -*-
"""5.6.0 新功能数据域的门面（5.9.0 拆分后只剩默认播种与汇总导出）。

拆成四个文件后仍然保留本模块，是为了不动 db.py 的域模块清单与 ``__all__`` 派发：

    db_parts/tasks.py   课堂任务：下发 / 进度 / 上报 / 结算
    db_parts/shop.py    碎片商店：配置 / 购买 / 待用 / 使用到账
    db_parts/bonds.py   宠物羁绊：配置 / 生效加成
    db_parts/features.py  本文件：默认商品与羁绊的播种（一次性）+ 上面三者的汇总

搬移是纯切分，逻辑一字未改；要改结算口径请去 tasks.py。
"""
import logging

from src import pet_rules as _pet_rules

from .bonds import __all__ as _BONDS_ALL
from .bonds import bond_effective, bond_list, bond_set
from .shop import __all__ as _SHOP_ALL
from .shop import shop_buy, shop_list, shop_pending, shop_set, shop_use
from .tasks import __all__ as _TASKS_ALL
from .tasks import (task_claim, task_create, task_end_class, task_list,
                    task_progress, task_report, task_settle, task_settle_due,
                    task_settle_take)

log = logging.getLogger("xk.features")

__all__ = tuple(_TASKS_ALL) + tuple(_SHOP_ALL) + tuple(_BONDS_ALL) + ("seed_defaults",)


# ---------------------------------------------------------------- 默认配置
# ★ 5.8.8：商品与羁绊的定义全部内置在 src/pet_rules.py，教师端只读。
#   播种仍是一次性的（flag 守着）：老库升级时由 pet_rules.apply_builtin 覆盖。
DEFAULT_SHOP = list(_pet_rules.SHOP)
DEFAULT_BONDS = list(_pet_rules.BONDS)


def seed_defaults(_db) -> dict:
    """首次初始化时播种默认商品与羁绊；只做一次（flag 守着）。

    老师故意把商品/羁绊清空后，不会因为重启又长回来 —— 尊重老师的选择。
    """
    try:
        if _db.get_flag("features_seeded"):
            return {"ok": True, "seeded": False}
    except Exception:  # noqa: BLE001
        pass
    r_shop = shop_set(_db, DEFAULT_SHOP)
    r_bond = bond_set(_db, DEFAULT_BONDS)
    ok = bool(r_shop.get("ok")) and bool(r_bond.get("ok"))
    if ok:
        try:
            _db.set_flag("features_seeded", "1")
        except Exception:  # noqa: BLE001
            pass
    log.info("默认商品/羁绊播种：shop=%s bond=%s", r_shop.get("ok"), r_bond.get("ok"))
    return {"ok": ok, "seeded": True,
            "shop": len(DEFAULT_SHOP), "bonds": len(DEFAULT_BONDS)}

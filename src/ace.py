# -*- coding: utf-8 -*-
"""Microsoft Access Database Engine（ACE）检测与安装引导。

题库评分标准存在 ``question.mdb``（Access 2000 老格式）里，3.0.0 起主程序
用 64 位 pyodbc + ACE 驱动**内置直读**（见 :mod:`src.mdbload`）。

本模块**不再随包携带、也不再自动安装** ACE 安装包（约 80 MB，且易与已装
Office 位数冲突），只负责两件事：

1. ``available()`` —— 检测系统里是否已有能读 Access 的驱动；
2. ``explain_missing()`` —— 缺驱动时，给出**让用户自己安装**的引导文案
   （含微软官方下载链接与步骤），由界面弹窗展示。

之所以"引导而不自动装"，是因为：

* 学生机判分**本来就强制装 Office 2010**（见使用说明），Office 自带
  64 位 ``Microsoft Access Driver (*.mdb, *.accdb)``，正常情况不缺驱动；
* 只有教师机（不强制装 Office）用「讲题」读题库时才可能缺，此时引导
  管理员手动装一次即可，装包随软件分发既不必要又增大体积、还易位数冲突。
"""
import os

# 微软官方下载页（Microsoft Access Database Engine 2016 Redistributable，64 位）。
# 微软原始文件名是 accessdatabaseengine_X64.exe，下载安装后即提供
# 64 位 "Microsoft Access Driver (*.mdb, *.accdb)" 驱动。
_DOWNLOAD_URL = "https://www.microsoft.com/en-us/download/details.aspx?id=54920"


def _is_win():
    return os.name == "nt"


def available() -> bool:
    """系统里是否已有可用的 Access（ACE/Jet）驱动。"""
    try:
        import pyodbc
        return any("Access" in d and ".mdb" in d for d in pyodbc.drivers())
    except Exception:
        return False


def explain_missing() -> str:
    """驱动缺失时，给用户看的安装引导说明（由界面弹窗展示）。"""
    return (
        "这台电脑缺少读取题库所需的 Access 数据库驱动"
        "（Microsoft Access Database Engine）。\n\n"
        "请按下面步骤手动安装一次即可：\n\n"
        "  1. 打开微软官方下载页（可直接复制到浏览器）：\n"
        "     %s\n"
        "  2. 点「Download」，选下载 64 位版"
        "（accessdatabaseengine_X64.exe，约 80 MB）；\n"
        "  3. 双击下载的安装包，一路「下一步」完成安装；\n"
        "  4. 回到本软件，重新打开题库。\n\n"
        "提示：\n"
        "  · 学生机判分本来就要求装 Office 2010，装过 Office 的机器\n"
        "    一般自带该驱动，不会遇到这个问题；\n"
        "  · 若安装报错，通常是本机已装了 32 位 Office 导致位数冲突，\n"
        "    需先卸载 32 位 Office 或改用 64 位 Office。"
        % _DOWNLOAD_URL
    )

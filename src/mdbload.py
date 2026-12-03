# -*- coding: utf-8 -*-
"""题库读取（64 位 pyodbc + ACE 驱动直读 .mdb，结果按内容哈希缓存）。

官方题库的评分标准在 ``question.mdb`` 里。3.0.0 起**不再使用 32 位辅助进程**：
目标机是 Win10+ 且普遍装有 Office，系统自带 64 位的
``Microsoft Access Driver (*.mdb, *.accdb)``（ACE 引擎），64 位主程序可
直接用它读 .mdb。旧方案（32 位 Jet 驱动 + 独立 mdbreader.exe）随之废弃。

驱动名优先匹配带 ``*.accdb`` 的 ACE 驱动（同时支持 .mdb/.accdb），
找不到再回退到老 Jet 驱动 ``Microsoft Access Driver (*.mdb)``。

缓存按 **mdb 内容哈希**寻址：题库换成新的一份 → 哈希变 → 自动用新缓存，
永远不会"读了旧评分"。缓存放在用户目录，不写题库目录（题库可能在只读盘上）。
"""
import hashlib
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path

from . import config, util

MDB_NAME = "question.mdb"
CACHE_FORMAT = "xk-bank-dump/1"

# ★ 4.0 起随题库附带一份**预置转储**（构建机上用 ODBC 生成一次）：
#   安装到机房机器后，内核**不再需要 pyodbc / Access 驱动**就能读题库。
#   为什么必须这样做（2026-11 机房实测的教训）：
#     ① 机房统一装 Office 2010（32 位），系统里**没有** 64 位的
#        "Microsoft Access Driver" → 64 位 pyodbc 连不上 → 题库 0 题、
#        界面顶部挂"题库未加载"，学生做不了题；
#     ② 就算驱动在，PyInstaller 冻结包里也未必带 pyodbc（构建机没装就漏了）；
#     ③ 3.x 时代之所以"看起来正常"，是因为开发机动过题库、用户目录里
#        留着一份旧缓存 —— 换一台干净机器必然复现。
#   预置转储按 **mdb 内容哈希**校验：题库一换（哈希不符）就自动失效，
#   回落到 ODBC 直读，绝不会读到旧评分。
PRESET_NAME = "question.cache.json"

# ACE 驱动（64 位，Win10+ 装 Office 后自带）优先；Jet 老驱动兜底
_DRIVER_CANDIDATES = (
    "Microsoft Access Driver (*.mdb, *.accdb)",
    "Microsoft Access Driver (*.mdb)",
)

# 转储的表：题库的"数据面"。
#   question   题目（题面 qst_prm / 题型 qst_type / 分值 qst_pnt）
#   rule       评分标准指令流（rule_no 顺序 / rule_para 参数 / rule_pnt 分值）
#   property   评分属性字典（prop_name 里带参数编码说明）
#   prop_para  参数编码规格（每属性的参数步骤：标签/类型/枚举表）
#   property_x 属性变体（prop_no_x，rule 表用 prop_no_x 引用）
#   qtype      题型字典（21=Windows 22=Word 23=Excel 25=因特网 27=PPT）
#   PROPERTY_GRP / prop_tree  属性分类（仅供界面展示）
TABLES = [
    "question",
    "rule",
    "property",
    "prop_para",
    "property_x",
    "qtype",
    "PROPERTY_GRP",
    "prop_tree",
]

FORMAT = "xk-bank-dump/1"

_lock = threading.Lock()
_mem = {}          # 进程内缓存：mdb_hash -> dump
_driver = None     # 探测到的可用驱动名（惰性缓存）


class MdbError(Exception):
    """读取题库失败（驱动缺失 / 文件损坏）。"""


# --------------------------------------------------------------------------
# 驱动探测与连接
# --------------------------------------------------------------------------
def _pick_driver():
    """从系统 ODBC 驱动里挑一个能读 Access 的，优先 ACE。"""
    global _driver
    if _driver:
        return _driver
    import pyodbc
    avail = set(pyodbc.drivers())
    for d in _DRIVER_CANDIDATES:
        if d in avail:
            _driver = d
            return d
    # 兜底：本地化名称（如 "Microsoft Access-Treiber (*.mdb)"）也可能存在
    for d in avail:
        if "Access" in d and ".mdb" in d:
            _driver = d
            return d
    return None


def _connect(mdb_path):
    import pyodbc
    drv = _pick_driver()
    if not drv:
        raise MdbError(_missing_driver_msg())
    return pyodbc.connect(
        "Driver={%s};DBQ=%s;" % (drv, mdb_path),
        autocommit=True,
    )


def _missing_driver_msg():
    """驱动缺失时的提示（引导用户手动安装 ACE 驱动）。"""
    from . import ace
    return ace.explain_missing()


# --------------------------------------------------------------------------
# 读取器定位（3.0.0 起直接内置，不再找外部 exe）
# --------------------------------------------------------------------------
def _root() -> Path:
    """开发模式下的项目根。"""
    return Path(__file__).resolve().parent.parent


def cache_dir() -> Path:
    p = config.user_dir() / "mdbcache"
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------------
# 类型转换与转储
# --------------------------------------------------------------------------
def _jsonable(v):
    """把 ODBC 返回的各种类型转成可 JSON 序列化的值。"""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, str)):
        return v
    if isinstance(v, float):
        return v
    if hasattr(v, "isoformat"):     # datetime/date/time
        return v.isoformat()
    if isinstance(v, bytearray):
        v = bytes(v)
    if isinstance(v, bytes):
        # 题库里理论上没有二进制列；真遇到就用 latin-1 兜底并标记
        return {"__bytes__": v.hex()}
    return str(v)


def _dump(mdb_path):
    """把 mdb 全量转成 dict。"""
    # Jet 打开库时要在**同目录**建 .ldb 锁文件；题库目录可能是只读的
    # （共享盘 / 光盘 / 安装目录），所以先复制到临时目录再读。
    tmpdir = tempfile.mkdtemp(prefix="xkmdb_")
    local = os.path.join(tmpdir, "q.mdb")
    try:
        shutil.copy2(mdb_path, local)
        con = _connect(local)
        try:
            cur = con.cursor()
            out = {"format": FORMAT, "source": os.path.basename(mdb_path),
                   "tables": {}, "summary": {}}
            for t in TABLES:
                try:
                    cur.execute("SELECT * FROM [%s]" % t)
                    cols = [c[0] for c in cur.description]
                    rows = []
                    for row in cur.fetchall():
                        rows.append({c: _jsonable(v) for c, v in zip(cols, row)})
                    out["tables"][t] = rows
                except Exception as e:  # 某张表不存在/无权限不影响整体
                    out["tables"][t] = []
                    out["summary"].setdefault("errors", []).append(
                        {"table": t, "error": str(e)[:200]})
            out["summary"]["counts"] = {t: len(r) for t, r in out["tables"].items()}

            # 操作题题型（与 qtype 字典对应），供主程序快速分类
            q = out["tables"].get("question", [])
            by_type = {}
            for r in q:
                by_type[r.get("qst_type")] = by_type.get(r.get("qst_type"), 0) + 1
            out["summary"]["qst_type_counts"] = by_type
            return out
        finally:
            con.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------
# 读取（带缓存）
# --------------------------------------------------------------------------
def mdb_path(bank_dir) -> Path:
    return Path(bank_dir) / MDB_NAME


def file_hash(path, chunk=1 << 20) -> str:
    """文件内容 sha256 前 16 位（题库换版本即刻失效缓存）。"""
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            size += len(b)
            h.update(b)
    return "%s-%d" % (h.hexdigest()[:16], size)


def cache_path(bank_dir, key=None) -> Path:
    p = mdb_path(bank_dir)
    key = key or file_hash(p)
    return cache_dir() / ("%s.json" % key)


def preset_candidates(bank_dir) -> list:
    """预置转储的搜索顺序（随安装包分发，与题库目录无关）。

    ★ 为什么不放在题库目录里：题库目录是"官方下发的整包"，老师随时会
      整份替换（``题库/`` 也不进 git）—— 转储放里面，换一次题库就丢一次，
      机房又会退回"0 题"。所以放在 ``data/bankcache/``：
        · 开发态 = 项目根/data/bankcache
        · 安装态 = 安装目录/data/bankcache（Tauri resources 拷进去的）
      题库目录里那份仍然认（便于临时替换题库时手工塞一份）。
    """
    out = [Path(bank_dir) / PRESET_NAME]
    try:
        from . import config
        for r in config.data_roots():
            out.append(Path(r) / "bankcache" / PRESET_NAME)
    except Exception:
        pass
    return out


def preset_path(bank_dir) -> Path:
    for p in preset_candidates(bank_dir):
        if p.is_file():
            return p
    return preset_candidates(bank_dir)[0]


def load_preset(bank_dir, key):
    """读预置转储；哈希对不上 / 格式不符 / 文件坏了都返回 None。

    ★ 哈希必须**严格相等**：题库换了版本（重新下发）却用旧转储，
      判分会按旧评分标准走 —— 学生做对了判错，是最难查的一类故障。
    """
    for p in preset_candidates(bank_dir):
        if not p.is_file():
            continue
        try:
            d = util.load_json(p)
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("format") != CACHE_FORMAT:
            continue
        got = (d.get("source_hash") or "").strip()
        # ★ 5.1.4：哈希必须严格相等。旧代码在 source_hash 为空时放行，
        #   题库换了却沿用旧转储会按旧规则判分，属于最高危的静默错误。
        if got != key:
            continue
        return d
    return None


def load(bank_dir, force=False, progress=None):
    """读题库并返回 dump dict。

    force=True 时忽略缓存重新读取（题库被替换后由调用方决定是否强制）。
    progress: 可选回调 (stage:str)，用于界面显示。
    """
    bank_dir = Path(bank_dir)
    mdb = mdb_path(bank_dir)
    if not mdb.is_file():
        raise MdbError("题库里找不到 %s：\n%s" % (MDB_NAME, mdb))

    key = file_hash(mdb)
    with _lock:
        if not force and key in _mem:
            return _mem[key]

    cp = cache_path(bank_dir, key)
    if not force and cp.exists():
        d = util.load_json(cp)
        if d.get("format") == CACHE_FORMAT:
            with _lock:
                _mem[key] = d
            return d
        # 走到这儿说明缓存坏了或版本不符，下面重读一遍覆盖掉

    # ★ 预置转储优先于 ODBC：机房机器没有 64 位 Access 驱动，
    #   走 ODBC 必然失败（4.0 机房实测：题库 0 题）。命中后顺手写进用户缓存，
    #   下次连哈希都不用再算一遍文件内容。
    if not force:
        d = load_preset(bank_dir, key)
        if d is not None:
            try:
                tmp = cp.with_suffix(".part")
                tmp.write_text(json.dumps(d, ensure_ascii=False,
                                          separators=(",", ":")),
                               encoding="utf-8")
                os.replace(tmp, cp)
            except Exception:
                pass
            with _lock:
                _mem[key] = d
            return d

    if progress:
        progress("正在读取题库评分标准…")
    try:
        d = _dump(mdb)
    except MdbError:
        # 驱动缺失等已知问题：直接向上抛，文案里已含安装引导
        raise
    except Exception as e:
        raise MdbError(
            "读取题库失败：%s: %s\n\n"
            "★ 这台机器没有可用的 64 位 Access 驱动（机房常见：只装了 32 位 "
            "Office 2010）。4.0 正常安装包里带着题库转储"
            "（data\\bankcache\\question.cache.json），**不需要驱动**；"
            "如果题库刚换过新版本，请在有驱动的电脑上运行 "
            "tools\\make_bank_cache.py 重新生成一份。" % (type(e).__name__, e))

    tmp = cp.with_suffix(".part")
    try:
        tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
        try:
            os.replace(tmp, cp)
        except Exception:
            tmp.unlink(missing_ok=True)
    except Exception:
        pass
    _prune_cache()
    with _lock:
        _mem[key] = d
    return d


def _prune_cache(keep=8):
    """只保留最近使用的若干份缓存，避免换题库换多了占空间。"""
    try:
        files = sorted(cache_dir().glob("*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for f in files[keep:]:
            f.unlink(missing_ok=True)
    except Exception:
        pass


def clear_cache():
    """清空全部题库缓存（界面「重新读取题库」用）。"""
    with _lock:
        _mem.clear()
    try:
        for f in cache_dir().glob("*.json"):
            f.unlink(missing_ok=True)
    except Exception:
        pass

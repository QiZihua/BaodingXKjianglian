# -*- coding: utf-8 -*-
"""题库 / 评分综合内容包的预检与导入（教师端）。

老师拿到的"内容包"有两种形态：一个 zip，或者一个文件夹。里面应该是一整套题库
（``question.mdb`` + ``Exam/`` 素材），可选再带一份 ``.judge/`` 评分实现。

导入分两步走，先看清楚再动手：

* :func:`precheck` —— 只读不写。解到临时目录、读题目、验评分模块、和现在用的
  题库比一比，把"会变成什么样"全摆在老师面前；有问题（没有 question.mdb、
  一题都读不出来、评分模块自检不过、正在上课）就在这里拦住。
* :func:`apply` —— 真落地。旧题库整个改名进 ``题库/_备份/`` 留档，新题库补位，
  然后立刻重载题目、重新加载评分、重出内容包。任何一步失败都整段回滚。

为什么旧版是"改名留档"而不是直接删：老师换错一次就是全班上不了课，留一份在手边
比什么都强；``_备份`` 目录本身不是题库（没有 question.mdb），不会被误当成另一套
题库出现在选择列表里。
"""
from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path

STAGE_PREFIX = ".导入中_"
BACKUP_DIR = "_备份"
MAX_UNZIP = 2 << 30          # 解压后合计 2 GB 上限，防解压炸弹


# ----------------------------------------------------------------- 小工具
def _banks_root() -> Path:
    from src import config
    return Path(config.banks_root())


def size_text(n: int) -> str:
    n = int(n or 0)
    for unit, base in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= base:
            return "%.1f %s" % (n / base, unit)
    return "%d B" % n


def _tree_stat(root: Path) -> tuple[int, int]:
    """(文件数, 总字节)；跳过 __pycache__，和内容服务口径一致。"""
    n = total = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if "__pycache__" in rel.parts or p.suffix.lower() in (".pyc", ".pyo"):
            continue
        n += 1
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return n, total


def _find_bank_dir(root: Path) -> Path | None:
    """在解出来的目录里找题库根。

    很多老师压包时会顺手带一层文件夹（``新题库/question.mdb``），所以这里允许
    往下走一层；再深就要求老师重新打包 —— 免得把 ``Exam/xxx`` 也当成题库根。
    """
    if (root / "question.mdb").is_file():
        return root
    subs = [p for p in sorted(root.iterdir()) if p.is_dir()] if root.is_dir() else []
    hit = [p for p in subs if (p / "question.mdb").is_file()]
    if len(hit) == 1:
        return hit[0]
    return None


def _extract(zip_path: Path, dest: Path) -> None:
    """解压，先校验每个成员都落在 dest 里（防 ../ 越界）。"""
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    with zipfile.ZipFile(zip_path) as zf:
        for m in zf.infolist():
            if m.is_dir():
                continue
            total += int(m.file_size or 0)
            if total > MAX_UNZIP:
                raise ValueError("包解压后超过 %s，不像是题库包"
                                 % size_text(MAX_UNZIP))
            target = (dest / m.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise ValueError("包里有越界路径：%s" % m.filename)
        zf.extractall(dest)


def _stage_dir() -> Path:
    root = _banks_root()
    root.mkdir(parents=True, exist_ok=True)
    d = root / (STAGE_PREFIX + time.strftime("%Y%m%d-%H%M%S"))
    i = 1
    while d.exists():
        i += 1
        d = root / (STAGE_PREFIX + time.strftime("%Y%m%d-%H%M%S") + "-%d" % i)
    d.mkdir(parents=True)
    return d


def _clean_stage() -> None:
    """清掉上次没走完的临时目录（比如上一次导到一半教师端被关了）。"""
    try:
        for p in _banks_root().iterdir():
            if p.is_dir() and p.name.startswith(STAGE_PREFIX):
                shutil.rmtree(p, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------------------------- 预检
def _read_bank(bank_dir: Path) -> dict:
    """读题库：题数、按题型分的中文名数量。读不出来抛异常（由调用方转成文案）。

    题型的名字取题库自己的 ``qtype`` 字典表 —— 直接给老师看「WORD操作题 187」
    比给他一串 22/23/27 有用得多。
    """
    from src import mdbload
    d = mdbload.load(bank_dir)
    tables = d.get("tables") or {}
    counts = (d.get("summary") or {}).get("counts") or {}

    names: dict[int, str] = {}
    for r in (tables.get("qtype") or []):
        try:
            names[int(r.get("type_id"))] = str(r.get("type_name") or "").strip()
        except (TypeError, ValueError):
            continue

    by_type: dict[str, int] = {}
    for r in (tables.get("question") or []):
        t = r.get("qst_type")
        try:
            k = int(t)
        except (TypeError, ValueError):
            k = -99
        label = names.get(k) or ("其它(%s)" % t)
        by_type[label] = by_type.get(label, 0) + 1
    by_type = dict(sorted(by_type.items(), key=lambda kv: -kv[1]))

    return {"questions": int(counts.get("question") or 0),
            "rules": int(counts.get("rule") or 0),
            "by_type": by_type}


def _cur_label() -> str:
    """当前这套内容的版本名（12-17 17:03）。

    预检里要摆出「你现在这套是几号换的」，老师才判断得出该不该换。
    教师端问内容服务，单机/学生端退回开机同步落盘的那份记录。
    """
    try:
        from core import state as kstate
        svc = getattr(kstate.STATE, "content_service", None)
        if svc is not None:
            lab = str(svc.info().get("label") or "")
            if lab:
                return lab
    except Exception:  # noqa: BLE001
        pass
    try:
        from src import content_sync
        return content_sync.local_label()
    except Exception:  # noqa: BLE001
        return ""


def _check_judge(bank_dir: Path) -> dict:
    """验评分模块：语法 + 用当前题库的样题做一次对拍自检。

    判分算法是通用的，所以拿**当前正在用的题库**当样本验没问题；验完把
    sys.modules 里那份换回当前题库的，别让预检影响正在用的课堂。
    """
    from src import judge_pkg
    d = bank_dir / judge_pkg.JUDGE_DIR
    out = {"present": (d / judge_pkg.ENTRY_FILE).is_file(),
           "version": "", "files": 0, "ok": True, "msg": "", "selftest": [],
           "mode": ""}
    if not out["present"]:
        out["msg"] = "包里没有评分模块，沿用程序内置的评分"
        return out

    out["files"] = sum(1 for _ in d.rglob("*.py"))
    m = judge_pkg.meta(bank_dir)
    out["version"] = str(m.get("version") or "")

    ok, msg = judge_pkg._compile_all(d)
    if not ok:
        out.update(ok=False, msg=msg, mode="compile")
        return out
    try:
        judge_pkg._load_module(d)
        import importlib
        engine = importlib.import_module(judge_pkg.PKG_NAME + "."
                                         + judge_pkg.ENTRY_FILE[:-3])
    except Exception as exc:  # noqa: BLE001
        out.update(ok=False, msg="评分模块加载失败：%s" % exc, mode="import")
        return out

    from src import config
    cur = config.current_bank()
    r = judge_pkg.selftest(engine, cur) if cur else {
        "ok": True, "mode": "skipped", "rows": [],
        "msg": "本机还没有题库，只做了语法检查"}
    out.update(ok=bool(r.get("ok")), msg=str(r.get("msg") or "") or "自检通过",
               selftest=list(r.get("rows") or []), mode=str(r.get("mode") or ""))

    # 换回当前题库自己的那份，别把预检的东西留在运行环境里
    try:
        judge_pkg.status(force=True)
    except Exception:  # noqa: BLE001
        pass
    return out


def precheck(src: str | Path) -> dict:
    """看清楚再动手：返回这个包导入后"会变成什么样"，不写任何正式位置。"""
    src = Path(str(src))
    if not src.exists():
        return {"ok": False, "error": "找不到这个文件或文件夹：%s" % src}

    _clean_stage()
    staging = None
    try:
        if src.is_dir():
            bank_dir = _find_bank_dir(src)
            kind = "dir"
            if bank_dir is None:
                return {"ok": False,
                        "error": "这个文件夹里没有 question.mdb，不是题库包"}
        else:
            if src.suffix.lower() not in (".zip",):
                return {"ok": False,
                        "error": "只支持 .zip 或文件夹（.7z/.rar 请先解压再选文件夹）"}
            kind = "zip"
            staging = _stage_dir()
            try:
                _extract(src, staging)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": "解压失败：%s" % exc}
            bank_dir = _find_bank_dir(staging)
            if bank_dir is None:
                return {"ok": False,
                        "error": "包里没有 question.mdb，不像是题库包"}

        files, size = _tree_stat(bank_dir)
        try:
            info = _read_bank(bank_dir)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "读不出题库里的题：%s" % exc}
        if info["questions"] <= 0:
            return {"ok": False,
                    "error": "题库里一道题都没读出来，这份不能用"}

        judge = _check_judge(bank_dir)

        from src import config
        cur = config.current_bank()
        cur_info = {}
        if cur:
            try:
                cur_info = _read_bank(Path(cur))
                cur_info["name"] = Path(cur).name
                cur_info["label"] = _cur_label()
            except Exception:  # noqa: BLE001
                cur_info = {"name": Path(cur).name}

        warnings = []
        if cur_info.get("questions"):
            diff = info["questions"] - int(cur_info["questions"])
            if diff < 0:
                warnings.append("题数比现在的题库少 %d 道（%d → %d）"
                                % (-diff, cur_info["questions"], info["questions"]))
            elif diff > 0:
                warnings.append("题数比现在的题库多 %d 道（%d → %d）"
                                % (diff, cur_info["questions"], info["questions"]))
            else:
                warnings.append("题数和现在的题库一样（%d 道）" % info["questions"])
            old_t, new_t = cur_info.get("by_type") or {}, info["by_type"]
            for t, n in sorted(new_t.items()):
                if old_t and n != old_t.get(t):
                    warnings.append("题型 %s：%s → %s"
                                    % (t, old_t.get(t, 0), n))
        if not judge["present"]:
            warnings.append("包里没有评分模块，导入后仍用程序内置的评分")

        blocked = ""
        try:
            from core import db
            flag = db().get_flag("session") if db() else None
            if flag:
                blocked = "正在上课，下课后才能换题库"
        except Exception:  # noqa: BLE001  读不到上课状态就不拦
            pass
        if not judge["ok"]:
            blocked = judge["msg"] or "评分模块自检没通过"

        return {"ok": True, "data": {
            "kind": kind, "path": str(src), "bank_dir": str(bank_dir),
            "name": bank_dir.name,
            "files": files, "size": size, "size_text": size_text(size),
            "questions": info["questions"], "rules": info["rules"],
            "by_type": info["by_type"],
            "judge": judge,
            "current": cur_info,
            "warnings": warnings,
            "blocked": blocked,
            "can_apply": not blocked,
        }}
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


# ----------------------------------------------------------------- 落地
def apply(src: str | Path, name: str = "") -> dict:
    """把包换成当前题库：旧版留档 → 新版补位 → 重载题目与评分 → 重出内容包。

    ★ "换"的语义是**替换**，不是"再多一套"：除了目标位置上的同名旧目录，当前
      正在用的那套（哪怕名字不同）也要一并挪进 ``_备份``。否则导进来一套叫别的
      名字的题库，总目录下就并存两套，下次重启按"最新粘进来的"规则很可能又跳回
      旧的那套 —— 老师看到的现象就是"导了没用"。
    """
    from src import bank as bankmod
    from src import config

    pre = precheck(src)
    if not pre.get("ok"):
        return pre
    data = pre["data"]
    if not data["can_apply"]:
        return {"ok": False, "error": data["blocked"] or "这个包现在不能导入"}

    src = Path(str(src))
    root = _banks_root()
    stage = None
    moved: list[tuple[Path, Path]] = []      # 已挪走的旧目录，回滚用
    try:
        # 准备新内容：目录直接用，zip 再解一次到临时目录（同分区才能 rename）
        if src.is_dir():
            new_dir = _find_bank_dir(src)
            if new_dir is None:
                return {"ok": False, "error": "这个文件夹里没有 question.mdb"}
        else:
            stage = _stage_dir()
            _extract(src, stage)
            new_dir = _find_bank_dir(stage)
            if new_dir is None:
                return {"ok": False, "error": "包里没有 question.mdb"}

        want = (name or data["name"] or new_dir.name).strip() or "题库"
        target = root / want
        new_abs = new_dir.resolve()
        if target.exists() and target.resolve() == new_abs:
            return {"ok": False, "error": "新包和现在用的是同一个目录，不需要导入"}

        def _backup_dir(d: Path) -> Path:
            bdir = root / BACKUP_DIR
            bdir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            b = bdir / ("%s_%s" % (d.name, stamp))
            i = 1
            while b.exists():
                i += 1
                b = bdir / ("%s_%s-%d" % (d.name, stamp, i))
            d.rename(b)
            return b

        # 要挪走的旧目录：目标位置上的同名目录 + 当前正在用的那套（可能名字不同）
        olds: list[Path] = []
        if target.exists() and target.resolve() != new_abs:
            olds.append(target)
        try:
            cur = Path(config.current_bank()) if config.current_bank() else None
        except Exception:  # noqa: BLE001
            cur = None
        if (cur is not None and cur.exists() and cur.resolve() != new_abs
                and all(cur.resolve() != p.resolve() for p in olds)):
            olds.append(cur)

        for d in olds:
            try:
                moved.append((d, _backup_dir(d)))
            except OSError as exc:
                _rollback(moved)
                return {"ok": False,
                        "error": "旧题库改名失败（可能还有人开着里面的文档，"
                                 "关掉 Office/WPS 再试）：%s" % exc}

        # 新版补位（同一分区内的 rename 是原子的）
        try:
            new_dir.rename(target)
        except OSError as exc:
            note = _rollback(moved)
            return {"ok": False, "error": "写入题库目录失败：%s%s"
                    % (exc, ("；" + note) if note else "")}

        # 重载：题目 → 评分 → 内容包
        loaded, msg = bankmod.load_bank(target)
        if not loaded:
            return {"ok": False, "error": "新题库载入失败：%s" % msg,
                    "rolled_back": _rollback(moved, target=target,
                                             new_dir=new_dir)}

        from src import judge_pkg
        judge_st = judge_pkg.status(force=True)
        info = {"questions": data["questions"], "by_type": data["by_type"],
                "files": data["files"], "size": data["size"],
                "size_text": data["size_text"]}

        pkg = {}
        try:
            from core import state as kstate
            svc = kstate.STATE.content_service
            if svc is not None:
                r = svc.rebuild()
                pkg = {"ok": bool(r.get("ok")),
                       "info": r.get("info") or {}, "diff": r.get("diff") or {},
                       "error": "" if r.get("ok") else str(r.get("reason") or "")}
        except Exception as exc:  # noqa: BLE001  出包失败不该让导入算失败
            pkg = {"ok": False, "error": str(exc)}

        return {"ok": True, "data": {
            "name": target.name, "path": str(target),
            "backup": str(moved[0][1]) if moved else "",
            "backups": [str(b) for _, b in moved],
            "info": info,
            "judge": {"engine": judge_st.get("engine"),
                      "ready": judge_st.get("ready"),
                      "version": judge_st.get("version"),
                      "msg": judge_st.get("msg"), "mode": judge_st.get("mode")},
            "content": pkg,
        }}
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


def _rollback(moved: list[tuple[Path, Path]], target: Path | None = None,
              new_dir: Path | None = None) -> str:
    """把新题库挪回去、旧题库按原路补回来。返回给界面看的一句话。"""
    note = ""
    try:
        if target is not None and new_dir is not None and target.exists():
            try:
                new_dir.parent.mkdir(parents=True, exist_ok=True)
                target.rename(new_dir)
            except OSError:
                shutil.rmtree(target, ignore_errors=True)
        for orig, bak in reversed(moved):
            try:
                if bak.exists() and not orig.exists():
                    bak.rename(orig)
            except OSError:
                pass
        if moved:
            note = "已换回原来的题库"
    except Exception as exc:  # noqa: BLE001
        note = "回滚没走完，旧题库还在 %s（%s）" % (
            "、".join(str(b) for _, b in moved), exc)
    return note


# ----------------------------------------------------------------- 查询
def backups() -> list:
    """看已留档的旧题库（给界面显示"可以恢复到哪一版"）。"""
    d = _banks_root() / BACKUP_DIR
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.iterdir(), key=lambda x: x.name, reverse=True):
        if not p.is_dir():
            continue
        files, size = _tree_stat(p)
        out.append({"name": p.name, "path": str(p), "files": files,
                    "size": size, "size_text": size_text(size)})
    return out
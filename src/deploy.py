# -*- coding: utf-8 -*-
"""发卷 / 重置 / 打开素材 / 环境检测。

发卷=把只读素材复制到"练习盘"（挂载成 Z: 的可写副本；挂载失败退回本机工作区）；
判分只在练习盘内进行，素材库永不被修改。
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import config, vdrive

LOCK_PREFIX = "~$"
TRASH_SUFFIX = ".trash-"


def _is_question_dir(p: Path) -> bool:
    """练习盘根下，哪些目录是"已发卷的题目录"。

    7.0.5 起练习盘是**空盘 + 按题抽取**：根下只会出现学生做过的题号目录
    （`Z:\\0301001\\`），不再有题库镜像（旧版才会在根上堆 `Exam/` `Net/`
    `media/` `Attachments/` `question.mdb`）。题目录一律以题号命名（纯数字，
    如 0301001），据此识别：不看题库、也不怕题库换成别的形态；万一旧版残留了
    题库目录，也不会被当成"发出去的卷"误清/误计数。
    """
    try:
        return p.is_dir() and p.name.isdigit()
    except Exception:
        return False


def _clear_dir(p: Path) -> bool:
    """安全地清空一个题号目录；清不了就保持原样并返回 False。

    ★ 不能直接 `rmtree`。Office/WPS 打开文档时那个文件删不掉，
      `rmtree(ignore_errors=True)` 会**先把能删的删完**再放弃 —— 结果报的错是
      「目录被占用」，实际上卷面已经被毁掉一半：学生既改不了、也重发不了，
      连「重置本题」都会在同一处再次失败（2026-12-09 实测：3 个文件里占用 1 个，
      清理后只剩被锁的那个，之后 deploy / ensure_deployed / reset 全部抛同一个
      RuntimeError）。

    两段式，两步都保证「失败 = 原卷完好」：
      ① 整份改名到 `<题号>.trash-<纳秒>`。同卷改名是原子的，最快。
         失败通常是因为**资源管理器正显示这个目录**（持有目录句柄）——
         学生刚点完「打开本题」就是这种状态，所以必须还有第二段。
      ② 逐个把子项搬进回收目录：某个文件被 Office 占住就搬不动，这时把
         已经搬走的**全部搬回原位**再返回 False，卷面依然完整。
         全部搬空即视为清理成功；空目录本身删不掉也没关系（调用方会用
         `mkdir(exist_ok=True)` 接着把新卷解压进去，空目录不影响）。
    """
    if not p.exists():
        return True
    trash = p.with_name("%s%s%d" % (p.name, TRASH_SUFFIX, time.time_ns()))
    try:
        p.rename(trash)
    except OSError:
        return _clear_by_move(p, trash)
    shutil.rmtree(trash, ignore_errors=True)
    return True


def _clear_by_move(p: Path, trash: Path) -> bool:
    """目录本身被占用时：搬空子项；搬不动就整体回滚，保证原卷不变。"""
    try:
        trash.mkdir(parents=True, exist_ok=True)
        items = list(p.iterdir())
    except OSError:
        return False

    moved: list[tuple[Path, Path]] = []
    ok = True
    for item in items:
        dest = trash / item.name
        try:
            item.rename(dest)
            moved.append((item, dest))
        except OSError:
            ok = False
            break

    if not ok:
        # 回滚：把已经搬走的搬回去，宁可清不掉，也不能留下半个卷面
        for src, dest in reversed(moved):
            try:
                dest.rename(src)
            except OSError:
                pass
        shutil.rmtree(trash, ignore_errors=True)
        return False

    shutil.rmtree(p, ignore_errors=True)
    shutil.rmtree(trash, ignore_errors=True)
    try:
        return (not p.exists()) or (not any(p.iterdir()))
    except OSError:
        return False


def _sweep_trash(root: Path) -> int:
    """清掉之前改名挂起的回收目录（当时有文件被占用，没删干净）。"""
    n = 0
    try:
        for d in list(root.iterdir()):
            if d.is_dir() and TRASH_SUFFIX in d.name:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    except Exception:
        pass
    return n


def work_dir(qid) -> Path:
    """本机工作区（练习盘不可用时的回退位置）。"""
    p = config.workspace_root() / str(qid)
    p.mkdir(parents=True, exist_ok=True)
    return p


def q_base(q) -> Path:
    """**考生答题文件夹** —— 官方评分标准的路径基准。

    练习盘上每题一个独立目录 `Z:\\<题号>`，题库里 `Exam/<题号>/` 的内容整份
    复制进去，于是卷面结构与题面完全一致：

    - Word/Excel/PPT：`Z:\\0301001\\WORD01\\1.docx`（题面"在 WORD01 文件夹中打开…"）
    - Windows：`Z:\\0607001\\WINKT\\…`（题面"在 WINKT 中完成…"）
    - 因特网：`Z:\\0801001\\Net\\net2601\\2601.html` —— 网页连 `Net` 这一级一起落位
      （官方 `qst_asw = Net\\net2601\\2601.html`），答卷存进同级的 `NET001\\`
      （题面"保存到考生答题文件夹下的 NET001 文件夹"）。

    每题一个目录还有个好处：模考抽多题时互不覆盖（13 道 Windows 题都叫 WINKT）。
    """
    z = vdrive.drive_path()
    if z:
        return z / str(q.get("code") or q.get("id"))
    return work_dir(q.get("id"))


def exam_dir(q):
    """考场目录名（WORD01 / EXCEL01 / PPT10 / WINKT）。

    因特网题**没有**这一层（返回空串）：它的网页按 `Net/<站点>/` 落位
    （层级见 q_base），答卷目录另由 answer_dir 表示。
    """
    return q.get("exam_dir") or ""


def answer_dir(q):
    """因特网题的答卷文件夹名（NET001…NET012，每题不同；其它科目为空串）。

    题面："保存到考生答题文件夹下的 NET001 文件夹中"——学生另存的图片 / 网页 /
    下载的文件全部落在这里，官方判分规则也以 `NET001\\小花.jpg` 为准。
    """
    if q.get("type") != "net":
        return ""
    return q.get("answer_dir") or ""


def answer_root(q) -> Path:
    """答卷文件夹（练习盘上）；该题没有答卷目录时退回考生答题文件夹。"""
    d = answer_dir(q)
    base = q_base(q)
    return (base / d) if d else base


def exam_root(q) -> Path:
    """考场目录（素材实际所在层）= 考生答题文件夹 / 考场目录名。"""
    base = q_base(q)
    d = exam_dir(q)
    return (base / d) if d else base


def src_dir(q):
    """题库里该题的素材目录（`Exam/<题号>`；因特网为 `Net/<站点>`）。"""
    d = q.get("asset_dir")
    if not d:
        return None
    return Path(config.assets_root()) / d


def _copy_into(src: Path, dst: Path):
    """把 src 的内容复制进 dst（保留 dst 自身）。

    用 copytree 而不是自己 walk：空目录（Windows 题的 EXAMxx、因特网题的
    NET001）必须一并建出来，否则学生打开就是空文件夹、判分必然 0 分。
    """
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)


def _rule_paths(q) -> list:
    """评分标准里出现过的相对路径（去重，保持顺序）。

    官方评分标准的 ``rule_para`` 字段长这样：
        ``WINKT\\EXAM6-2\\我的作文.docx//YES``   ← 路径 // 参数
        ``NET001\\小花.jpg//52585``
        ``17//成功者``                            ← 不是路径（Word 题的参数）
    取第一个 ``//`` 之前的部分，且必须含分隔符才算路径。
    """
    out = []
    seen = set()
    for st in (q.get("steps") or []):
        for r in list(st.get("asserts") or []) + list(st.get("select") or []):
            para = str(r.get("rule_para") or "")
            p = (para.split("//", 1)[0] if "//" in para else para).strip()
            if not p:
                continue
            p = p.replace("/", "\\").strip("\\")
            if "\\" not in p:
                continue                       # 只有一层（"17"）不是路径
            parts = p.split("\\")
            if ".." in parts or ":" in p:
                continue                       # 防逃出答题文件夹
            if p not in seen:
                seen.add(p)
                out.append(p)
    return out


def _ensure_rule_dirs(q, dst: Path) -> list:
    """按评分标准补建**缺失的目录**（只建目录，不造文件）。

    为什么必须有这一步：官方题库里 Windows 题的操作目录（``EXAM6-2``…）、
    因特网题的答卷目录（``NET001``）**本来就是空的**；而有些拷贝方式
    （FTP / 网盘 / Git / 部分压缩工具）不传空目录 —— 题面写着
    "在 WINKT\\EXAM6-2 里…"，盘上却什么都没有，学生打开是个空文件夹，
    **判分必然 0 分**，而且看不出原因。

    3.x 靠 ``tools/_fix_missing_dirs.py`` 离线补题库副本（一次性）；
    这里做**运行时兜底**：题库残缺也能自己长出来，不用重新传题库。

    ★ 4.1.3 修复：**不能补出「学生要自己新建的文件夹」**。旧版把规则里
      出现的所有父目录一律建出来，于是 0618001（新建"图片"）、0619001
      （重命名成"学习笔记"）、0621001（新建"练习文件夹/资料"）、
      061134001（新建"练习"）发完卷这些文件夹就已存在 —— 什么都不做
      也白得 4~5 分。现在把官方判分里 ``文件夹是否存在 …//YES`` 的目标
      路径列进 ``student_dirs``，补建时整条跳过。操作目录（EXAM6-2 等）
      照常补，题库素材里本来就有的目录也早已由 ``_copy_into`` 复制过来。
    """
    student_dirs = set()
    for st in (q.get("steps") or []):
        for r in list(st.get("asserts") or []) + list(st.get("select") or []):
            if str(r.get("prop_no") or "") != "21002":
                continue
            bits = str(r.get("rule_para") or "").split("//")
            if len(bits) < 2 or bits[1].strip().upper() != "YES":
                continue
            rel = bits[0].strip().replace("/", "\\").strip("\\")
            parts = rel.split("\\")
            if len(parts) < 2 or ".." in parts or ":" in rel:
                continue
            student_dirs.add(os.path.normcase(rel))

    made = []
    for rel in _rule_paths(q):
        folder = os.path.dirname(rel)
        if not folder or os.path.normcase(folder) in student_dirs:
            continue
        p = dst / folder
        if p.exists():
            continue
        try:
            p.mkdir(parents=True, exist_ok=True)
            made.append(folder)
        except Exception:
            pass
    return made


def _ensure_initial_objects(q, dst: Path) -> list:
    """补建「题面要求学生删除 / 重命名 / 移走、但题库没给」的初始对象。

    官方规则里第二参数为 ``NO`` 的文件系统断言，语义是「操作完成后该对象
    应不存在」——它隐含**发卷时该对象必须存在**，否则学生无从删、无从改名，
    而且什么都不做就会被判成"已删除"白得分。

    0616001 整题没有素材目录（``asset_dir = None``）：题面要求删除
    ``WINKT\\EXAM15-1\\临时`` 文件夹，题库里却连这个文件夹都没有 →
    空白卷白得 5 分。那里补一个空目录即可，不改题库文件。

    ★ 5.0.4 修：0619001 之前完全空白（``Exam\\0619001`` 整目录只有两个空
      文件夹，题库拷贝时空目录被丢掉，连 ``asset_dir`` 都变成 None）。
      题面要求"把 EXAM18-1 里的『课堂笔记』改名成『学习笔记』、把『数学笔记』
      移进『学习笔记』" —— 盘上却只有空的 ``WINKT\\EXAM18-1``，学生打开
      什么都做不了。这类**被改名 / 被移走的对象**在规则里也是 ``NO``，
      但计分为 0（它只是"改完之后不该在这里"的旁证），旧版据此跳过，
      于是卷面缺件。

    ★ 怎么区分"要预置"和"学生自己造"：看**同一题里是否存在一条 YES 断言
      指向完全相同的路径**。
        · 0611001「新建 我的文档」→ YES 与 NO 都是 ``EXAM10-1\\我的文档``
          → 是学生自己造的，预置会白送 5 分 → 跳过。
        · 0619001「把 课堂笔记 改名」→ YES 是 ``EXAM18-1\\学习笔记``、
          NO 是 ``EXAM18-1\\课堂笔记`` → 路径不同 → 是初始素材 → 必须预置。
      预置之后判分只会**更严**（NO 那半不再白送），不会更松。
    ★ 只在 ``deploy()`` 真正发卷时跑；已存在的对象不重建。学生删掉之后
      ``ensure_deployed`` 不会重新发卷，所以不会被补回去。
    """
    # 同一题里所有 YES 目标的规范化路径（判断"是不是学生自己造的"）
    yes_paths = set()
    for st in (q.get("steps") or []):
        for r in list(st.get("asserts") or []) + list(st.get("select") or []):
            if str(r.get("prop_no") or "") not in ("21001", "21002"):
                continue
            bits = str(r.get("rule_para") or "").split("//")
            if len(bits) < 2 or bits[1].strip().upper() != "YES":
                continue
            yes_paths.add(os.path.normcase(
                bits[0].strip().replace("/", "\\").strip("\\")))

    made = []
    for st in (q.get("steps") or []):
        for r in list(st.get("asserts") or []) + list(st.get("select") or []):
            prop = str(r.get("prop_no") or "")
            if prop not in ("21001", "21002"):
                continue
            bits = str(r.get("rule_para") or "").split("//")
            if len(bits) < 2 or bits[1].strip().upper() != "NO":
                continue
            rel = bits[0].strip().replace("/", "\\").strip("\\")
            parts = rel.split("\\")
            if len(parts) < 2 or ".." in parts or ":" in rel:
                continue            # 防逃出答题文件夹
            if prop == "21002":
                # 目录：只要是"被改名 / 被移走 / 被删除"的对象就补齐；
                # 若它同时是某条 YES 的目标，说明是学生要新建的，跳过。
                if os.path.normcase(rel) in yes_paths:
                    continue
            else:
                # 文件：仍只认计分断言，pnt=0 的探测路径不造空文件
                if float(r.get("rule_pnt") or 0) <= 0:
                    continue
            p = dst.joinpath(*parts)
            if p.exists():
                continue
            try:
                if prop == "21002":
                    p.mkdir(parents=True, exist_ok=True)
                else:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b"")
                made.append(rel)
            except Exception:
                pass
    return made


def deploy(q) -> Path:
    """把该题素材发到练习盘，返回**考生答题文件夹**。

    素材被 Office 占用等复制失败会抛异常（带可读原因），由调用方提示。
    """
    src = src_dir(q)
    dst = q_base(q)
    if dst.exists() and not _clear_dir(dst):
        # 改名都失败 = 目录本身被占用。此时 _clear_dir 保证**原卷分毫未动**，
        # 所以文案要明确告诉学生「你的作答没丢」，否则他会以为软件把题弄坏了。
        raise RuntimeError(
            f"无法更新答题文件夹 {dst}：里面有文件正被占用（Office/WPS 打开着？）。"
            "你刚才的作答还在，关掉文档后再点一次就行。")
    _sweep_trash(dst.parent)
    dst.mkdir(parents=True, exist_ok=True)
    rel = (q.get("asset_dir") or "").replace("\\", "/").strip("/")
    try:
        if q.get("type") == "net":
            # 因特网题：网页按题库层级整份落位 —— Z:\<题号>\Net\<站点>\<入口>.html
            # （官方 qst_asw 就是这么写的）。注意不能摊到顶层：那样入口虽能打开，
            # 但与官方卷面层级不符，且判分/复核都对不上号。
            if src is not None and src.exists() and rel:
                _copy_into(src, dst / rel)
            # 题面要求把答卷存进"考生答题文件夹下的 NET001"：考试时由考场预置，
            # 我们必须先建出这一层空目录，学生才有地方"另存为/下载到这里"。
            ad = answer_dir(q)
            if ad:
                (dst / ad).mkdir(parents=True, exist_ok=True)
        elif src is not None and src.exists():
            _copy_into(src, dst)
        # 补建评分标准提到、但题库里没有的空目录（题库拷贝丢空目录时的兜底）
        _ensure_rule_dirs(q, dst)
        # 补建「要删除/移走却没随题库发下来」的初始对象（0616001 一类）
        _ensure_initial_objects(q, dst)
    except shutil.Error as e:
        raise RuntimeError(
            f"复制素材失败（文件可能正被 Office/WPS 打开，请先关闭）：{e}") from e
    except OSError as e:
        raise RuntimeError(f"复制素材失败：{e}") from e
    return dst


def reset(q) -> Path:
    return deploy(q)


def target_path(q):
    """学生要打开的那个素材（练习盘上）。

    Office/Windows：考场目录里的文档（`Z:\\0301001\\WORD01\\1.docx`）；
    因特网：网页入口（`Z:\\0801001\\Net\\net2601\\2601.html`）——它比考场目录
    多一层 `Net`，不能套 exam_root 的"单层考场目录"模型。
    """
    t = q.get("target")
    if q.get("type") == "net":
        rel = (q.get("asset_dir") or "").replace("\\", "/").strip("/")
        p = (q_base(q) / rel) if rel else q_base(q)
    else:
        p = exam_root(q)
    return (p / t) if t else p


def original_path(q):
    """题库里的原件，用作"删除行/插入页"等操作的基线。"""
    t = q.get("target")
    s = src_dir(q)
    if s is None:
        return None
    ex = exam_dir(q)        # 因特网题为空：src_dir 已经是站点层，不再下探
    base = (s / ex) if ex else s
    return (base / t) if t else base


def judge_root(q):
    """判分根目录：官方规则里的相对路径以此为起点（= 考生答题文件夹）。"""
    return q_base(q)


def _deployed_ok(q) -> bool:
    """卷面是否已按**当前题库结构**发好。

    判据：考生答题文件夹存在且非空；Office/Windows 题还必须有"考场目录"那一层，
    且目标文档就位；因特网题要有答卷文件夹（NET001）与网页入口。旧版软件按错误
    层级发过的卷会缺这些（症状：打开就提示"素材不存在"），必须识别出来重发。
    """
    base = q_base(q)
    if not base.exists():
        return False
    try:
        if not any(base.iterdir()):
            return False            # 目录在但是空的（上一轮被清过）
    except Exception:
        return False
    if q.get("type") == "net":
        ad = answer_dir(q)
        if ad and not (base / ad).is_dir():
            return False            # 旧版发卷没建答卷文件夹 → 学生无处存答案
        return target_path(q).exists()
    ex = exam_dir(q)
    if ex and not (base / ex).exists():
        return False
    if q.get("target"):
        return target_path(q).exists()
    return True


def _repair_blank_initial_objects(q, base: Path) -> list:
    """给"旧版从没发过初始对象"的题补一次卷面（5.0.4 迁移）。

    为什么单独一条通道、而不是塞进 ``_deployed_ok``：
      ``ensure_deployed`` 的契约是"结构正确的成果原样保留"。若把"初始对象缺失"
      直接算成"没发好"，学生会遇到更糟的事 —— 他刚把「课堂笔记」改名成
      「学习笔记」，下次打开又被重新发一次卷，做的东西全没了。

    所以这里加了两个严苛前提，同时满足才动手：
      ① 该题的 NO 目录**全部是 pnt=0**（计分 0 的旁证）。旧版只给 pnt>0 的
         NO 建对象，pnt=0 的一律没建过 —— 也就是说这些对象**从来没在盘上出现过**，
         补出来不可能"撤销学生已得的分数"（0616001 的「临时」pnt=5，不走这条路）。
      ② 同题**所有 YES 目标都不存在**（= 一点进展都没有）。
         一旦学生动过手，至少会造出一个 YES 目标，这条通道就自动关闭。

    幂等：对象已经在就不重建，所以重复调用没有副作用。
    """
    if q.get("type") not in ("win", "net"):
        return []
    base = q_base(q)
    if not base.exists():
        return []

    no_dirs, yes_paths = [], []
    for st in (q.get("steps") or []):
        for r in list(st.get("asserts") or []) + list(st.get("select") or []):
            prop = str(r.get("prop_no") or "")
            if prop not in ("21001", "21002"):
                continue
            bits = str(r.get("rule_para") or "").split("//")
            if len(bits) < 2:
                continue
            rel = bits[0].strip().replace("/", "\\").strip("\\")
            if len(rel.split("\\")) < 2 or ".." in rel or ":" in rel:
                continue
            flag = bits[1].strip().upper()
            if flag == "YES":
                yes_paths.append(rel)
            elif flag == "NO" and prop == "21002":
                if float(r.get("rule_pnt") or 0) <= 0:
                    no_dirs.append(rel)
                else:
                    return []          # 有计分 NO → 旧版本来就发过，不走迁移
    if not no_dirs:
        return []
    if any(base.joinpath(*p.split("\\")).exists() for p in yes_paths):
        return []                      # 学生已经动过手，绝不插回去
    if not any(not base.joinpath(*p.split("\\")).exists() for p in no_dirs):
        return []                      # 对象都在，无事可做
    return _ensure_initial_objects(q, base)


def ensure_deployed(q):
    """练习盘上还没有素材、或卷面层级与当前题库不符时就自动发卷。

    已有**结构正确**的成果则原样保留，不清学生已做的内容。
    """
    # 顺手清掉上次遗留的回收目录（当时占用没删干净的）。放在这里而不是只在
    # deploy() 里：复用打开走不到 deploy，残留会一直挂在 Z: 根上。
    _sweep_trash(q_base(q).parent)
    if not _deployed_ok(q):
        deploy(q)
    else:
        _repair_blank_initial_objects(q, q_base(q))
    return target_path(q)


def clean_workspace(keep_ids=None):
    """清空学生做的题（练习盘上的发卷目录；未挂载时清空本机工作区）。

    练习盘是"空盘 + 按题抽取"，根下只有题号目录，逐个删掉即可；
    素材原件在题库里，下次打开自动重新发卷。
    """
    z = vdrive.drive_path()
    if z:
        _sweep_trash(z)
        removed = 0
        for d in list(z.iterdir()):
            if not _is_question_dir(d):
                continue
            _clear_dir(d)
            removed += 1
        return removed
    root = config.workspace_root()
    _sweep_trash(root)
    keep = {str(i) for i in (keep_ids or [])}
    removed = 0
    for d in list(root.iterdir()):
        if not d.is_dir() or (keep and d.name in keep):
            continue
        _clear_dir(d)
        removed += 1
    return removed


# --------------------------------------------------------------------------
# 全部重做（一键重置）
# --------------------------------------------------------------------------
def count_deployed():
    """已发卷的题目数（只数题号目录）。

    "全部重做"前后各取一次，用来向学生说明究竟重置了多少道题。
    练习盘是空盘 + 按题抽取，根下的目录就是发出去的卷。
    """
    z = vdrive.drive_path()
    if z:
        return sum(1 for d in z.iterdir() if _is_question_dir(d))
    root = config.workspace_root()
    if not root.exists():
        return 0
    return sum(1 for d in root.iterdir() if d.is_dir())


def locked_files():
    """扫描卷面上仍被 Office 占用的文档（~$ 锁文件）。

    "全部重做"要整目录删除：文档还开着时删除会失败，留下半清空的卷面，
    所以执行前先用它拦住，提示学生先保存并关闭。
    """
    z = vdrive.drive_path()
    roots = [z] if z else [config.workspace_root()]
    out = []
    for root in roots:
        try:
            if not root.exists():
                continue
            for d in root.iterdir():
                if not (d.is_dir() and (d.name.isdigit() or not z)):
                    continue
                for p in d.rglob(LOCK_PREFIX + "*"):
                    if p.is_file():
                        out.append(p)
        except Exception:
            continue
    return out


def reset_all():
    """一键重置全部题目素材：删除所有已发卷的答题副本。

    素材库（题源）永远不会被改动——学生下次打开任意题目时按原件重新发卷，
    等价于全部题目回到"未作答"的初始状态。返回被清除的题目目录数。
    """
    n = count_deployed()
    clean_workspace()
    return n


def open_target(q):
    """用系统关联程序打开（装 Office 走 Office，装 WPS 走 WPS）。"""
    q = dict(q)
    p = ensure_deployed(q)
    if p is None:
        return False, "未找到素材"
    path = p if p.is_file() else (target_path(q) or p)
    if not path.exists():
        return False, f"素材不存在：{path}"
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))          # noqa: S606
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True, str(path)
    except Exception as e:
        return False, f"打开失败：{e}"


def open_workspace(q):
    """打开"题目目录"（练习盘上那道题的文件夹）：

    - Windows 题：`Z:\\<题号>` —— **考生答题文件夹**，WINKT 在里面。
      开到这一层是刻意的选择：题面写"在文件夹 WINKT 中完成如下操作"，
      让学生从自己的答题文件夹进 WINKT，层级与真实考试一致。
      （曾一度直接开 `Z:\\<题号>\\WINKT`，学生看不到"这是第几题的文件夹"，
       也不便于回到上层做跨文件夹的移动/复制，已按用户要求改回。）
    - Office 题：`Z:\\<题号>\\WORD01` —— 里面是要操作的文档；
    - 因特网题：`Z:\\<题号>\\NET001` —— 题面要求把答卷存进这个文件夹，
      直接打开它，学生"另存为"时就不用再自己找路径。

    首次打开时练习盘上可能还没发卷，必须先 ensure_deployed，
    否则会弹出一个空文件夹。
    """
    try:
        ensure_deployed(q)          # 已部署则原样返回，不会清掉做题成果
    except Exception as e:
        return False, f"发卷失败：{e}"
    t = q.get("type")
    if t == "net":
        p = answer_root(q)
    elif t == "win":
        p = q_base(q)               # 题号目录：WINKT 在里面
    else:
        p = exam_root(q)
    if not p.exists():
        return False, f"素材未就位：{p}"
    try:
        os.startfile(str(p))                # noqa: S606
        return True, str(p)
    except Exception as e:
        return False, f"打开失败：{e}"


def is_locked(q) -> bool:
    """Office 打开文档时会生成 ~$ 锁文件。"""
    p = target_path(q)
    if not p:
        return False
    d = p.parent
    if not d.exists():
        return False
    name = p.name
    for f in os.listdir(d):
        if f.startswith(LOCK_PREFIX) and name.startswith(f[len(LOCK_PREFIX):]):
            return True
    return False


# --------------------------------------------------------------------------
# 环境检测
# --------------------------------------------------------------------------
def _has_progid(progid):
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid))
        return True
    except Exception:
        return False


def detect_env():
    """返回 {'word': 'Office'|'WPS'|None, ...}。"""
    office = {"word": "Word.Application", "excel": "Excel.Application",
              "ppt": "PowerPoint.Application"}
    wps = {"word": "KWPS.Application", "excel": "KET.Application",
           "ppt": "WPP.Application"}
    out = {}
    for k in ("word", "excel", "ppt"):
        if _has_progid(office[k]):
            out[k] = "Office"
        elif _has_progid(wps[k]):
            out[k] = "WPS"
        else:
            out[k] = None
    return out


def env_summary(env=None):
    env = env or detect_env()
    name = {"word": "Word", "excel": "Excel", "ppt": "PPT"}
    parts = [f"{name[k]}:{v or '未安装'}" for k, v in env.items()]
    return "  ".join(parts)




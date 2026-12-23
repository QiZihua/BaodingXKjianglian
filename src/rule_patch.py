# -*- coding: utf-8 -*-
"""题库规则修正（代码层，不改动官方 question.mdb）。

针对已确认的评分 bug 做**精确、可回退、幂等**的修正。所有改动只在内存里的
``BankData`` 上发生，官方题库文件原样不动（遵守"题库素材永不改动"约定）。

已修正项（来自 bug收集.txt + _dbg_rules 核对）：
- 0502023 / 0502026：填充色期望由 青绿(VBA索引14) 改为 绿(索引10)，对齐题面"绿色"。
- 050211042 / 050211047：删除"插入标题行"之前的过时公式断言（第2行起），
  保留插入后的正确断言（第3行起）。数据因插入标题行整体下移一格。
- 0502011：黑体字体 由空操作的选定器(pnt=0) 改为计分断言；补"合并居中"断言；
  重平衡分值，使该小题仍满分 10。
- 0610001 / 0612001：复制类考点的判分点被官方写成了**源路径**（源本就存在 →
  什么都不做也白得 5 分）。改为目标路径（与其 select 一致）。

如后续题库更新使这些规则失效，直接删掉对应分支即可。

7.1.0 起配套 ``tools/rules.patch.json`` 修订台账：每条改动写明"改了什么、为什么、
期望满分"，``audit()`` 做代码/台账/题库三方对账，``tools/audit_rule_patch.py``
当门禁跑。台账与本文件必须同步改，否则门禁红。
"""
import json
import re
from pathlib import Path

# 0502011 重平衡后的分值（合计 10，与小题原满分一致）。
# 题面要求：A1:N1 合并居中 + 黑体 + 16 号字 + MIN 公式。官方规则只给了
# 「黑体(pnt=0 空操作) + 字号16(5) + MIN公式(5)」，不但漏了"合并居中"这一考点，
# 黑体还是个不计分的选定器。下面把四个考点都计分，且总和仍为 10：
#   合并居中 3 + 黑体 2 + 字号16 1 + MIN公式 4 = 10
P011_MERGE_PNT = 3.0     # 合并居中（官方原本漏掉的考点）
P011_FONT_PNT = 2.0      # 字体黑体
P011_SIZE_PNT = 1.0      # 字号16
P011_FORMULA_PNT = 4.0   # MIN 公式（原为 5，腾出分值给合并/字体）
# 补丁行的身份（负数段 = 程序补的规则；官方 rule_id 全为正整数）
P011_MERGE_RID = -101


def _name(rule, bd):
    """属性基础名：去掉官方名里的 ``(参数规格)`` 与 ``***`` 前缀。

    官方 ``prop_name`` 常把参数步骤写在括号里，例如
    ``"EXCEL表格-单元格填充色(行//列//颜色号或RGB值)"``，而其它代码
    （checker/ruleengine.base_name、本文件各 patcher）都按"去掉括号的
    基础名"比较。若直接拿 ``prop_name`` 原串做 ``==``，会**永远匹配不上**，
    导致所有补丁静默失效（之前一次实装就是这样：补丁跑了但规则纹丝未动）。
    """
    nm = bd.prop_name(rule.get("prop_no"), rule.get("prop_no_x")) or ""
    nm = re.sub(r"^\*+", "", nm).strip()
    return nm.split("(")[0].strip()


def _prop_no_by_name(bd, target):
    """按基础名在 bd.props 里查属性编号（用于"补一条官方遗漏的考点"）。"""
    for no, p in bd.props.items():
        if _name({"prop_no": no, "prop_no_x": p.get("prop_no_x")}, bd) == target:
            return no
    return None


def _parts(rule, bd):
    return bd.split_para(rule)


def _set_para(rule, parts):
    rule["rule_para"] = "//".join(parts)


def _patch_0502023(q, bd):
    # 单元格填充色：['1','1','14'] -> 绿(索引10)
    for r in q.rules:
        if _name(r, bd) == "EXCEL表格-单元格填充色":
            p = _parts(r, bd)
            if len(p) >= 3 and p[2] == "14":
                p[2] = "10"
                _set_para(r, p)


def _patch_0502026(q, bd):
    # 区域填充绿色：['B3:B11','14'] -> 绿(索引10)
    for r in q.rules:
        if _name(r, bd) == "EXCEL表格-区域填充色":
            p = _parts(r, bd)
            if len(p) >= 2 and p[1] == "14":
                p[1] = "10"
                _set_para(r, p)


def _patch_title_row_formula(q, bd):
    """删除"插入标题行"前的过时公式断言（第2行起，start=2）。

    正确断言是 row=3 / start=3（标题行插入后数据下移一格）；过时的那条
    row=2 / start=2 现在指向表头行（如 G2='平均分'），必然判错。
    """
    kept = []
    for r in q.rules:
        if (_name(r, bd) == "EXCEL表格-单元格计算公式-等价比较"):
            p = _parts(r, bd)
            # 过时断言特征：首参=基准行"2" 且 末参=源数据起始"2"
            if len(p) >= 5 and p[0] == "2" and p[-1] == "2":
                continue
        kept.append(r)
    q.rules = kept


def _patch_0502011(q, bd):
    """0502011：补"合并居中"考点 + 让"黑体"计分 + 重平衡分值到 10。

    题面要求 A1:N1 合并居中 + 黑体 + 16 号字 + MIN 公式，但官方规则只给了
    「黑体(pnt=0，空操作) + 字号16(5) + MIN公式(5)」——既漏了合并居中这个考点，
    黑体也因 pnt=0 成了不计分的选定器。修正：黑体改计分断言、补合并居中断言
    （官方没有可克隆的原型，按属性名查到 prop_no 新建一条）、并重新分配分值，
    使该小题满分仍是 10。

    幂等：已存在 合并居中(A1:N1//YES) 断言则不再补；分值也只在尚未被打过补丁时改写。
    """
    # 1) 现有规则改分值：黑体 / 字号16 / MIN公式
    for r in q.rules:
        nm = _name(r, bd)
        if nm == "EXCEL表格-单元格字体":
            r["rule_pnt"] = P011_FONT_PNT
        elif nm == "EXCEL表格-单元格字号":
            r["rule_pnt"] = P011_SIZE_PNT
        elif nm == "EXCEL表格-单元格计算公式-等价比较":
            r["rule_pnt"] = P011_FORMULA_PNT

    # 2) 补"合并居中"断言（官方原本漏掉），**按题面顺序插在字体断言之前**。
    #    题面第 1 小题的语序是"合并居中 → 字体黑体 → 大小16"，所以合并这条
    #    必须排在字体断言之前。若图省事追加到规则末尾，就会落在第 2 小题的
    #    公式断言之后——而 _assign_subs 是"顺序单调不减"的（官方指令流与题面
    #    小题都从前往后），此时它只能把整串计分点全部归到第 1 小题，评分详情里
    #    两个小题就被并成了一个块（用户实机截图遇到的正是这个）。
    already = any(_name(r, bd) == "EXCEL表格-区域-合并否"
                  and (r.get("rule_para") or "") == "A1:N1//YES"
                  for r in q.rules)
    if not already:
        no = _prop_no_by_name(bd, "EXCEL表格-区域-合并否")
        if no is not None:
            idx = len(q.rules)
            for i, r in enumerate(q.rules):
                if float(r.get("rule_pnt") or 0) > 0:
                    idx = i          # 插到第一条计分断言之前（选定器之后）
                    break
            q.rules.insert(idx, {
                # ★ 7.1.0：程序补的规则也要有稳定身份。官方 rule_id 都是正整数，
                #   负数段留给补丁行，台账/判分明细/提示都按它对齐；
                #   改这里的编号等于换身份，历史明细会对不上，别随手动。
                "rule_id": P011_MERGE_RID,
                "prop_no": no,
                "prop_no_x": "",
                "rule_pnt": P011_MERGE_PNT,
                "rule_para": "A1:N1//YES",
                "rule_oper": "",
                "rule_cmnt": "合并居中",
            })


def _patch_copy_para(q, bd, wrong_rel, right_rel):
    """把"复制"考点的判分点从源路径改到目标路径。

    官方把第 1 小题（复制 A→B）的判分点写成了 **源路径** ``A\\x``，而源文件
    本来就在那里，于是**什么都不做也得 5 分**。同一题的 select（pnt=0）却正确
    指向目标 ``B\\x`` —— 说明是断言写错，不是题意有变。

    幂等：只改``文件是否存在``且路径恰为 ``wrong_rel`` 的计分断言。
    """
    for r in q.rules:
        if _name(r, bd) != "文件是否存在":
            continue
        if float(r.get("rule_pnt") or 0) <= 0:
            continue
        p = _parts(r, bd)
        if len(p) >= 2 and p[0] == wrong_rel and (p[1] or "").strip().upper() == "YES":
            p[0] = right_rel
            _set_para(r, p)


def _patch_0610001(q, bd):
    # 1.将EXAM9-1的"数据.xlsx"复制到EXAM9-2，2.再重命名为"统计.xlsx"。
    #   两步是连续的：复制后**必须**重命名，最终 EXAM9-2 里只应有"统计.xlsx"，
    #   "数据.xlsx"只是中间态，不应单独计分——否则学生只复制不重命名
    #   （EXAM9-2\数据.xlsx 存在）也会白得第 1 小题的 5 分。
    #   所以第 1 小题（复制）的判分点直接指向最终成果"统计.xlsx"存在，
    #   与第 2 小题（重命名）一致：做对（复制+重命名）才满分，只复制得 0 分。
    _patch_copy_para(q, bd, r"WINKT\EXAM9-1\数据.xlsx", r"WINKT\EXAM9-2\统计.xlsx")


def _patch_0612001(q, bd):
    # 1.将EXAM11-1的"example1.txt"复制到EXAM11-2 → 应判 EXAM11-2 下存在
    _patch_copy_para(q, bd, r"WINKT\EXAM11-1\example1.txt",
                     r"WINKT\EXAM11-2\example1.txt")


def _patch_dup_textbox(q, bd):
    """【7.2.0 撤销，勿重新注册】「插入文本框」重复断言不能用 pnt=0 去重。

    0407001 / 0414001 / 0417001 / 0421001 / 0430001 确实各有一处官方 bug：同一个
    文本框被写成两条 ``Ppt-选定对象`` 断言（一条带文字约束、一条空），两条都计分，
    规则合计 11~12 而小题满分 10，学生做对一次拿两份分。

    但 ``rule_pnt == 0`` 在本系统里**不是"不计分"，而是选定器**：它把上下文指到
    某对象、自成一步，并接管其后的断言（见 src/checker/ops_ppt.py 文件头）。
    7.2.0 实测把空文字那条置 0 后，0407001 由「4 步 / 第 3 步 3 条 check」变成
    「5 步 / 第 3 步 1 条 check」，学生端步骤列表与判分脉络都被改坏，金标 20 题
    当场抓到（.steps got=5 want=4）。

    正解要动判分器本身（选定器不参与 steps 的 check 计数，或允许"互斥两条"），
    属 7.3.0 议题。在那之前保持官方规则原样：宁可多算 1~2 分，也不让学生端步骤
    错位。详见 docs/项目记忆.md 的 7.2.0 条目。
    """
    return


_PATCHERS = {
    "0502023": _patch_0502023,
    "0502026": _patch_0502026,
    "050211042": _patch_title_row_formula,
    "050211047": _patch_title_row_formula,
    "0502011": _patch_0502011,
    "0610001": _patch_0610001,
    "0612001": _patch_0612001,
    # 7.2.0：「插入文本框」重复断言的去重已撤销（见 _patch_dup_textbox 注释），
    # 等判分器支持"选定器不计 check"后再在 7.3.0 恢复。
}

# 修订台账：每条补丁的身份证。执行体是本文件，台账是它的说明与对账依据；
# 只看代码不知道"为什么改"，只留文档又没人守，所以两边都要。
LEDGER = Path(__file__).resolve().parents[1] / "tools" / "rules.patch.json"


def ledger() -> dict:
    """读修订台账；文件缺失（如冻结后没带 tools/）时返回空，不阻断做题。"""
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    except Exception:
        return {}


def audit(bd) -> list[str]:
    """台账 vs 代码 vs 题库对账，返回问题清单（空 = 一致）。

    发现的问题不抛异常：课堂上题库换个版本也不能让学生做不了题，
    由 ``tools/audit_rule_patch.py`` 在出包前当门禁拦住。
    """
    book = ledger()
    entries = book.get("entries") or []
    if not entries:
        return ["台账缺失或为空（tools/rules.patch.json）"]
    issues: list[str] = []
    led = {str(e.get("qid") or "") for e in entries}
    code = set(_PATCHERS)
    if led - code:
        issues.append(f"台账里有、代码里没有：{sorted(led - code)}")
    if code - led:
        issues.append(f"代码里有、台账里没登记：{sorted(code - led)}")
    want = (book.get("bank") or {}).get("rule_count")
    have = sum(len(q.rules or []) for q in bd.questions.values())
    if want and int(want) != have:
        issues.append(f"rule 行数 {have} ≠ 台账记录的 {want}（题库可能换了版本）")
    return issues


def patch_bankdata(bd):
    """对加载到内存的题库做评分规则修正。在 bank._translate 之前调用。"""
    for q in bd.questions.values():
        no = str(q.no or "")
        fn = _PATCHERS.get(no)
        if fn:
            fn(q, bd)

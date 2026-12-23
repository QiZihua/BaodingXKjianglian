"""按 Office 2010 中文版术语校订 hints.json 的 path_hint。

规则：
  1. 提示只给「界面路径」，不给具体取值（具体颜色/字号/磅值以题面为准）；
  2. 术语用 Office 2010 中文版真实按钮名（如「填充颜色」「自动换行」「效果选项」「分隔线」）；
  3. 一个评分点只给一条可照做的路径，不再出现「图片 / 横排文本框」这种两条路混写；
  4. **函数不是算式**：判分参数里出现 ``=SUM(`` 这类函数公式时，提示必须走「插入函数」，
     不能只说「输入 = 开头的公式」（0502004 那道题就是这么把「SUM 函数」提示成了「公式计算」）。

优先级：``hints_review.json``（2026-12-22 人工逐条校验结论，key = ``<题号>#<第几点>``）
> 函数分支 > ``OVERRIDE``（脚本内个别硬骨头）> 各学科术语表 / 关键词规则。
题库 ``hints.json`` 不入 git，这两个文件才是提示口径的唯一真源；改动后重跑 ``--write`` 复算。

题面句（``sub``）：每个点再带上它所属的那句题面原文（取自 rule 行的 ``_sub_text``，
去掉序号前缀与空白、截到 40 字）。理由：0502004 这类题三个评分点的考点名和菜单路径
**完全相同**（「单元格填充色」×3，题面一句里要求三列分别填三色），折叠态光靠序号根本
认不出做的是哪一列；7.0.7 起提示窗增显示"题面里这一条说的是哪件事"，字段就取这句。

结构修复：hints 的 points 必须与题库 rule 行的有效评分点一一对应（数量、考点名、分值）。
历史上有题被手工压缩过（0502011 曾只剩 2 点 5+5，真实是 字体2/字号1/公式4），
``--write`` 时按 rule 重建，target 取 rule_cmnt、分值取 rule_pnt、顺序按 (子句号, rule_no)。

用法：
  python tools/fix_hints_2010.py            # 预演，打印未覆盖项与变更统计
  python tools/fix_hints_2010.py --write    # 写回 hints.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK / "hints.json"
CACHE = BANK / "question.cache.json"
REVIEW_FILE = Path(__file__).with_name("hints_review.json")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hint_params as hp          # noqa: E402  题库枚举字典（颜色/对齐方式的权威中文名）

# Excel 函数公式：=SUM(C?:E?) / =AVERAGE(B?:M?) / =MAX(?3:?12) / =IF(...)
FN_RE = re.compile(r"=\s*([A-Za-z]{2,})\s*\(")


def _load_review() -> dict:
    """读人工校验结论；缺文件 / 损坏时退化为只用术语表，不阻断。"""
    try:
        data = json.loads(REVIEW_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, str] = {}
    for key, txt in (data.get("by_point") or {}).items():
        txt = str(txt or "").strip()
        if txt:
            out[str(key).strip()] = txt
    return out


REVIEW = _load_review()

# ---------------------------------------------------------------- Word（03）
WORD = {
    # 文本框：Word 2010 没有「插入 → 文本框」直选项，必须走「文本框 → 绘制…」
    "插入竖排文本框": "选中文字 → 插入 → 文本组 → 文本框 → 绘制竖排文本框（选中的文字自动落入框内）",
    "竖排文本框": "选中文字 → 插入 → 文本组 → 文本框 → 绘制竖排文本框（选中的文字自动落入框内）",
    "转换为竖排文本框": "选中文字 → 插入 → 文本组 → 文本框 → 绘制竖排文本框（选中的文字自动落入框内）",
    "插入文本框": "选中文字 → 插入 → 文本组 → 文本框 → 绘制横排文本框（选中的文字自动落入框内）",
    "转换为横排文本框": "选中文字 → 插入 → 文本组 → 文本框 → 绘制横排文本框（选中的文字自动落入框内）",
    "转换文本框": "选中文字 → 插入 → 文本组 → 文本框 → 绘制横排文本框（选中的文字自动落入框内）",
    # 字形
    "第一段加粗": "选中该段文字 → 开始 → 字体组 → 加粗（B）",
    "加粗": "选中文字 → 开始 → 字体组 → 加粗（B）",
    "文本块粗体": "选中文字 → 开始 → 字体组 → 加粗（B）",
    "倾斜": "选中文字 → 开始 → 字体组 → 倾斜（I）",
    "添加下划线": "选中文字 → 开始 → 字体组 → 下划线（U）",
    "文本块下划线": "选中文字 → 开始 → 字体组 → 下划线（U）",
    # 字体 / 字号（正文）
    "标题字体": "选中标题文字 → 开始 → 字体组 → 字体框选字体",
    "正文字体": "选中正文文字 → 开始 → 字体组 → 字体框选字体",
    "文本块字体": "选中文字 → 开始 → 字体组 → 字体框选字体",
    "文本字体": "选中文字 → 开始 → 字体组 → 字体框选字体",
    "标题字号": "选中标题文字 → 开始 → 字体组 → 字号框填数值",
    "正文字号": "选中正文文字 → 开始 → 字体组 → 字号框填数值",
    "文本块字号": "选中文字 → 开始 → 字体组 → 字号框填数值",
    "文本字号": "选中文字 → 开始 → 字体组 → 字号框填数值",
    # 颜色
    "文本块文字颜色": "选中文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
    "标题颜色": "选中标题文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
    "文字颜色": "选中文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
    "设置文字颜色": "选中文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
    "文字设置为红色": "选中表格内文字 → 开始 → 字体组 → 字体颜色（A）→ 标准色「红色」",
    # 段落对齐
    "对齐方式": "光标置于该段（或选中段落）→ 开始 → 段落组 → 右对齐／居中／两端对齐",
    "对齐方式-右对齐": "光标置于该段 → 开始 → 段落组 → 右对齐（Ctrl+R）",
    # 字符间距（Word 2010 字体对话框第二个选项卡叫「高级」）
    "文本块字符间距": "选中文字 → 右击 → 字体 → 高级选项卡 → 字符间距：加宽，磅值填数值",
    "字符间距": "选中文字 → 右击 → 字体 → 高级选项卡 → 字符间距：加宽，磅值填数值",
    # 缩进 / 行距
    "段落特殊格式": "选中段落 → 右击 → 段落 → 特殊格式：首行缩进，度量值填数值",
    "首行缩进": "选中段落 → 右击 → 段落 → 特殊格式：首行缩进，度量值填数值",
    "段落首行缩进两个字符": "选中段落 → 右击 → 段落 → 特殊格式：首行缩进，度量值 2 字符",
    "左缩进": "选中段落 → 右击 → 段落 → 缩进：左侧填数值",
    "设置左缩进": "选中段落 → 右击 → 段落 → 缩进：左侧填数值",
    "右缩进": "选中段落 → 右击 → 段落 → 缩进：右侧填数值",
    "行间距类型": "选中段落 → 右击 → 段落 → 行距：单倍／1.5 倍／固定值，按题面选",
    "行间距": "选中段落 → 右击 → 段落 → 行距：单倍／1.5 倍／固定值，按题面选",
    # 分栏（Word 术语是「分隔线」不是「分割线」）
    "分为两栏": "选中段落 → 页面布局 → 页面设置组 → 分栏 → 更多分栏 → 选「两栏」",
    "分栏格式": "选中段落 → 页面布局 → 页面设置组 → 分栏 → 更多分栏 → 选「两栏」",
    "添加分割线": "在「分栏」对话框里勾选「分隔线」→ 确定",
    # 查找替换
    "替换文字": "开始 → 编辑组 → 替换（Ctrl+H）→ 填查找内容与替换为 → 全部替换",
    "文字替换": "开始 → 编辑组 → 替换（Ctrl+H）→ 填查找内容与替换为 → 全部替换",
    # 表格：对齐在「表格工具-布局」，边框在「表格工具-设计」
    "单元格对齐方式-居中": "选中单元格 → 表格工具-布局 → 对齐方式组 → 水平居中（九宫格正中）",
    "单元格水平对齐": "选中单元格 → 表格工具-布局 → 对齐方式组 → 水平居中（九宫格正中）",
    "单元格水平对齐方式": "选中单元格 → 表格工具-布局 → 对齐方式组 → 水平居中（九宫格正中）",
    "红色区域合并单元格": "选中该区域 → 表格工具-布局 → 合并组 → 合并单元格",
    "绿色区域合并单元格": "选中该区域 → 表格工具-布局 → 合并组 → 合并单元格",
    "黄色区域合并为一个单元格": "选中该区域 → 表格工具-布局 → 合并组 → 合并单元格",
    "合并单元格": "选中要合并的单元格 → 表格工具-布局 → 合并组 → 合并单元格",
    "删除后两行": "选中最后两行 → 表格工具-布局 → 删除 → 删除行",
    "删除表格最后两行": "选中最后两行 → 表格工具-布局 → 删除 → 删除行",
    "内外边框粗细": "选中表格 → 表格工具-设计 → 边框组 → 边框和底纹 → 宽度选磅值",
    "表格边框粗细": "选中表格 → 表格工具-设计 → 边框组 → 边框和底纹 → 宽度选磅值",
    "内外边框颜色": "选中表格 → 表格工具-设计 → 边框组 → 边框和底纹 → 颜色选色",
    "表格边框颜色": "选中表格 → 表格工具-设计 → 边框组 → 边框和底纹 → 颜色选色",
    "第一行单元格填充色": "选中第一行单元格 → 表格工具-设计 → 表格样式组 → 底纹 → 选颜色",
    "第一行填充色": "选中第一行单元格 → 表格工具-设计 → 表格样式组 → 底纹 → 选颜色",
    # 页面设置
    "打印方向": "页面布局 → 页面设置组 → 纸张方向 → 横向／纵向",
    "纸张类型": "页面布局 → 页面设置组 → 纸张大小 → 选 A4",
    "页面上边距": "页面布局 → 页面设置组 → 页边距 → 自定义边距 → 「上」填数值",
    "页面下边距": "页面布局 → 页面设置组 → 页边距 → 自定义边距 → 「下」填数值",
    # 图片 / 形状
    "环绕方式": "选中图片 → 图片工具-格式 → 排列组 → 自动换行 → 选环绕方式",
    "图片高度": "选中图片 → 图片工具-格式 → 大小组右下角启动器 → 取消「锁定纵横比」→ 高度填数值",
    "图片宽度": "选中图片 → 图片工具-格式 → 大小组右下角启动器 → 取消「锁定纵横比」→ 宽度填数值",
    "对象-边框颜色": "选中形状 → 绘图工具-格式 → 形状样式组 → 形状轮廓 → 选颜色",
    "对象-填充色": "选中形状 → 绘图工具-格式 → 形状样式组 → 形状填充 → 选颜色",
    # 页眉
    "添加页眉": "插入 → 页眉和页脚组 → 页眉 → 编辑页眉 → 输入页眉文字",
    "插入页眉": "插入 → 页眉和页脚组 → 页眉 → 编辑页眉 → 输入页眉文字",
}

# ---------------------------------------------------------------- Excel（05）
FORMULA = "点目标单元格 → 输入 = 开头的公式 → 回车 → 拖右下角填充柄向下填充"
FORMULA_RIGHT = "点目标单元格 → 输入 = 开头的公式 → 回车 → 拖右下角填充柄向右填充"
EXCEL = {
    "工作表重命名": "双击底部工作表标签（或右击标签 → 重命名）→ 输入表名 → 回车",
    "SHEET重命名": "双击底部工作表标签（或右击标签 → 重命名）→ 输入表名 → 回车",
    "重命名为“成绩表”": "双击底部工作表标签（或右击标签 → 重命名）→ 输入表名 → 回车",
    "公式计算": FORMULA,
    "单元格计算公式计算": FORMULA,
    "计算总分列": "点总计列第一个单元格 → 输入 =SUM(...) → 回车 → 拖填充柄向下填充",
    "计算每科平均分": "点第一个平均分单元格 → 输入 =AVERAGE(...) → 回车 → 拖填充柄向右填充",
    "总分公式计算": "点总计列第一个单元格 → 输入 =SUM(...) → 回车 → 拖填充柄向下填充",
    "平均分公式计算": "点第一个平均分单元格 → 输入 =AVERAGE(...) → 回车 → 拖填充柄向下填充",
    "单元格填充色": "选中区域 → 开始 → 字体组 → 填充颜色（油漆桶）→ 选颜色",
    "区域填充红色": "选中区域 → 开始 → 字体组 → 填充颜色（油漆桶）→ 标准色「红色」",
    "区域填充绿色": "选中区域 → 开始 → 字体组 → 填充颜色（油漆桶）→ 标准色「绿色」",
    "背景颜色填充": "选中区域 → 开始 → 字体组 → 填充颜色（油漆桶）→ 选颜色",
    "添加所有框线": "选中区域 → 开始 → 字体组 → 边框下拉 → 所有框线",
    "添加框线": "选中区域 → 开始 → 字体组 → 边框下拉 → 所有框线",
    "区域-边框线型": "选中区域 → 开始 → 字体组 → 边框下拉 → 选线型后画框线（或「所有框线」）",
    "水平居中": "选中区域 → 开始 → 对齐方式组 → 居中",
    "水平对齐方式": "选中区域 → 开始 → 对齐方式组 → 居中",
    "区域-水平对齐方式": "选中区域 → 开始 → 对齐方式组 → 居中",
    "合并单元格": "选中区域 → 开始 → 对齐方式组 → 合并后居中（只要合并不居中，点它下拉里的「合并单元格」）",
    "合并居中": "选中 A1:N1（标题行）→ 开始 → 对齐方式 → 合并后居中",
    "插入标题行": "选中第 1 行 → 右击行号 → 插入 → 在新空行里输入标题文字",
    "输入标题": "选中要放标题的单元格 → 直接输入文字（标题行还没空出来就先右击行号 → 插入）",
    "单元格字体": "选中单元格 → 开始 → 字体组 → 字体框选字体",
    "字体": "选中单元格 → 开始 → 字体组 → 字体框选字体",
    "单元格字号": "选中单元格 → 开始 → 字体组 → 字号框填数值",
    "字号": "选中单元格 → 开始 → 字体组 → 字号框填数值",
    "单元格颜色": "选中单元格 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
}

# ---------------------------------------------------------------- PPT（04）
PPT = {
    "插入图片": "插入 → 图像组 → 图片 → 选文件 → 插入",
    "插入文本框": "插入 → 文本组 → 文本框 → 横排文本框 → 在幻灯片上拖出框 → 输入文字",
    "插入文本框并输入内容": "插入 → 文本组 → 文本框 → 横排文本框 → 拖出框 → 输入文字",
    "输入文字": "单击文本框或占位符内部 → 直接输入文字",
    "输入内容": "单击文本框或占位符内部 → 直接输入文字",
    '输入标题"大熊猫"': "单击标题占位符（或文本框）内部 → 输入文字",
    "选定动画": "选中对象 → 动画选项卡 → 动画组 → 点一种「进入」效果",
    "设置动画": "选中对象 → 动画选项卡 → 动画组 → 点一种「进入」效果",
    "动画效果": "选中对象 → 动画选项卡 → 动画组 → 效果选项 → 选效果／方向",
    "自底部": "动画选项卡 → 动画组 → 效果选项 → 方向：自底部",
    "方向-自底部": "动画选项卡 → 动画组 → 效果选项 → 方向：自底部",
    "切换效果": "切换选项卡 → 切换到此幻灯片组 → 选切换方式 → 效果选项 → 选方向；只改当前页就不用点「全部应用」",
    "幻灯片切换方式": "切换选项卡 → 切换到此幻灯片组 → 选切换方式 → 效果选项 → 选方向；要应用到全部幻灯片就点「全部应用」",
    "设置所有幻灯片切换方式": "切换选项卡 → 选切换方式 → 效果选项 → 选方向 → 点「全部应用」",
    "超链接": "选中文字 → 插入 → 链接组 → 超链接（Ctrl+K）→ 本文档中的位置 → 选目标幻灯片",
    "设置超链接": "选中文字 → 插入 → 链接组 → 超链接（Ctrl+K）→ 本文档中的位置 → 选目标幻灯片",
    "幻灯片背景颜色": "右击幻灯片空白处 → 设置背景格式 → 填充 → 纯色填充 → 选颜色",
    "幻灯片背景设置": "右击幻灯片空白处 → 设置背景格式 → 填充 → 渐变填充 → 预设颜色",
    "幻灯片版式": "开始 → 幻灯片组 → 版式 → 选「空白」",
    "插入幻灯片": "选中第 3 张缩略图（新幻灯片插在它后面）→ 开始 → 幻灯片组 → 新建幻灯片（或直接按回车）",
    "插入幻灯片4": "选中第 3 张缩略图（新幻灯片插在它后面）→ 开始 → 幻灯片组 → 新建幻灯片（或直接按回车）",
    "删除第一张幻灯片": "选中左侧第 1 张缩略图 → 按 Delete（或右击 → 删除幻灯片）",
    "选定对象": "在幻灯片上单击要操作的对象（图片／文本框），四周出现控制点即已选中",
    "字体名称": "选中文字 → 开始 → 字体组 → 字体框选字体",
    "对象文字块字体名称": "选中文字 → 开始 → 字体组 → 字体框选字体",
    "字号": "选中文字 → 开始 → 字体组 → 字号框填数值",
    "对象文字块字号": "选中文字 → 开始 → 字体组 → 字号框填数值",
    "加粗": "选中文字 → 开始 → 字体组 → 加粗（B）",
    "倾斜": "选中文字 → 开始 → 字体组 → 倾斜（I）",
    "文字颜色": "选中文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
    "对象文字块颜色": "选中文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
}

# ---------------------------------------------------------------- Windows（06）：按动作分类
WIN_RULES = [
    (("新建", "创建"), "在目标文件夹空白处右击 → 新建 → 文件夹 → 输入名称 → 回车"),
    (("删除",), "选中对象 → 按 Delete（或右击 → 删除）"),
    (("移动",), "选中对象 → Ctrl+X → 进入目标文件夹 → Ctrl+V"),
    (("复制",), "选中对象 → Ctrl+C → 进入目标文件夹 → Ctrl+V"),
    (("重命名",), "选中对象 → 按 F2（或右击 → 重命名）→ 输入新名称 → 回车"),
]

# ---------------------------------------------------------------- 因特网（08）
NET = {
    "保存图片": "在图片上右击 → 图片另存为 → 选目标文件夹 → 填文件名 → 保存",
    "保存网页": "文件 → 另存为（Ctrl+S）→ 保存类型选「网页，单个文件(*.mht)」→ 选位置、填文件名 → 保存",
    "文件下载": "单击下载链接 → 弹出「文件下载」对话框 → 点「保存」→ 选目标文件夹 → 保存",
    "新建文本文档": "目标文件夹空白处右击 → 新建 → 文本文档 → 输入名称 → 回车",
    "保存文件": "选中网页文字 → Ctrl+C → 附件 → 记事本 → Ctrl+V → 文件 → 保存 → 选目标文件夹、填文件名",
    "保存文字": "选中网页文字 → Ctrl+C → 附件 → 记事本 → Ctrl+V → 文件 → 保存 → 选目标文件夹、填文件名",
}

# ---------------------------------------------------------------- 逐条覆盖（题号, 第几点从 1 起）
OVERRIDE = {
    # Word 正文选中字体（0301 分段题）
    ("030111020", 1): "选中正文文字 → 开始 → 字体组 → 字体框选字体",
    ("030111023", 1): "选中正文文字 → 开始 → 字体组 → 字体框选字体",
    # Word 表格题：同一 target「字体/字号」在表格里指单元格文字
    ("0303002", 1): "选中单元格文字 → 开始 → 字体组 → 字体框选字体",
    ("0303002", 2): "选中整个表格 → 表格工具-布局 → 对齐方式组 → 水平居中（九宫格正中）",
    ("0303004", 1): "选中单元格文字 → 开始 → 字体组 → 字体框选字体",
    ("030311012", 3): "选中单元格文字 → 开始 → 字体组 → 字体框选字体",
    ("030311012", 4): "选中单元格文字 → 开始 → 字体组 → 字号框填数值",
    ("030311012", 5): "选中表格内文字 → 开始 → 字体组 → 加粗（B）",
    ("030311012", 6): "选中表格内文字 → 开始 → 字体组 → 字体颜色（A）→ 选颜色",
    # Excel 标题行：题干要「插入标题行」，必须先插行
    ("050211047", 1): "选中第 1 行 → 右击行号 → 插入 → 在新空行里输入标题文字",
    # PPT 0413001 第 3 点：题干是「插入 3 行 4 列的表格」，评分点名叫「选定对象」
    ("0413001", 3): "切到第 4 张幻灯片 → 插入 → 表格组 → 表格 → 拖选 3 行 4 列（或点「插入表格」填 3、4）",
    # Excel 向右填充的两处
    ("050111051", 2): FORMULA,
    ("050211050", 1): FORMULA_RIGHT,
    ("0502007", 2): "点第一个平均分单元格 → 输入 =AVERAGE(...) → 回车 → 拖填充柄向右填充",
}


def human_range(area: str) -> str:
    """把判分参数里的区域写法翻成学生看得懂的范围。

    ``C?:E?`` → C 列到 E 列；``?3:?12`` → 第 3 行到第 12 行；认不出就返回空
    （宁可不说，也不要说错 —— 说"拖选区域"学生至少知道要点哪儿）。
    """
    a = (area or "").strip().strip("()")
    m = re.fullmatch(r"([A-Za-z])\?:([A-Za-z])\?", a)
    if m:
        return f"{m.group(1).upper()} 列到 {m.group(2).upper()} 列"
    m = re.fullmatch(r"\?(\d+)\s*:\s*\?(\d+)", a)
    if m:
        return f"第 {m.group(1)} 行到第 {m.group(2)} 行"
    return ""


def fn_hint(fn: str, forward: str, area: str = "") -> str:
    """函数点的唯一路径：走「插入函数」，不说「输入 = 开头的公式」。"""
    rng = human_range(area)
    # 中文起头的范围（"第 3 行到第 12 行"）前面不留空格，字母起头的（"C 列到 E 列"）留一个
    pick = (f"在「函数参数」里拖选{rng}" if rng[:1] in "第"
            else f"在「函数参数」里拖选 {rng}") if rng \
        else "在「函数参数」里拖选区域"
    return (
        f"点目标单元格 → 点编辑栏左侧「fx」（插入函数）→ 选「{fn}」"
        f"→ {pick} → 确定 → 拖右下角填充柄{forward}填充"
    )


FN_AREA = re.compile(r"=\s*[A-Za-z][A-Za-z0-9_.]*\s*\(([^)]*)\)")


# ------------------------------------------------------------------ 术语规范化
# Office 2010 中文版 Ribbon 的「组」名本身不带"组"字（开始选项卡下是 字体 / 对齐方式 /
# 数字 / 样式 / 单元格 / 编辑），说"字体组"学生照着找找不到。历史文案与人工结论里
# 大量"X组"，这里统一按真名改写；长词必须在短词前面，否则"切换到此幻灯片组"会被
# "幻灯片组"先吃掉。
TERM_FIX = [
    ("切换到此幻灯片组", "切换到此幻灯片"),
    ("页眉和页脚组", "页眉和页脚"),
    ("表格样式组", "表格样式"),
    ("形状样式组", "形状样式"),
    ("对齐方式组", "对齐方式"),
    ("页面设置组", "页面设置"),
    ("段落设置组", "段落"),
    ("幻灯片组", "幻灯片"),
    ("字体组", "字体"),
    ("段落组", "段落"),
    ("文本组", "文本"),
    ("合并组", "合并"),
    ("边框组", "边框"),
    ("编辑组", "编辑"),
    ("链接组", "链接"),
    ("图像组", "图像"),
    ("插图组", "插图"),
    ("表格组", "表"),
    ("动画组", "动画"),
    ("排列组", "排列"),
    ("大小组", "大小"),
    ("样式组", "样式"),
]

FONT_WORDS = ("黑体", "宋体", "楷体", "仿宋", "微软雅黑", "隶书", "幼圆", "华文")

# ---------------------------------------------------------------- 句式规范化
# 与术语不同，这一层改的是"怎么让人动手"，不改菜单名。课堂反馈：段落类操作
# 判分要的是整段格式，让学生"把光标放在段里"容易只改到光标所在位置（或误解成
# 点一下段落），统一改成"选中文字"——选不选中由题面那句话决定，选段也包含在内。
PHRASE_FIX = [
    ("选中该段文字", "选中文字"),
    ("光标置于该段", "选中文字"),
    ("选中段落", "选中文字"),
]


def para_tail(para: str) -> str:
    """rule_para 的最后一截通常就是取值：``1//1//黑体`` → 黑体。"""
    parts = [p.strip() for p in str(para or "").split("//")]
    return parts[-1] if parts else ""


def norm_terms(txt: str) -> str:
    for a, b in TERM_FIX:
        txt = txt.replace(a, b)
    for a, b in PHRASE_FIX:
        txt = txt.replace(a, b)
    # 「合并 → 合并单元格」在 Excel 里是"对齐方式下的合并后居中"，别写成 Word 的路径
    return txt


def with_value(txt: str, target: str, para: str, prop: str = "") -> str:
    """把「填数值 / 选字体 / 选颜色」这类空话换成题面真实取值。

    取值口径三级：rule_para 最后一截（字号、字体名这类直填值）→ 题库
    ``prop_para`` 的枚举字典（颜色索引、对齐方式）→ 都没查到就不动，
    宁可留"选颜色"也不瞎写一个颜色名。
    """
    v = para_tail(para)
    if prop:
        cn = hp.color_name(prop, para)
        if cn and "颜色" in txt:
            word = "标准色" if any(k in prop for k in ("23033", "23028", "22149", "22046")) else "颜色"
            txt = re.sub(r"选颜色$", f"选{word}「{cn}」", txt)
            txt = txt.replace("→ 选颜色", f"→ 选{word}「{cn}」")
            return txt
    if not v:
        return txt
    if "字号" in target:
        if re.fullmatch(r"\d+(\.\d+)?", v):
            return re.sub(r"字号框填[^→]*", f"字号框填 {v}", txt)
        return txt
    if "字体" in target and not any(k in target for k in ("颜色", "加粗", "倾斜")):
        if any(w in v for w in FONT_WORDS):
            return re.sub(r"字体框选[^→]*", f"字体框选「{v}」", txt)
        return txt
    if "边距" in target and re.fullmatch(r"\d+(\.\d+)?", v):
        return re.sub(r"填数值", f"填 {v}", txt)
    return txt


def finish(txt: str, target: str, para: str, prop: str = "") -> str:
    return with_value(norm_terms(txt), target, para, prop)


# 公式区域形状决定填充方向：C2:E2 这种列固定 = 一行的横向区域 → 公式按行复制 → 向下；
# ?3:?12 这种行固定 = 一列的纵向区域 → 公式按列复制 → 向右。
AREA_COLS = re.compile(r"[A-Za-z]\?(?:[:+]\s*[A-Za-z]\?)?")
AREA_ROWS = re.compile(r"\?\d+\s*:\s*\?\d+")


def fill_direction(area: str) -> str:
    if AREA_ROWS.search(area) and not AREA_COLS.search(area.split("(")[-1]):
        return "向右"
    return "向下"


def pick(qid: str, idx: int, target: str, para: str = "", old: str = "",
         nth: int = 1, prop: str = "") -> str | None:
    """取一条提示路径。

    ``nth`` 是「同名考点第几次出现」（从 1 起）：0502004 三个「单元格填充色」、
    050211042 两条「公式计算」靠它区分。人工结论按 ``题号#考点名#nth`` 索引，
    不再用「第几点」——下标会随结构变化整体错位（7.1.0 已踩过）。
    ``prop`` 用来查题库自带的枚举字典，把参数值翻成中文（颜色索引 10 → 绿色）。
    """
    key = f"{qid}#{target.strip()}#{nth}"
    if key in REVIEW:                          # 人工校验结论最优先
        return finish(REVIEW[key], target, para, prop)
    m = FN_RE.search(para)
    if m:                                      # 判分参数是函数公式 → 必须给插入函数路径
        am = FN_AREA.search(para)
        return finish(fn_hint(m.group(1).upper(), fill_direction(para),
                             am.group(1) if am else ""), target, para, prop)

    if (qid, idx) in OVERRIDE:
        return finish(OVERRIDE[(qid, idx)], target, para, prop)
    hit = None
    if qid.startswith("03"):
        hit = WORD.get(target)
    elif qid.startswith("05"):
        hit = EXCEL.get(target)
    elif qid.startswith("04"):
        hit = PPT.get(target)
    elif qid.startswith("06"):
        for keys, hint in WIN_RULES:
            if any(k in target for k in keys):
                hit = hint
                break
    elif qid.startswith("08"):
        hit = NET.get(target)
    return finish(hit, target, para, prop) if hit else None


SUB_LEAD = re.compile(r"^\s*\d+\s*[\.、．]\s*")
SUB_MAX = 40


def sub_of(rows: list[dict]) -> str:
    """该评分点所属的题面原句（同名考点按出现次序各取一条 rule 行，见 :func:`row_of`）。"""
    for r in rows:
        txt = str(r.get("_sub_text") or "")
        txt = re.sub(r"\s+", "", SUB_LEAD.sub("", txt))
        if txt:
            return txt[:SUB_MAX]
    return ""


def row_of(pool: list[dict], target: str, nth: int) -> dict | None:
    """在同题 rule 池里取"第 nth 条同考点行"。

    0502004 三条评分点考点名都是「单元格填充色」，只能按出现次序对上 rule 行；
    rule 行在库里物理顺序是乱的，pool 已按 (子句号, rule_no) 排好。
    """
    hits = [r for r in pool if (r.get("rule_cmnt") or "").strip() == target.strip()]
    return hits[nth] if nth < len(hits) else (hits[0] if hits else None)


def valid_rules() -> dict[str, list[dict]]:
    """题库 rule 行里真正参与评分的那些，按 (子句号, 规则号) 排成题面顺序。

    **必须走运行态**（``bank.load_bank`` → steps.asserts），不能读磁盘 cache：
    ``src/rule_patch.py`` 会删掉过时断言（050211042/050211047 的第 2 行公式）、
    补上官方漏掉的考点（0502011 的合并居中）。读磁盘 raw 去对，这三题
    必然错位——判分按补丁后跑、提示按补丁前生成，就是"题面/提示对不上"的老病根。
    """
    from src import bank as bk

    ok, msg = bk.load_bank(BANK)
    if not ok:
        raise SystemExit(f"题库加载失败：{msg}")
    out: dict[str, list[dict]] = {}
    for q in bk.all_questions():
        rows: list[dict] = []
        for st in q.get("steps") or []:
            rows.extend(st.get("asserts") or [])
        rows = [r for r in rows
                if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]
        rows.sort(key=lambda r: (r.get("_sub") or 99, r.get("rule_no") or 0))
        if rows:
            out[str(q["code"])] = rows
    return out


def repair(qs: dict, rules: dict[str, list[dict]]) -> list[tuple[str, int, int]]:
    """点数/顺序与真实评分点不符时按 rule 重建，能对上的旧点沿用原 path_hint。

    只在"数量不符或逐位 target/分值不符"时动手，避免打乱已人工校验的顺序。
    """
    fixed: list[tuple[str, int, int]] = []
    for qid in sorted(qs):
        rs = rules.get(qid) or []
        pts = qs[qid]["points"]
        if not rs:
            continue
        same = len(rs) == len(pts) and all(
            (p.get("target") or "").strip() == (r.get("rule_cmnt") or "").strip()
            and abs(float(p.get("pnt") or 0) - float(r.get("rule_pnt") or 0)) < 1e-6
            for p, r in zip(pts, rs))
        if same:
            continue
        fixed.append((qid, len(pts), len(rs)))
        used: set[int] = set()
        rebuilt: list[dict] = []
        for r in rs:
            tgt = (r.get("rule_cmnt") or "").strip()
            pnt = float(r.get("rule_pnt") or 0)
            hit = None
            for i, p in enumerate(pts):
                if i in used:
                    continue
                if (p.get("target") or "").strip() == tgt \
                        and abs(float(p.get("pnt") or 0) - pnt) < 1e-6:
                    hit = i
                    break
            if hit is None:
                rebuilt.append({"target": tgt, "pnt": pnt, "path_hint": "",
                                "sub": sub_of([r])})
            else:
                used.add(hit)
                p = dict(pts[hit])
                p["pnt"] = pnt
                rebuilt.append(p)
        qs[qid]["points"] = rebuilt
    return fixed



def apply_merges(qs: dict) -> list[tuple[str, int, str, str]]:
    """给「同一口气做完的两步」打 merge_prev（内核合并成一条显示）。

    两类（都是课堂上"一条路径被拆成两条"的形态）：
      1. 分栏 + 分隔线：后一条只是「分栏」对话框里再勾一个复选框；
      2. 动画类型 + 方向：方向就是刚设好那个动画的「效果选项」里的下拉。
    方向的路径顺带收成「效果选项 → 选方向：X」——上一步已经站在动画选项卡里，
    再写一遍「动画选项卡 → 动画」会重复。

    第三类（``merge_silent``，只并分值不接路径）：
      3. 边框粗细 + 边框颜色：两句都在「边框和底纹」同一个对话框里，前一句
         （0303001#4）已经把颜色和宽度写全了，再接一遍只是重复。

    这个函数是幂等的：每次先清空 merge_prev / merge_silent 再按谓词重打，
    重跑不会叠加。
    """
    out: list[tuple[str, int, str, str]] = []
    for qid in sorted(qs):
        pts = qs[qid]["points"]
        for p in pts:
            p.pop("merge_prev", None)
            p.pop("merge_silent", None)
        for i, p in enumerate(pts):
            if i == 0:
                continue
            prev = pts[i - 1]
            path = p.get("path_hint") or ""
            ppath = prev.get("path_hint") or ""
            ptarget = p.get("target") or ""
            ptgt = prev.get("target") or ""
            # 页边距「上」「下」两句：都在同一个「自定义边距」对话框里，上一句
            # 已经把「上 2 下 2」一起写了（030311010#3），后一句纯重复 → 静默并。
            if "上边距" in ptgt and "下边距" in ptarget and "「下」" in ppath:
                p["merge_prev"] = True
                p["merge_silent"] = True
                out.append((qid, i + 1, ptarget, "并入页边距（不接路径）"))
                continue
            # 图片「高度」「宽度」两句：都在「大小和位置」对话框里，上一句已经写了
            # 高度+宽度（030311010#6）→ 静默并。
            if "高度" in ptgt and "宽度" in ptarget and "宽度" in ppath:
                p["merge_prev"] = True
                p["merge_silent"] = True
                out.append((qid, i + 1, ptarget, "并入图片大小（不接路径）"))
                continue
            # 边框粗细 + 边框颜色：两句都在「边框和底纹」同一个对话框里。
            # 上一句已写了颜色（0303001#4）→ 直接静默并；上一句只写宽度
            # （0303004#3）→ 先把颜色补进上一句，再静默并，避免重复"边框和底纹"。
            if "边框粗细" in ptgt and "边框颜色" in ptarget \
                    and "边框和底纹" in ppath and "边框和底纹" in path:
                if "颜色" not in ppath:
                    m = re.search(r"颜色[：:]\s*([^→；;]+)", path)
                    val = m.group(1).strip() if m else ""
                    if val:
                        steps = [s.strip() for s in ppath.split("→") if s.strip()]
                        at = next((k for k, s in enumerate(steps)
                                   if s.startswith("应用于") or s == "确定"), len(steps))
                        steps.insert(at, f"颜色：{val}")
                        prev["path_hint"] = " → ".join(steps)
                p["merge_prev"] = True
                p["merge_silent"] = True
                out.append((qid, i + 1, ptarget, "并入边框（不接路径）"))
                continue
            if "分隔线" in path and "分栏" in ppath:
                p["merge_prev"] = True
                out.append((qid, i + 1, ptarget, "并入分栏"))
                continue
            is_dir = ("方向" in ptarget) or ("效果选项" in path and "方向" in path)
            is_anim = ("动画" in ptgt and "切换" not in ptgt) or ("动画 → 进入" in ppath)
            if is_dir and is_anim:
                m = re.search(r"方向[：:]\s*([^→；;]+)", path)
                val = m.group(1).strip() if m else ""
                p["path_hint"] = "效果选项 → 选方向" + (f"：{val}" if val else "")
                p["merge_prev"] = True
                out.append((qid, i + 1, ptarget, "并入动画"))
    return out


def main() -> int:
    write = "--write" in sys.argv
    data = json.loads(HINTS.read_text(encoding="utf-8"))
    qs = data["questions"]
    rules = valid_rules()
    fixed = repair(qs, rules)
    if fixed:
        print(f"结构重建 {len(fixed)} 题（hints 点数 ≠ 真实评分点数）：")
        for qid, a, b in fixed:
            print(f"  {qid}: {a} 点 → {b} 点")
    missing: list[tuple[str, int, str]] = []
    changed = 0
    sub_filled = 0
    rows: list[tuple[str, int, str, str, str]] = []
    used_review: set[str] = set()
    for qid in sorted(qs):
        # 同题内按考点名取判分参数（rule 行物理顺序不可靠，不能按下标取）
        pool = rules.get(qid) or []
        seen: dict[str, int] = {}
        for i, p in enumerate(qs[qid]["points"], 1):
            key = p["target"].strip()
            nth = seen.get(key, 0)
            seen[key] = nth + 1
            rkey = f"{qid}#{key}#{nth + 1}"
            if rkey in REVIEW:
                used_review.add(rkey)
            row = row_of(pool, p["target"], nth)
            para = str((row or {}).get("rule_para") or "")
            sub = sub_of([row] if row else [])
            if sub and p.get("sub") != sub:
                p["sub"] = sub
                sub_filled += 1
            new = pick(qid, i, p["target"], para, p["path_hint"], nth + 1,
                       str((row or {}).get("prop_no") or ""))
            if new is None:
                missing.append((qid, i, p["target"]))
                continue
            old = p["path_hint"]
            if new != old:
                rows.append((qid, i, p["target"], old, new))
                changed += 1
            if write:
                p["path_hint"] = new

    if missing:
        print(f"未覆盖 {len(missing)} 条，先补映射：")
        for qid, i, t in missing:
            print(f"  {qid} #{i}  {t}")
        return 1
    merged = apply_merges(qs)
    if merged:
        print(f"合并显示 {len(merged)} 条：" + "、".join(f"{q}#{i}" for q, i, _, _ in merged))
    print(f"共 {sum(len(v['points']) for v in qs.values())} 条，变化 {changed} 条，补题面句 {sub_filled} 条")
    dead = sorted(set(REVIEW) - used_review)
    print(f"人工校验结论命中 {len(used_review)}/{len(REVIEW)} 条" + (f"，未命中 {dead}" if dead else ""))
    for qid, i, t, old, new in rows:
        print(f"{qid}#{i} [{t}]\n  旧: {old}\n  新: {new}")
    if write:
        HINTS.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"\n已写回 {HINTS}（{HINTS.stat().st_size} 字节）")
    else:
        print("\n预演模式，未写文件（加 --write 生效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

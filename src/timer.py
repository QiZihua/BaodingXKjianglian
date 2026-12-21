# -*- coding: utf-8 -*-
"""操作用时：从「打开素材」计时到「判分」。

只管三件事——开始计时、读用时、把秒数变成界面文案。刻意不落盘：
关掉软件本就该从头练，跨会话的"用时"没有意义，还容易把上次的时间算进来。

彩蛋门槛（全对 + 2 分钟内）单独放在这里，以后想调整只改这一个常量。
"""
import random
import time

from . import util

EGG_LIMIT = 120.0      # 全对且用时不超过 2 分钟 → 彩蛋
_START_TIP = "本题操作即将开始记时，是否确认开始？"

# 彩蛋文案（满分且够快时随机抽一句），每次尽量不重复上一句。
EGGS = (
    "心有所向，日复一日，必有精进",
    "总会有地上的生灵，敢于直面雷霆的威光",
    "那一刀，未必无法企及",
    "万事万物皆有数",
    "预判你的预判",
    "直接得分",
    "真正的大师，永远都怀着一颗学徒的心",
    "愿此行，终抵群星",
    "所谓开拓，就是沿着前人未竟的道路，走出更遥远的距离",
    "优雅永不过时",
    "耐心不是一种品德，而是唯一的品德",
    "别人也尝试过，但只有我成功",
    "效率是成功的核心关键",
    "一点寒芒先到，随后枪出如龙",
    "拿捏了！",
    "这波操作666！",
    "简直是小菜一碟~",
    "优秀！请继续你的表演！",
    "太强了，这就是学霸的压迫感吗？",
    "满分答案！不接受反驳！",
    "这就是强者的世界吗？",
    "秀儿，是你吗？",
    "恭喜解锁新成就：【答题小能手】！",
    "经验值 +100，距离升级不远了！",
    "BOSS已被击败，掉落稀有装备：【智慧光环】！",
    "通关成功！通往下一关的大门已打开！",
    "系统提示：您的智商已占领高地！",
    "基操勿6，皆坐。",
    "老师看了都要给你点个赞！",
    "这就是传说中的“教科书式”回答吗？",
    "我就知道，这题难不倒你！",
)
EGG_TITLE = "精准且优雅"
_last_egg = None


def pick_egg():
    """随机取一句彩蛋文案；库中多于一句时不与上一次相同。"""
    global _last_egg
    pool = [x for x in EGGS if x != _last_egg] or list(EGGS)
    _last_egg = random.choice(pool)
    return _last_egg


class Timer:
    """按题目 id 记开始时刻。切题不丢，重做（素材重置）才清。

    ★ 2026-11-13 修「重复打开本题 → 上报极短用时」：
      「打开本题」只是把素材再用默认程序打开一遍（不是重新发卷），
      学生判完分再点一次、关掉文档再判分，以前会把起点重置成当前时间，
      于是教师端收到「2 秒满分」。现在 start 幂等——**一题只起一次计时**，
      只有 reset_question 的 clear(qid) 或换人的 clear_all() 才清起点。
      重做请走「重置本题」，那里会同时清作答、成绩和计时。
    """

    def __init__(self):
        self._t = {}          # qid -> 开始时间戳

    def start(self, qid):
        """首次打开素材时起计时；已有起点则保留，绝不重置。"""
        if qid not in self._t:
            self._t[qid] = time.time()

    def started(self, qid):
        return qid in self._t

    def clear(self, qid):
        self._t.pop(qid, None)

    def clear_all(self):
        self._t.clear()

    def elapsed(self, qid):
        """已经用了多少秒；没在计时返回 None（判分后仍保留起点，可反复判分）。"""
        t0 = self._t.get(qid)
        return None if t0 is None else time.time() - t0


def fmt(sec):
    """秒 → '3 分 25 秒' / '48 秒' / '不到 1 秒'。

    真正的格式化在 ``util.fmt_sec``：教师端的排名与学生详情也调它，
    两端共用一份口径，免得同一段用时在两个窗口里长得不一样。
    """
    return util.fmt_sec(sec)


def result_text(sec, full, allow_egg: bool = True):
    """判分后的结果文案：``{title, text, kind}``。

    ★ 2026-11-12：返回结构化 dict，前端按 ``kind`` 判彩蛋，不再靠
      ``title !== "本题用时"`` 这种字符串猜。三态全部交给界面渲染。
      文案一律用 f-string 拼接——以前 ``"%s" % (pick_egg(), ...)`` 只要
      文案里出现一个裸 % 就抛 TypeError，被判分层静默吞成「没有彩蛋」。

    kind: egg（满分且够快）/ full（满分但超时）/ normal（没满分）
    ``allow_egg=False``：学生用过提示卡，即使满分且够快也不触发彩蛋，降级 full。
    """
    if sec is None:
        return None
    if full and sec <= EGG_LIMIT and allow_egg:
        return {"title": EGG_TITLE,
                "text": f"{pick_egg()}，用时 {fmt(sec)}",
                "kind": "egg"}
    if full:
        return {"title": "本题用时",
                "text": f"恭喜你，本题用时 {fmt(sec)}",
                "kind": "full"}
    return {"title": "本题用时", "text": fmt(sec), "kind": "normal"}

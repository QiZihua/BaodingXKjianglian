# -*- coding: utf-8 -*-
"""班级 / 姓名录入规则 —— 两端共用，**只依赖标准库**。

学生端自己填班级和姓名，机房里的真实情况是：有人把班级写成"初二3班"，
有人写"3班"，有人用拼音，有人填自己的网名，还有人手滑输个标点。
教师端的汇总、错题、在线状态**全靠这两项认人**，一旦写花，整节课的数据
就没法用了（同一个学生在教师端变成好几个人）。

所以这里定两条硬规则：

· **班级：纯数字**（例：``3``、``2310``）—— 全角数字 ``３`` 自动转成半角；
· **姓名：纯汉字**（例：``张三``）—— 空格、字母、数字、标点一律不收。

不合规就返回一句**人话提示**，界面直接把原输入框清空让人重填
（不是"提示一下但照样放行"——那样等于没规则）。

两端共用同一个模块，是为了让"学生端填得进去的"必然"教师端改得进去"，
不会出现一边能存一边报错的错位。
"""
import re

CLASS_TIP = "班级只能填数字，例如 3 或 2310"
NAME_TIP = "姓名只能填汉字，例如 张三"

CLASS_MAX = 6       # 班级号最长 6 位，够用（年级+班号），挡住"1234567890"这类糊填
NAME_MAX = 12       # 汉字姓名最长 12 字，覆盖少数民族长名，挡住整句糊填

# 汉字：基本区 + 扩展A + 扩展B（生僻字，如「𠮷」）。
# 用宽字符（Python 3 默认）建表达式，扩展 B 是真实的码位，不是代理对。
_CJK = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002ebef]+$")
_DIGIT = re.compile(r"^[0-9]+$")

# 全角数字 / 全角字母 → 半角（学生用中文输入法时很容易打出全角）
_HALF = {0xff10 + i: 0x30 + i for i in range(10)}
_HALF.update({0xff21 + i: 0x41 + i for i in range(26)})
_HALF.update({0xff41 + i: 0x61 + i for i in range(26)})

_SPACES = "\u3000\u00a0"        # 全角空格、不换行空格


def normalize_class(text):
    """规范化班级输入：全角转半角、去掉所有空白。

    只做"修正"，不做"判错" —— 学生打出全角 ``３`` 是他的输入法问题，
    不是错误答案，替他转过来比让他重打一遍更友好。
    """
    s = str(text or "").translate(_HALF)
    for ch in _SPACES:
        s = s.replace(ch, " ")
    return "".join(s.split())


def normalize_name(text):
    """规范化姓名输入：去掉所有空白（含全角空格），其余原样。"""
    s = str(text or "")
    for ch in _SPACES:
        s = s.replace(ch, " ")
    return "".join(s.split())


def check_class(text):
    """校验班级。返回 ``(ok, 规范值 或 提示语)``。"""
    s = normalize_class(text)
    if not s:
        return False, "请填写班级（只能是数字）"
    if not _DIGIT.match(s):
        bad = next((c for c in s if not ("0" <= c <= "9")), "")
        return False, "%s。你输入了「%s」，请重新输入" % (CLASS_TIP, bad) \
            if bad else "%s，请重新输入" % CLASS_TIP
    if len(s) > CLASS_MAX:
        return False, "班级号最多 %d 位数字，请重新输入" % CLASS_MAX
    return True, s


def check_name(text):
    """校验姓名。返回 ``(ok, 规范值 或 提示语)``。"""
    s = normalize_name(text)
    if not s:
        return False, "请填写姓名（只能是汉字）"
    if not _CJK.match(s):
        bad = next((c for c in s if not _CJK.match(c)), "")
        return False, ("%s。你输入了「%s」，请重新输入" % (NAME_TIP, bad)
                       if bad else "%s，请重新输入" % NAME_TIP)
    if len(s) > NAME_MAX:
        return False, "姓名最多 %d 个汉字，请重新输入" % NAME_MAX
    return True, s


def check_identity(klass, name):
    """一次校验两项。返回 ``(ok, 班级, 姓名, 提示语)``。

    提示语只指向**第一个**出错的那一项，学生一次改一个，不会两眼一抹黑。
    """
    ok, k = check_class(klass)
    if not ok:
        return False, "", "", k
    ok, n = check_name(name)
    if not ok:
        return False, k, "", n
    return True, k, n, ""

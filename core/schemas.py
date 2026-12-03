# -*- coding: utf-8 -*-
"""接口数据模型（= 前后端契约）。

为什么坚持用 pydantic 而不是随手 `return {...}`：
    这些模型会生成 OpenAPI，前端用 `openapi-typescript` 一键生成 TS 类型。
    接口一旦悄悄改字段，前端编译就报错——这是"不丢功能"最硬的一道闸。

约定：
    · 所有时间用 ISO 字符串（前端自己格式化）；
    · 分数字段统一 `float`，避免 10 与 10.0 两种类型漂移；
    · 面向学生的文案（题干、步骤描述）原样返回，不在后端做任何"润色"。
"""
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- 统一信封
class ApiError(BaseModel):
    code: str = Field(description="机器可读的错误码，如 BANK_NOT_LOADED")
    message: str = Field(description="给人看的一句话，可直接显示")
    detail: Optional[str] = Field(default=None, description="排查用，不显示给学生")


class ApiOk(BaseModel):
    ok: Literal[True] = True
    data: Any


class ApiFail(BaseModel):
    ok: Literal[False] = False
    error: ApiError


# ---------------------------------------------------------------- 健康检查
class BankStats(BaseModel):
    word: int = 0
    excel: int = 0
    ppt: int = 0
    win: int = 0
    net: int = 0
    single: int = 0
    judge: int = 0


class BankInfo(BaseModel):
    loaded: bool
    status: str = Field(description="ok / empty / error")
    name: str = ""
    path: str = ""
    total: int = 0
    stats: BankStats = BankStats()
    load_ms: int = 0
    # ★ 题库没加载时，"为什么"要能传出去（机房机器上没法开控制台看日志）：
    #   典型是"缺少 Access 驱动"或"题库目录里没有 question.mdb"。
    message: str = ""


class DriveInfo(BaseModel):
    mounted: bool
    letter: str = ""
    path: str = ""


class HealthData(BaseModel):
    app: str
    api_version: str
    kernel_version: str
    mode: Literal["student", "teach", "teacher"]
    pid: int
    started_at: str
    bank: BankInfo
    drive: DriveInfo


# ---------------------------------------------------------------- 题库
class QuestionBrief(BaseModel):
    id: int
    code: str
    type: str = Field(description="word/excel/ppt/win/net/single/judge")
    kind: str = Field(description="展示用题型名：Word / 单选题 …")
    title: str = Field(description="列表里的一行标题（题干首行，已截断）")
    pnt: float
    is_choice: bool
    # 最高得分率 0~1；None = 没做过。与 3.x 题库树右列那个百分比同源。
    best: Optional[float] = None


class SubjectGroup(BaseModel):
    key: str
    name: str
    count: int
    questions: list[QuestionBrief]


class BankTree(BaseModel):
    bank_name: str
    total: int
    groups: list[SubjectGroup]


class StepItem(BaseModel):
    desc: str
    pnt: float = 0.0
    done: Optional[bool] = None


class QuestionDetail(BaseModel):
    id: int
    code: str
    type: str
    kind: str
    title: str
    stem: str = Field(description="题干原文，保留换行")
    pnt: float
    is_choice: bool
    # 题型细分：single / judge（is_choice 为 True 时才有意义）。
    # 判断题题库里没有 options，接口会补成 [["YES","正确"],["NO","错误"]]，
    # 前端据此渲染单选项；3.x panel._build_choice_options 也是这么做的。
    qtype: str = ""
    options: list[list[str]] = Field(default=[], description="[[代号, 文本], …]")
    steps: list[StepItem] = []
    asset_dir: Optional[str] = None
    target: Optional[str] = None


# ---------------------------------------------------------------- 身份 / 求助 / 关于
class ProfileData(BaseModel):
    klass: str = Field(default="", description="班级（纯数字）")
    student: str = Field(default="", description="姓名（纯汉字）")
    has_identity: bool = Field(default=False, description="两项都填了才算登记过")
    enabled: bool = Field(default=True, description="是否向教师端上报")
    teacher_status: str = Field(default="", description="教师机连接状态文案")
    teacher_connected: bool = False
    # 教师机地址：自动发现失败时可手填（3.x 的「设置 → 网络设置」）
    host: str = Field(default="", description="手填的教师机 IP；空 = 自动发现")
    port: int = Field(default=0, description="教师机端口")


class ProfileBody(BaseModel):
    klass: str = Field(default="", description="班级（纯数字）")
    student: str = Field(default="", description="姓名（纯汉字）")
    # 教师机地址与上报开关（留空 = 不改）
    host: Optional[str] = Field(default=None, description="教师机 IP；空 = 自动发现")
    port: Optional[int] = Field(default=None, description="教师机端口")
    enabled: Optional[bool] = Field(default=None, description="是否向教师端上报")


class ProfileSave(BaseModel):
    klass: str
    student: str
    changed: bool = Field(default=False, description="是否换人（换了人清空上一位成绩）")
    cleared: int = Field(default=0, description="清掉的成绩条数")
    message: str = ""


class HelpBody(BaseModel):
    on: bool = Field(default=True, description="True=举手求助，False=撤回")
    qid: Optional[int] = Field(default=None, description="请教的题号（教师端据此挂铃铛）")
    text: str = Field(default="", description="请教的题目说明，如「301001（Word）」")


class HelpStateData(BaseModel):
    on: bool = Field(default=False, description="当前是否处于已求助状态")
    ban: bool = Field(default=False, description="老师是否开了「禁止请教」")
    status: str = Field(default="", description="教师机连接状态文案")
    connected: bool = False
    message: str = Field(default="", description="本次操作的结果文案")


class AboutData(BaseModel):
    app: str
    version: str = Field(description="4.0 应用版本")
    kernel_version: str = Field(description="内核（3.x 判分核心）版本")
    api_version: str
    contact: str = ""
    office: str = ""
    disclaimer: str = ""
    usage: str = ""
    features: str = ""
    thanks: str = ""
    changes: str = Field(default="", description="4.0 相对 3.x 的变化说明")
    bank_name: str = ""
    bank_total: int = 0


# ---------------------------------------------------------------- 教室呼叫
class CallItem(BaseModel):
    """一条老师发来的呼叫 / 通知（与 3.x callwin 的卡片一一对应）。

    kind 的取值与 3.x 一致：
        ask   老师点名提问 —— 必操作，不能自己关
        note  老师的指导   —— 必操作
        reply 老师的回复   —— 看完点「知道了」就能关
        help  求助已登记
    """
    id: int
    kind: str = "note"
    text: str = ""
    qid: str = ""
    ts: int = 0
    acked: bool = Field(default=False, description="学生已回执")
    done: bool = Field(default=False, description="学生点了「我已完成」")


class CallList(BaseModel):
    items: list[CallItem] = Field(default_factory=list)
    closeSeq: int = Field(default=0, description="老师「结束呼叫」的次数，前端据此清窗")
    pending: int = Field(default=0, description="还没回执的条数")


class CallAckBody(BaseModel):
    id: int = Field(description="回执对应的呼叫编号")
    done: bool = Field(default=False, description="False=知道了，True=我已完成")


class CallAckResult(BaseModel):
    id: int
    done: bool
    sent: bool = Field(default=False, description="回执是否已发到教师端")
    queued: bool = Field(default=False, description="没发出去，已存待发队列等补发")
    message: str = ""


# ---------------------------------------------------------------- 通用
class VersionData(BaseModel):
    api_version: str
    kernel_version: str
    student_version: str

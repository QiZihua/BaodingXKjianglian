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

from pydantic import BaseModel, ConfigDict, Field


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
    # ★ 7.0：rules / kernel_source / update 三个字段已删 —— 规则、内核、界面
    #   都随安装包自带，运行期没有外置规则包与待生效更新。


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


class HintItem(BaseModel):
    """操作提示卡的一条路径提示（与题库根 hints.json 对齐）。"""
    target: str = Field(description="操作目标（得分点名称）")
    pnt: float = 0.0
    path_hint: str = Field(description="菜单路径，`→` 分隔")
    sub: str = Field(default="", description="这句要求对应的题面原句（同名评分点靠它区分）")
    rid: int = Field(default=0, description="对应的评分规则主键（负数=程序补的规则）")
    prop: str = Field(default="", description="评分算子号，跨题同类考点靠它聚合")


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
    # 操作提示卡（路径提示）；选择/判断题为空
    hints: list[HintItem] = []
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
    content_label: str = Field(
        default="",
        description="保留字段：7.0 起题库随包自带、无同步版本，恒为空串")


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


# ------------------------------------------------- 5.2.1 高频接口契约
# 这些模型同时服务两件事：
#   ① FastAPI response_model 校验，避免悄悄改字段；
#   ② tools/gen_api_types.py 从 OpenAPI 生成前端 TS 类型。

class SessionActionBody(BaseModel):
    action: str = Field(description="start 或 end")
    klass: str = ""
    label: str = ""
    seats: str = ""
    force: bool = Field(default=False, description="有未归档残留时确认强制开课")
    mode: str = Field(default="", description="6.2.2 授课模式：single 单班授课 / mixed 混班练习；空=按 klass 兼容旧版")


class SessionStartBody(BaseModel):
    action: Literal["start"] = "start"
    klass: str = ""
    label: str = ""
    seats: str = ""
    force: bool = Field(default=False, description="有未归档残留时确认强制开课")
    mode: str = Field(default="", description="single 单班授课 / mixed 混班练习")


class TeacherSessionData(BaseModel):
    started_at: int = 0
    klass: str = ""
    label: str = ""
    mixed: bool = False


class SessionConflictData(BaseModel):
    assign: bool = False
    groupMode: bool = False
    groupRace: bool = False
    deductions: int = 0
    seen: int = 0
    reports: int = 0
    seenAll: int = 0
    reportsAll: int = 0
    messages: list[str] = Field(default_factory=list)
    any: bool = False


class SeatParseData(BaseModel):
    count: int = 0
    max: int = 0


class RosterReadinessData(BaseModel):
    count: int = 0
    withSeat: int = 0
    strict: bool = True


class SessionPreflightData(BaseModel):
    klass: str = ""
    seats: SeatParseData = Field(default_factory=SeatParseData)
    roster: RosterReadinessData = Field(default_factory=RosterReadinessData)
    conflicts: SessionConflictData = Field(default_factory=SessionConflictData)
    session: TeacherSessionData = Field(default_factory=TeacherSessionData)


class SessionStartResult(BaseModel):
    on: bool = True
    session: TeacherSessionData = Field(default_factory=TeacherSessionData)
    already: bool = False
    message: str = ""


class ProfileCheckData(BaseModel):
    """学生端登记弹窗的名单核对结果（P2-2 带座位来源）。"""
    allowed: bool
    status: str
    message: str
    klass: str = ""
    student: str = ""
    seatNo: Optional[int] = None
    seatSource: Literal["roster", "ip", ""] = ""


class TeacherStudentData(BaseModel):
    klass: str = ""
    student: str = ""
    host: str = ""
    ip: str = ""
    # P2-2：名单座位优先，IP 只兜底；旧前端缺字段时按 IP 推导
    seatNo: Optional[int] = None
    seatSource: Literal["roster", "ip", ""] = ""
    lastSeen: int = 0
    online: bool = False
    count: int = 0
    rate: float = 0.0
    seconds: int = 0
    lastQid: Optional[int] = None
    lastScore: float = 0.0
    lastTotal: float = 0.0
    lastSeconds: int = 0
    points: int = 0
    # ★ 7.0.1：本轮「看过操作提示」的题数（reports.used_hint 聚合，与加星拦截同口径）。
    #   课堂 Beta 期间老师靠它判断"提示是在帮忙还是在抄答案"。
    hintUsed: int = 0
    assignDone: Optional[int] = None
    assignFull: Optional[int] = None
    assignAnswered: Optional[int] = None
    assignTotal: Optional[int] = None
    assignDeadline: float = 0.0
    assignState: Literal["none", "not_started", "working",
                         "all_submitted", "full", "expired"] = "none"
    roundDone: bool = False
    answered: int = 0
    goal: int = 0
    level: Literal["zero", "below", "ok"] = "ok"
    signed: bool = True


class TeacherStudentsData(BaseModel):
    items: list[TeacherStudentData] = Field(default_factory=list)
    count: int = 0
    # ★ 7.0.1：下发时刻同样是 time.time() 浮点。写成 int 时，只要教师端有在途下发，
    #   /api/teacher/students 就整页 500（现场 20 次，loc=('data','assignTs')），
    #   而"学生"页恰恰是课中盯得最紧的那一页。
    assignTs: float = 0.0
    roundDoneCount: int = 0
    goal: int = 0
    autoGoal: bool = True
    assignCount: int = 0
    unsignedSeats: list[int] = Field(default_factory=list)
    seatMax: int = 0


class AssignSetBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    klass: str = ""
    duration: Optional[int] = Field(default=None, description="0=不计时；缺省=按题型自动")


class AssignStateData(BaseModel):
    ids: list[int] = Field(default_factory=list)
    done: int = 0
    total: int = 0
    # ★ 7.0.1：下发时刻是 time.time() 的浮点秒（同 assign_ts / deadline_ts 口径）。
    #   7.0.0 这里写的是 int，教师端一有在途下发就每 5 秒 500：
    #   ResponseValidationError int_from_float（现场诊断包里 301 行全是它）。
    ts: float = 0.0
    klass: str = ""
    duration_sec: int = 0
    deadline_ts: float = 0.0
    auto_sec: int = 0
    on_expire: Literal["none", "lock", "collect"] = "none"
    server_now: float = 0.0


class AssignSetResult(BaseModel):
    ids: list[int] = Field(default_factory=list)
    klass: str = ""
    message: str = ""
    duration_sec: int = 0
    deadline_ts: float = 0.0
    auto_sec: int = 0
    # ★ 5.7.0：下发批次时刻，前端据此把「达标奖励」任务绑定到这批题
    assign_ts: float = 0.0
    server_now: float = 0.0


class GradeCheckData(BaseModel):
    model_config = ConfigDict(extra="allow")

    ok: bool = Field(...)
    op: str = Field(...)
    label: str = Field(...)
    expect: str = Field(...)
    actual: str = Field(...)
    note: str = ""
    pnt: float = Field(...)
    sub: Optional[int] = Field(...)
    group: int = Field(...)
    subText: str = Field(...)


class GradeStepData(BaseModel):
    model_config = ConfigDict(extra="allow")

    desc: str = Field(...)
    score: float = Field(...)
    got: float = Field(...)
    sub: Optional[int] = Field(...)
    subText: str = Field(...)
    checks: list[GradeCheckData] = Field(...)


class ChoiceResultData(BaseModel):
    model_config = ConfigDict(extra="allow")

    selected: str = ""
    answer: str = ""
    selectedText: str = ""
    answerText: str = ""
    right: bool = False


class UnimplementedData(BaseModel):
    op: str = ""
    count: int = 0


class GradeResultData(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str = ""
    text: str = ""
    kind: Literal["egg", "full", "normal", ""] = ""


class GradeReportData(BaseModel):
    model_config = ConfigDict(extra="allow")

    qid: int = 0
    subject: str = ""
    total: float = 0.0
    got: float = 0.0
    percent: float = 0.0
    error: str = ""
    errorCode: str = ""
    unimplemented: list[UnimplementedData] = Field(default_factory=list)
    steps: list[GradeStepData] = Field(default_factory=list)
    at: float = 0.0
    choice: Optional[ChoiceResultData] = None
    seconds: int = 0
    timeText: str = ""
    result: Optional[GradeResultData] = None


class SessionPreflightOk(BaseModel):
    ok: Literal[True] = True
    data: SessionPreflightData


class SessionStartOk(BaseModel):
    ok: Literal[True] = True
    data: SessionStartResult


class TeacherStudentsOk(BaseModel):
    ok: Literal[True] = True
    data: TeacherStudentsData


class AssignStateOk(BaseModel):
    ok: Literal[True] = True
    data: AssignStateData


class AssignSetOk(BaseModel):
    ok: Literal[True] = True
    data: AssignSetResult


class GradeReportOk(BaseModel):
    ok: Literal[True] = True
    data: GradeReportData


class TeacherDashboardData(BaseModel):
    """教师主界面一次轮询拿到的全部数据（原 6 个接口合并）。"""

    overview: dict = Field(default_factory=dict)
    students: dict = Field(default_factory=dict)
    calls: dict = Field(default_factory=dict)
    net: dict = Field(default_factory=dict)
    banHelp: dict = Field(default_factory=dict)
    assign: Optional[dict] = None
    serverNow: float = 0.0


class TeacherDashboardOk(BaseModel):
    ok: Literal[True] = True
    data: TeacherDashboardData


# ---- P2-1：flags 里几类稳定 JSON 的 typed 形状 ---------------------------
class LayoutGroupData(BaseModel):
    id: str = ""
    members: list[str] = Field(default_factory=list)
    manual: bool = False


class TeacherLayoutData(BaseModel):
    view: str = "grid"
    order: list[str] = Field(default_factory=list)
    groupSize: int = 6
    assignMode: str = "snake"
    groups: list[LayoutGroupData] = Field(default_factory=list)
    # ★ 5.5.0：课堂偏好，**不随下课清** —— 老师设一次就一直保持。
    #   上课自动开启竞赛（学生端右栏实时榜）；关掉则每堂课默认不竞赛。
    autoRace: bool = False


class ReviewRecordData(BaseModel):
    klass: str = ""
    student: str = ""
    level: str = ""
    text: str = ""
    ts: int = 0


class ReviewListData(BaseModel):
    items: list[ReviewRecordData] = Field(default_factory=list)


class RewardPayloadData(BaseModel):
    kind: str = "text"
    title: str = ""
    content: str = ""
    scope: str = "students"
    scopeLabel: str = ""
    # ★ 5.8.0：钱包类奖励的实际到账数量与宠物名，学生端 Toast 据此显示
    #   "收到 星 × 5 / 宠物：小火龙"，不会因 content 为空而读不出数量。
    amount: int = 1
    petName: str = ""


# ---- 5.3.1 宠物系统 ------------------------------------------------------
class PetWalletData(BaseModel):
    points: int = 0
    shards: int = 0
    eggs: int = 0
    drawCount: int = 0
    pityCount: int = 0
    equippedPetId: str = ""
    updatedAt: int = 0


class PetOwnedData(BaseModel):
    petId: str = ""
    name: str = ""
    rarity: str = ""
    level: int = 1
    attrInt: int = 1
    attrSta: int = 1
    attrAgi: int = 1
    attrCap: int = 10
    source: str = ""
    obtainedAt: int = 0


class PetCatalogItemData(BaseModel):
    id: str = ""
    name: str = ""
    category: str = ""
    rarity: str = ""


class PetCelebrationData(BaseModel):
    id: int = 0
    klass: str = ""
    student: str = ""
    seatNo: int = 0
    petId: str = ""
    petName: str = ""
    rarity: str = ""
    event: str = ""
    text: str = ""
    ts: int = 0
    duration: int = 10


class PetStudentData(BaseModel):
    wallet: PetWalletData = Field(default_factory=PetWalletData)
    owned: list[PetOwnedData] = Field(default_factory=list)
    catalog: list[PetCatalogItemData] = Field(default_factory=list)
    config: dict = Field(default_factory=dict)
    celebrations: list[PetCelebrationData] = Field(default_factory=list)


class PetOpResult(BaseModel):
    ok: bool = False
    error: str = ""
    need: int = 0
    egg: bool = False
    forced: bool = False
    shards: int = 0
    duplicate: bool = False
    success: bool = False
    petId: str = ""
    name: str = ""
    rarity: str = ""
    celebrate: Optional[PetCelebrationData] = None
    wallet: Optional[PetWalletData] = None

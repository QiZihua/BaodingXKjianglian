/* ----------------------------- 教师端 ----------------------------- */

/**
 * 教师端的数据模型。
 *
 * ★ 字段名与内核 /api/teacher/* 的返回**逐字对应**，
 *   前端不再自己算口径 —— 统计口径的唯一真源是 3.x 的 src/teacher/db.py。
 * ★ 5.2.1 起高频接口的类型由 core/schemas.py 生成到 apiContract.ts，
 *   这里只补“哪些字段必然存在”的约束，避免新旧内核字段缺省时 TS 放宽过头。
 */
import type * as Contract from "./apiContract";
import { teacherApi as _teacherApi } from "./teacherApi";

/** 学生网格 / 表格的一行 */
export type TeacherStudent = Contract.TeacherStudentData & {
  klass: string;
  student: string;
  host: string;
  ip: string;
  lastSeen: number;
  online: boolean;
  count: number;
  rate: number;
  seconds: number;
  lastQid: number | null;
  lastScore: number;
  lastTotal: number;
  lastSeconds: number;
};

/** 概览页的 KPI */
export type TeacherKpi = {
  reports: number;
  students: number;
  rate: number;
  full: number;
  full_rate: number;
  questions: number;
  seconds: number;
  avg_seconds: number;
};

/** 概览页的一道难题 */
export type TeacherHardItem = {
  qid: number;
  subject: string;
  qtitle: string;
  n: number;
  rate: number;
};

export type TeacherOverview = {
  kpi: TeacherKpi;
  /** 分数段分布：[段位, 人数][]（段位是百分数） */
  dist: [string, number][];
  /** 各科得分率 */
  subjects: { subject: string; rate: number; n: number }[];
  /** 最该讲的题（得分率最低） */
  hard: TeacherHardItem[];
};

/** 班级 / 日期清单（顶栏下拉） */
export type TeacherClasses = { items: string[] };
export type TeacherDays = { items: string[] };

/** 呼叫状态（每个学生一条） */
export type TeacherCall = {
  klass: string;
  student: string;
  id: number;
  kind: string;
  text: string;
  qid: string;
  state: string;
  ts: number;
  src: string;
  online: boolean;
};

/** 排名页的一行 */
export type TeacherRankItem = {
  student: string;
  klass: string;
  host: string;
  score: number;
  total: number;
  seconds: number;
  ts: number;
};

/** 排行榜（6.2）：三张榜共用一套口径，由内核一次算好 */
export type BoardSummary = {
  /** 交卷人次 */
  calls: number;
  /** 去重后的人数 */
  people: number;
  /** 正确率 = sum(score)/sum(total)，按人次加权 */
  rate: number;
  avgSeconds: number;
  full: number;
  fullRate: number;
};

export type BoardSubject = {
  subject: string;
  n: number;
  rate: number;
  avgSeconds: number;
  full: number;
  fullRate: number;
};

export type BoardQuestion = {
  qid: number;
  subject: string;
  qtitle: string;
  n: number;
  rate: number;
  avgSeconds: number;
  full: number;
};

/** 记录榜一条：某题满分记录里用时最短的那个人 */
export type BoardRecord = {
  qid: number;
  subject: string;
  qtitle: string;
  klass: string;
  student: string;
  seconds: number;
  total: number;
  ts: number;
};

export type BoardData = {
  summary: BoardSummary;
  subjects: BoardSubject[];
  questions: BoardQuestion[];
  records: BoardRecord[];
};

/** 错题页（按题目聚合） */
export type TeacherWrongItem = {
  qid: number;
  subject: string;
  title: string;
  /** 失分点总数（不是人数 —— 一个学生错 3 个点算 3 个点） */
  errors: number;
  /** 错误人数：在这题上有失分**且还没改对**的学生数 */
  students: number;
  /** 已经改对的人数（不算进错误人数，但名单里看得见） */
  fixed: number;
  /** 作答人次：错误率的分母 */
  attempts: number;
  /** 错误率 0~1（≤ 100%） */
  rate: number;
  /** 涉及班级：[班级, 次数][] */
  klasses: [string, number][];
  /** 错在哪个小题上 */
  subs: { sub: string; text: string; errors: number; label: string }[];
  /** 名单 */
  names: {
    klass: string;
    student: string;
    errors: number;
    /** 后来重做并拿满分了 */
    fixed: boolean;
  }[];
};

/** 某个学生的详情 */
export type TeacherStudentDetail = {
  name: string;
  records: {
    qid: number;
    subject: string;
    score: number;
    total: number;
    seconds: number;
    ts: number;
    /** ★ 7.0.1：这条作答是否看过操作提示（课堂 Beta 用来标注"借提示完成"） */
    hintUsed?: boolean;
  }[];
  /** 薄弱考点（带错误次数）。★ 字段来自 src/teacher/db.py::student_weak：
   *  {qid, sub, op, label, cnt} —— 以前这里写成 {desc,n}，界面读不到就成了空白行。 */
  weak: {
    qid: number;
    sub: number | null;
    op: string;
    label: string;
    cnt: number;
  }[];
};

/** 网络状态 */
export type TeacherNet = {
  running: boolean;
  port: number;
  error: string;
  stats: Record<string, number>;
  /** 本堂课实际收到的成绩条数（顶栏「收卷 / 在线」对账用） */
  session_reports?: number;
  /** 本机所有 IPv4（老师让学生连这个） */
  ips: string[];
};

/** 题目清单（排名页 / 讲题下发用） */
export type TeacherQuestion = {
  qid: number;
  subject: string;
  qtitle: string;
  n: number;
  rate: number;
};

/** 归档区概览 */
export type TeacherArchive = {
  /** 归档过几次 */
  count: number;
  /** 最近一次归档的时间戳 */
  lastTs: number;
  /** 累计归档的成绩条数 */
  totalReports: number;
};

/** 老师下发给学生的题目 */
export type TeacherAssign = {
  ids: number[];
  klass: string;
  ts: number;
  /** ★ 5.1.1 计时：0 = 本轮不计时 */
  duration_sec?: number;
  /** 截止的绝对 Unix 秒 —— 两端都向它倒数，不用本地时长 */
  deadline_ts?: number;
  /** 按题型算出来的自动值（老师手改后仍保留，用于回显） */
  auto_sec?: number;
  on_expire?: "none" | "lock" | "collect";
};

/** 教师端设置（键鼠浮窗等，存 teacher.json） */
export type TeacherSettings = {
  app: string;
  version: string;
  /** 配套的学生端版本号 */
  student: string;
  features: string;
  usage: string;
  thanks: string;
  disclaimer: string;
  contact: string;
  office: string;
  net: TeacherNet;
  archiveDir: string;
};

/** 学生页布局：老师手工调过的卡片顺序与分组（内核 flags 表里存着，跨重启保留） */
export type TeacherStudentsLayout = {
  /** 默认视图（5.5.0 起跨下课保留，老师设一次就一直进这个视图；列表视图已下线） */
  view?: "grid" | "group";
  /** 网格里拖动后的槽位顺序（键 = klass + \u0000 + student） */
  order?: string[];
  /** 自动分组时每组人数 */
  groupSize?: number;
  /** 自动分组方式：顺序切块 / 蛇形均衡 */
  assignMode?: "sequential" | "snake";
  /** 手动分好的组（含组内顺序），空数组 = 回到自动分组 */
  groups?: { id: string; members: string[]; manual?: boolean }[];
  /** ★ 5.5.0 课堂偏好：上课自动开启小组竞赛（**不随下课清**） */
  autoRace?: boolean;
};

/* ------------------------------ 奖励礼包 ------------------------------ */

/** 发礼包的 6 种类型（5.5.3 合并后唯一入口）
 *  url/text          —— 只发礼包卡，学生拆开看内容
 *  points/shard/petEgg —— 礼包卡 + 服务端钱包到账（星 / 碎片 / 蛋）
 *  pet               —— 礼包卡 + 直接给一只指定宠物
 *  以前 points 只能从学生卡片的补偿弹窗发，另外三种点击后也跳到那个弹窗，
 *  学生根本收不到礼包卡 —— 现在全部走这里。 */
export type RewardKind = "url" | "text" | "points" | "pet" | "petEgg" | "shard";
export type RewardScope = "students" | "groups" | "class";

/** 一个接收对象（键 = klass + \u0000 + student，后端只认当前名单里的人） */
export type TeacherRewardTarget = { klass: string; student: string };

export type TeacherRewardSendBody = {
  scope: RewardScope;
  scopeLabel: string;
  targets: TeacherRewardTarget[];
  kind: RewardKind;
  title: string;
  content: string;
  /** 数量：points / petEgg / shard 用（1~1000）。以前是从 content 里猜的。 */
  amount?: number;
  /** 宠物 id：kind=pet 用 */
  petId?: string;
  /** 发送记录按班级筛选用；课中后端会强制本堂班级 */
  klass?: string;
  /** ★ 7.0.5：本次发送的请求号。同一 reqId 重发只入账一次（后端据它派生批次号）。 */
  reqId?: string;
};

export type TeacherRewardSendResult = {
  batch: string;
  sent: number;
  title: string;
  message: string;
  kind?: RewardKind;
  /** 钱包到账份数（points/shard/petEgg/pet 才有意义） */
  walletOk?: number;
  /** 钱包失败的逐条原因 —— 后端不再静默吞异常 */
  walletFailed?: { student: string; reason: string }[];
  /** ★ 7.0.5：同一 reqId 重复提交，后端未再发放（sent=0） */
  duplicate?: boolean;
};

/** 按批次聚合的一条发送记录（已拆开来自学生回执 done=true） */
export type TeacherRewardItem = {
  batch: string;
  kind: RewardKind;
  title: string;
  content: string;
  scope: RewardScope | "";
  scopeLabel: string;
  ts: number;
  targets: number;
  delivered: number;
  opened: number;
};

/** 老师给某个学生的评价（分组页的评价系统 v1） */
export type TeacherReview = {
  klass: string;
  student: string;
  /** 等级：A / B / C / D（空串 = 只写了评语） */
  level: string;
  text: string;
  ts: number;
};

/** 组信息下发的结果 */
export type TeacherGroupPush = {
  /** 实际发到了几个学生端 */
  sent: number;
  /** 发出去的那句话（老师端也显示一份，便于核对） */
  text: string;
};

/** 一条课堂扣分 */
export type TeacherDeduction = {
  ts: number;
  klass: string;
  student: string;
  seat: string;
  reason: string;
  delta: number;
  group: string;
};

/** 课堂状态（上课中 / 未上课）—— klass = 本堂课锁定的班级（可空） */
export type TeacherSession = { started_at?: number; label?: string; klass?: string; mixed?: boolean };

/** 上课弹窗开课前检查（只读）：名单 / 机号 / 上一堂残留数据 */
export type SessionPreflight = Contract.SessionPreflightData & {
  klass: string;
  seats: Required<Contract.SeatParseData>;
  roster: Required<Contract.RosterReadinessData>;
  conflicts: Required<Omit<Contract.SessionConflictData, "messages">> & {
    messages?: string[];
  };
  session: Contract.TeacherSessionData;
};

/* ---------------------------------------------------------------- 4.3.3 */
/** 错题页「按人」Tab 的一行：在座学生（含一题没做的人）+ 他的错题 */
export type TeacherWrongPerson = {
  klass: string;
  student: string;
  host: string;
  ip: string;
  /** 机号（IP 后两位），未知为 null */
  seat: number | null;
  answered: number;
  goal: number;
  level: "zero" | "below" | "ok";
  wrongCount: number;
  lost: number;
  wrongs: {
    qid: number;
    subject: string;
    title: string;
    rate: number;
    /** [失分点, 次数][] */
    subs: [string, number][];
  }[];
};

/** 本堂范围与达标线（课中锁定本班本堂；未上课则按当前筛选） */
export type TeacherWrongScope = {
  inClass: boolean;
  klass: string;
  goal: number;
  auto: boolean;
  assignCount: number;
  /** 机号范围里没签到的机位（学生端没开 / 没登记 / 断网） */
  unsigned: number[];
  below: { 机号: string; 姓名: string; 作答: number; 达标线: number; 状态: string }[];
};

/** 导出结果 */
export type TeacherWrongExport = {
  files: string[];
  folder: string;
  stamp: string;
  count: number;
  message: string;
};

/* ---------------------------------------------------------------- 4.3.4 学情追踪诊断 */
/* ★ 数据全部来自内核 /api/teacher/diagnosis/*，前端只做呈现，不自己算掌握度 /
   分层 / 顽固点 —— 口径唯一真源是 src/teacher/diagnosis.py。

   长期追踪语义：默认按 klass 全历史聚合（绕过课中本堂锁定）。
   掌握度阈值与 4.3.3 达标线同源：<0.5 红 / 0.5~0.79 琥珀 / >=0.8 绿。 */

/** 班级 × 模块 掌握度矩阵（学情总览热力图数据源，方案 A） */
export type DiagnosisOverview = {
  /** 模块名（列），按出现频次降序 */
  modules: string[];
  /** 每个学生一行：mastery 是 mod → 近因加权得分率(0~1) */
  students: {
    student: string;
    /** 综合掌握度（近因加权）；null = 数据不足 */
    overall: number | null;
    level: "red" | "amber" | "green";
    mastery: Record<string, number>;
    /** 5.0.2：能力域掌握度（域 → 0~1），热力图主视图用它 */
    domains?: Record<string, number>;
  }[];
  /** 班级×模块 平均掌握度（底部汇总行） */
  class_matrix: Record<string, number | null>;
  /** 5.0.2：能力域列（按题库科目分组，≤6 列，不随题量增长） */
  domains?: string[];
  /** 5.0.2：班级×能力域 平均掌握度 */
  domain_matrix?: Record<string, number | null>;
  /** 5.0.2：每个能力域下挂哪些考点（考点明细二级视图用） */
  modules_of_domain?: Record<string, string[]>;
  /** 5.0.2：考点 → 所属能力域 */
  mod_domain?: Record<string, string>;
  /** 5.0.0：真实覆盖的课堂周期数、首末记录时间（供顶栏覆盖提示） */
  summary: {
    total: number; red: number; amber: number; green: number;
    lesson_count: number; first_ts: number; last_ts: number;
  };
};

/** 5.0.2 概览页「本堂」数据（按下发水位线切分，不是按天） */
export type SessionQuestion = {
  qid: number;
  title: string;
  subject: string;
  /** 本轮该题提交人次 */
  n: number;
  /** 平均得分率 0~1 */
  rate: number;
  /** 该题满分人次 */
  full: number;
};

export type SessionView = {
  /** 当前下发；null = 本堂没下发（此时按上课时刻切分） */
  assign: TeacherAssign | null;
  klass: string;
  base_id: number;
  /** false = 既没下发也没上课，本堂无数据 */
  on: boolean;
  /** 达标线（作答题数） */
  goal: number;
  questions: SessionQuestion[];
  /** 本轮提交条数（人次） */
  reports: number;
  /** 本轮交卷人数（去重学生） */
  submitted: number;
  full: number;
  rate: number;
  dist: [string, number][];
  subjects: { subject: string; n: number; rate: number }[];
};

/** 最近一堂已归档课的成绩摘要（概览页「与上一堂比」） */
export type LessonLast = {
  lesson_id: number;
  klass: string;
  label: string;
  started_at: number;
  ended_at: number;
  reports: number;
  people: number;
  rate: number;
  full: number;
} | null;

/** 学生个人纵向报告（个人学情 tab / 抽屉用） */
export type DiagnosisStudent = {
  student: string;
  /** 近 30 天综合掌握度（null = 没有近 30 天数据） */
  overall_now: number | null;
  /** 30 天之前的综合掌握度（null = 没有更早数据） */
  overall_before: number | null;
  /** 成长 = 近 30 天 − 更早（null = 样本不足或无法比较） */
  growth: number | null;
  /** 近 30 天 / 更早各自的记录日数（样本门限用） */
  recent_days: number;
  earlier_days: number;
  /** 时间轴（按天聚合，升序）：每天的平均得分率与题量 */
  timeline: { date: string; rate: number; count: number }[];
  /** 5.0.0：按课堂周期聚合的时间轴，回应「同班不同课」 */
  lesson_timeline: { lesson: string; rate: number; count: number; ts: number }[];
  /** 5.0.0：覆盖课次与时间跨度 */
  lesson_count: number;
  first_ts: number;
  last_ts: number;
  /** 各模块掌握度 + 是否顽固（跨 >=2 天或 >=2 堂课仍错） */
  modules: {
    module: string;
    rate: number;
    level: "red" | "amber" | "green";
    stubborn: boolean;
    err_days: number;
    err_lessons: number;
    last_ts: number;
  }[];
  /** 顽固模块清单（跨堂复现） */
  stubborn: string[];
  /** 干预建议（文案，内核按多信号生成） */
  suggestion: string;
};

/** 5.0.1 授课进度：每班最新一条是当前进度，历史全留 */
export type TeachProgress = {
  klass: string;
  qid: number;
  qids: number[];
  qtitle: string;
  subject: string;
  note: string;
  /** manual=手动标记 / auto=下发题目自动记录 / undo=老师取消了这道 */
  source: "manual" | "auto" | "undo";
  updated_at: number;
};

/** 后进生看板里的一个人（6.3.1：level 直接复用 overview 分层，顽固/低分只做排序说明） */
export type DiagnosisLaggard = {
  student: string;
  overall: number | null;
  level: "red" | "amber" | "green";
  /** 顽固点：模块「最近一次仍错」∩「跨 >=2 天或 >=2 堂课出现过错」 */
  stubborn_count: number;
  /** 近 30 天低分题数（每题最新一次 rate<0.6，按题去重，不按提交次数） */
  recent_below: number;
  /** 参与统计的堂次天数 */
  days: number;
  /** 5.0.0：参与统计的课堂周期数 */
  lessons: number;
  /** 6.3.1：近 30 天题均 − 更早题均（各侧 >=2 题才算；null = 样本不足） */
  growth?: number | null;
  /** 成长明显（>=3pt，可培为小老师） */
  improving: boolean;
};

/** 帮扶分层（三色与 overview 同源，单一分层来源） */
export type DiagnosisLaggards = {
  red: DiagnosisLaggard[];
  amber: DiagnosisLaggard[];
  green: DiagnosisLaggard[];
  summary: { red: number; amber: number; green: number };
};

/** 考点 → 能力模块映射维护：一条出现的考点（6.3.1：按 label × 科目区分） */
export type KpointItem = {
  /** 官方考点名（来自 failed_items.label） */
  label: string;
  /** 科目（word / excel / ppt / win / net / choice；空串 = 来自老快照无科目） */
  subject: string;
  /** 出现频次（错题里这个考点被错过的次数） */
  count: number;
  /** 老师精确映射到的模块（空串 = 未精确映射） */
  module: string;
  /** 6.3.1：动作句/路径型标签的模式归并结果（空串 = 无） */
  auto: string;
};

/** 映射维护界面数据 */
export type DiagnosisKpoints = {
  items: KpointItem[];
  /** 已经存在的模块名清单 */
  modules: string[];
};

/** 待确认/合并的姓名（按班分组） */
export type IdentityPending = { klass: string; names: string[] }[];

/** 热点 → 操作提示的一条路径（7.1.0：与学生在提示窗看到的是同一条数据） */
export type HintPathRow = {
  /** 代表题号 */
  code: string;
  title: string;
  subject: string;
  /** 菜单路径（`→` 分隔） */
  path: string;
  /** 这句要求对应的题面原句 */
  sub: string;
  rid: number;
  prop: string;
  /** 这条路径在几道题里出现 */
  count: number;
  /** 出现过的题号（最多 8 个） */
  codes: string[];
};

/* ---------------------------------------------------------------- 学生名单（5.0.5） */

export type RosterRow = {
  id: number;
  klass: string;
  student: string;
  seq: number;
  seat: string;
  source: string;
  batch: string;
  updated_at: number;
  /** 本堂课出现过（seen / reports）——「已登记」 */
  registered?: boolean;
};

export type RosterData = {
  klass: string;
  rows: RosterRow[];
  strict: boolean;
  ver: string;
  counts: Record<string, number>;
};

export type RosterImportResult = {
  added: number;
  exists: number;
  invalid: { klass: string; student: string; why: string }[];
  batch: string;
};

export type RosterOrphan = {
  klass: string;
  student: string;
  count: number;
  ts: number;
  /** 该班有没有名单：false = 还没导入，界面别催 */
  hasRoster: boolean;
};

export type RosterHistory = {
  klass: string;
  student: string;
  count: number;
  ts: number;
};

/** 学生端登记校验（student 端用） */
export type RosterCheck = {
  allowed: boolean;
  status: "ok" | "unknown" | "no_roster" | "unreachable" | "offline" | "invalid" | "wrong_class" | "wrong_seat";
  message: string;
  klass?: string;
  student?: string;
  /** P2-2：教师端确认的机号（名单座位优先，IP 兜底） */
  seatNo?: number | null;
  seatSource?: "roster" | "ip" | "";
};

/** 座位表（5.0.7）：老师指定，改完落库，下节课默认沿用 */
export type SeatPlan = {
  rows: RosterRow[];
  bySeat: Record<string, { id: number; student: string }>;
  byName: Record<string, string>;
  unseated: { id: number; student: string }[];
  log: { student: string; from: string; to: string; kind: string; ts: number }[];
  count: number;
  seated: number;
  message?: string;
};

/* ----------------------------- 2026-12-10 运行诊断 ----------------------------- */

/** 单条写连接的健康快照 */
export type DiagDbDetail = {
  path: string;
  /** 是否有未提交的写事务（true = 写锁被占着，别人写不进去） */
  write_txn_open: boolean;
  /** 看门狗强制回滚过几次（>0 说明真发生过写事务泄漏） */
  txn_recoveries: number;
  readers: number;
};

/** 运行诊断（/api/teacher/diag）：成绩库写锁 / TCP 服务（5.4.0 起无判分队列与内容服务） */
export type DiagInfo = {
  db: { instances?: number; details?: DiagDbDetail[]; error?: string };
  net: {
    running: boolean;
    port: number;
    error: string;
    session_reports?: number;
    stats?: Record<string, number>;
  };
};

/* ------------------------------ 5.6.0 课堂功能 ------------------------------ */

/** 四种任务模板；内核交卷时按模板判定，老师不手工核销。 */
export type TeacherTaskTemplate = "correct_n" | "streak" | "accuracy" | "question";

/** 对象：全班 = "all"，部分学生 = 姓名数组。 */
export type TeacherTaskAudience = "all" | string[];

export type TeacherTaskReward = {
  points: number;
  shards: number;
  eggs: number;
};

export type TeacherTask = {
  taskId: string;
  klass: string;
  template: TeacherTaskTemplate | string;
  name: string;
  target: number;
  reward: TeacherTaskReward;
  audience: TeacherTaskAudience | string;
  active?: boolean;
  status?: string;
  roundKey?: string;
  createdAt?: number;
  endedAt?: number;
  rewardPoints?: number;
  rewardShards?: number;
  rewardEggs?: number;
};

export type TeacherTaskProgress = {
  taskId: string;
  student: string;
  name?: string;
  taskName?: string;
  done?: boolean;
  claimed?: boolean;
  progress?: number;
  achievedAt?: number;
};

export type TeacherTaskCreateBody = {
  klass: string;
  template: TeacherTaskTemplate;
  name: string;
  target: number;
  reward_points: number;
  reward_shards: number;
  reward_eggs: number;
  audience: TeacherTaskAudience;
  /** ★ 5.8.7：绑定下发批次；不传则由内核按"当前这一批下发"自动补齐 */
  assign_ts?: number;
  qids?: number[];
  base_id?: number;
  deadline_ts?: number;
};

/** 碎片商店商品（字段与 features._shop_dict 一致）。 */
export type TeacherShopItem = {
  id?: number;
  sku: string;
  name: string;
  kind: string;
  priceShards: number;
  price_shards?: number;
  limitPer?: string;
  limit_per?: string;
  stock: number;
  enabled: boolean;
  payload?: Record<string, unknown>;
};

/** 羁绊规则：requirement/effect 均为 JSON 对象。 */
export type TeacherBondRule = {
  id?: number;
  bondId: string;
  name: string;
  requirement: Record<string, unknown>;
  effect: Record<string, number>;
  enabled: boolean;
};

/**
 * 5.6.0 API 兼容入口。
 *
 * 历史上的接口实现都在 teacherApi.ts；这里按调用方习惯再导一份同名方法，
 * 只做转发，避免两处各写一遍 URL / 信封解析。
 */
export const apiTeacher = {
  tasks: _teacherApi.tasks,
  taskCreate: _teacherApi.taskCreate,
  taskProgress: _teacherApi.taskProgress,
  taskEnd: _teacherApi.taskEnd,
  shop: _teacherApi.shop,
  shopSet: _teacherApi.shopSet,
  bonds: _teacherApi.bonds,
  bondSet: _teacherApi.bondSet,
};

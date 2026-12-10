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

/** ★ 5.2.0 全量迁移：集中判分队列的一条记录 */
export type TeacherGradeAttempt = {
  attempt_id: string;
  qid: number;
  klass: string;
  student: string;
  /** pending / running / done / failed */
  state: string;
  got: number | null;
  total: number | null;
  error: string;
  created_at: number;
  updated_at: number;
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
  /** 上次看的视图（回来接着看，不用每次点分组） */
  view?: "grid" | "table" | "group";
  /** 网格里拖动后的槽位顺序（键 = klass + \u0000 + student） */
  order?: string[];
  /** 自动分组时每组人数 */
  groupSize?: number;
  /** 自动分组方式：顺序切块 / 蛇形均衡 */
  assignMode?: "sequential" | "snake";
  /** 手动分好的组（含组内顺序），空数组 = 回到自动分组 */
  groups?: { id: string; members: string[]; manual?: boolean }[];
};

/* ------------------------------ 奖励礼包 ------------------------------ */

export type RewardKind = "url" | "text" | "pet" | "petEgg" | "shard";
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
  /** 发送记录按班级筛选用；课中后端会强制本堂班级 */
  klass?: string;
};

export type TeacherRewardSendResult = {
  batch: string;
  sent: number;
  title: string;
  message: string;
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
export type TeacherSession = { started_at?: number; label?: string; klass?: string };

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
  /** 成长 = 近 30 天 − 更早（null = 无法比较） */
  growth: number | null;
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

/** 后进生看板里的一个人 */
export type DiagnosisLaggard = {
  student: string;
  overall: number | null;
  level: "red" | "amber" | "green";
  /** 跨 >=2 堂仍错的模块数 */
  stubborn_count: number;
  /** 近 30 天低分（<0.6）堂次 */
  recent_below: number;
  /** 参与统计的堂次天数 */
  days: number;
  /** 5.0.0：参与统计的课堂周期数 */
  lessons: number;
  /** 绿层里成长明显（可培为小老师） */
  improving: boolean;
};

/** 后进生分层（多信号融合） */
export type DiagnosisLaggards = {
  red: DiagnosisLaggard[];
  amber: DiagnosisLaggard[];
  green: DiagnosisLaggard[];
  summary: { red: number; amber: number; green: number };
};

/** 考点 → 能力模块映射维护：一条出现的考点 */
export type KpointItem = {
  /** 官方考点名（来自 failed_items.label） */
  label: string;
  /** 出现频次（错题里这个考点被错过的次数） */
  count: number;
  /** 当前映射到的模块（空串 = 待映射） */
  module: string;
};

/** 映射维护界面数据 */
export type DiagnosisKpoints = {
  items: KpointItem[];
  /** 已经存在的模块名清单 */
  modules: string[];
};

/** 待确认/合并的姓名（按班分组） */
export type IdentityPending = { klass: string; names: string[] }[];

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

/* ----------------------------- 5.2.0 内容管理 ----------------------------- */

/** 内容服务状态 */
export type ContentStatus = {
  ok: boolean;
  version: string;
  previous_version: string;
  port: number;
  token: string;
  question_count: number;
  enabled_types: string[];
  manifest: {
    bank_version?: string;
    source_hash?: string;
    rule_patch_version?: string;
    grader_engine_version?: string;
    required_student_protocol?: string;
    created_at?: string;
    counts?: Record<string, number>;
  };
  versions: string[];
  /** 待生效版本（导了补丁但还没到下课/没切换）—— 空串表示没有 */
  pending_version?: string;
  /** 本次导入实际走过的版本链（含自动链式补齐的中间版本） */
  chain?: string[];
  error: string;
  /** 8.1 后台自动构建进度（顶栏状态徽标读这里） */
  build: {
    active: boolean;
    stage: string;
    version: string;
    error: string;
  };
};

/** 内容版本信息 */
export type ContentVersion = {
  version: string;
  question_count: number;
  created_at: string;
  counts: Record<string, number>;
};

/** 增量补丁的逐题明细（预览与导入结果共用） */
export type PatchChange = {
  qid: number;
  code: string;
  type: string;
  qtype?: string;
  title: string;
  /** add=新增题 del=删除题 mod=题干/素材等改动 score=只改评分口径 */
  change: "add" | "del" | "mod" | "score";
  fields: { name: string; old: string; new: string }[];
  scores: { op: "plus" | "minus" | "edit"; text: string; from: string; to: string; was?: string }[];
};

export type PatchPreview = {
  descriptor: {
    base_version: string;
    target_version: string;
    created_at: string;
    note: string;
    removes: number;
    files: number;
    size: number;
    name: string;
  };
  counts: {
    added: number;
    removed: number;
    modified: number;
    score_added: number;
    score_removed: number;
    score_edited: number;
    questions_before: number;
    questions_after: number;
  };
  items: PatchChange[];
  truncated: number;
  total: number;
};

/** 版本历史里的一行 */
export type ContentHistoryItem = {
  version: string;
  questions: number;
  counts: Record<string, number>;
  rule_patch_version: string;
  grader_engine_version: string;
  created_at: string;
  /** built=安装包内置/自动构建 patch=增量补丁 */
  source: "built" | "patch" | string;
  source_name: string;
  /** 补丁的基线版本（built 为空） */
  source_base?: string;
  /** 补丁文件大小（字节） */
  source_size?: number;
  /** 补丁文件在本机补丁库里的绝对路径（用于「查看明细」） */
  patch_path?: string;
  current: boolean;
  pending: boolean;
};

export type ContentHistory = {
  ok: boolean;
  items: ContentHistoryItem[];
  pending: string;
  versions: string[];
  keep: number;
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

/** 集中判分队列 */
export type DiagGrade = {
  queued: number;
  running: number;
  done: number;
  failed: number;
  rejected: number;
  workers: number;
  queue_max: number;
};

/** 运行诊断（/api/teacher/diag）：库写锁 / 判分队列 / 内容服务存活 / 网络 */
export type DiagInfo = {
  db: { instances?: number; details?: DiagDbDetail[]; error?: string };
  grade: DiagGrade & { error?: string };
  content: {
    version?: string;
    port?: number;
    listening?: boolean;
    error?: string;
    question_count?: number;
    selfcheck?: {
      ok: boolean;
      fails: number;
      restarts: number;
      error: string;
      last_ok: number;
    };
  };
  net: {
    running: boolean;
    port: number;
    error: string;
    session_reports?: number;
    stats?: Record<string, number>;
  };
};

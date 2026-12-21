/* 教师端的接口封装。
 *
 * ★ 所有"统计口径"都在内核（3.x 的 src/teacher/db.py），
 *   前端只负责取数与呈现，不自己算平均分/错误率 —— 否则两边迟早对不上。
 */

import { request, post } from "./api";

/** 5.10 内容分发：内容包状态（设置页「内容分发」卡片） */
export type ContentPkg = {
  /** 内容指纹（16 位十六进制），学生端据此判断要不要重新下载 */
  version: string;
  /** 给人看的版本名，形如「12-17 17:03」= 这一份内容第一次启用的时刻 */
  label?: string;
  name: string;
  size: number;
  count: number;
  at: number;
  /** "xke1" = 混淆包；空 = 明文（教师端关掉了 XK_CONTENT_ENCRYPT） */
  enc: string;
  /** 题库是否自带评分模块（.judge/） */
  judge?: boolean;
  /** 自带评分模块的版本标识 */
  judge_version?: string;
  pinned: boolean;
  port: number;
  running: boolean;
  error: string;
};

/** 5.11 内容包导入：预检结果的评分模块部分 */
export type BankImportJudge = {
  present: boolean;
  version: string;
  files: number;
  ok: boolean;
  msg: string;
  mode: string;
  selftest?: { id: string; type?: string; ok: boolean; msg?: string }[];
};

/** 5.11 内容包导入：预检结果（导入前先把"会变成什么样"摆出来） */
export type BankImportPrecheck = {
  kind: "zip" | "dir";
  path: string;
  bank_dir: string;
  name: string;
  files: number;
  size: number;
  size_text: string;
  questions: number;
  rules: number;
  by_type: Record<string, number>;
  judge: BankImportJudge;
  current: {
    name?: string;
    questions?: number;
    rules?: number;
    by_type?: Record<string, number>;
    /** 现在这套内容的版本名（12-17 17:03） */
    label?: string;
  };
  warnings: string[];
  blocked: string;
  can_apply: boolean;
};

/** 5.11 内容包导入：落地结果 */
export type BankImportResult = {
  name: string;
  path: string;
  backup: string;
  backups: string[];
  info: { questions: number; files: number; size: number; size_text: string; by_type: Record<string, number> };
  judge: { engine: string; ready: boolean; version: string; msg: string; mode: string };
  content: { ok: boolean; error?: string; info?: ContentPkg; diff?: ContentDiff };
};

/** 5.11 换题库时留档的旧版 */
export type BankBackup = {
  name: string;
  path: string;
  files: number;
  size: number;
  size_text: string;
};

/** 5.10 更新总结：相比上一版新增 / 修改 / 删除的文件 */
export type ContentDiff = {
  /** 第一次生成（没有可比对的上一版） */
  first: boolean;
  old_version: string;
  new_version: string;
  /** 两个版本的时间名字，界面就显示这两个 */
  old_label?: string;
  new_label?: string;
  added: string[];
  removed: string[];
  changed: string[];
  same: number;
  files: number;
  old_size: number;
  new_size: number;
  cost_ms: number;
};
import type * as Contract from "./apiContract";
import type {
  TeacherArchive,
  TeacherAssign,
  TeacherCall,
  TeacherClasses,
  TeacherDays,
  TeacherNet,
  TeacherOverview,
  TeacherQuestion,
  TeacherRankItem,
  BoardData,
  TeacherSettings,
  TeacherStudent,
  TeacherStudentDetail,
  TeacherGroupPush,
  TeacherReview,
  TeacherDeduction,
  TeacherSession,
  SessionPreflight,
  TeacherStudentsLayout,
  TeacherRewardSendBody,
  TeacherRewardSendResult,
  TeacherRewardItem,
  TeacherWrongItem,
  TeacherWrongPerson,
  TeacherWrongScope,
  TeacherWrongExport,
  DiagnosisOverview,
  DiagnosisStudent,
  DiagnosisLaggards,
  DiagnosisKpoints,
  IdentityPending,
  TeachProgress,
  SessionView,
  LessonLast,
  RosterData,
  RosterImportResult,
  RosterOrphan,
  RosterHistory,
  SeatPlan,
  DiagInfo,
  TeacherTask,
  TeacherTaskProgress,
  TeacherTaskCreateBody,
  TeacherShopItem,
  TeacherBondRule,
} from "./apiTeacher";

/** 顶栏筛选：班级 / 日期 / 是否含演示记录 */
export type TeacherFilter = {
  klass?: string;
  day?: string;
  /** 含教师机自己的演示记录（3.x 的 inc 开关，默认关） */
  demo?: boolean;
  /** 按能力热点过滤错题（学情页「看错题」带过来） */
  hotspot?: string;
};

/** 教师主界面一次轮询的聚合结果（原 6 接口合并，P0-4）。 */
export type TeacherDashboard = {
  overview: TeacherOverview;
  students: Omit<Contract.TeacherStudentsData, "items"> & {
    items: TeacherStudent[];
  };
  calls: { items: TeacherCall[] };
  net: TeacherNet;
  banHelp: { on: boolean };
  assign: TeacherAssign | null;
  serverNow: number;
};

/**
 * 拼查询串。
 *
 * 空值一律不传（后端把空串当"不过滤"）；`extra` 里的是**必填**参数
 * （比如 qid / name），要放在前面还是后面都行，后端都是按名字取。
 */
function qs(f: TeacherFilter = {}, extra?: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  if (extra) for (const [k, v] of Object.entries(extra)) {
    if (v == null || v === "") continue;
    p.set(k, v);
  }
  if (f.klass) p.set("klass", f.klass);
  if (f.day) p.set("day", f.day);
  if (f.demo) p.set("demo", "1");
  const s = p.toString();
  return s ? "?" + s : "";
}

export const teacherApi = {
  /** 班级清单（顶栏下拉）：含老师用过的班级簿，下课清空成绩也不会丢 */
  classes: () => request<TeacherClasses>("/api/teacher/classes"),

  /** 记住 / 移除一个常用班级（跨下课保留，存在内核 flags 里） */
  klassBook: (action: "add" | "forget", klass: string) =>
    post<{ items: string[] }>("/api/teacher/klass_book", { action, klass }),

  /** 有成绩的日期（新的在前） */
  days: (klass?: string) =>
    request<TeacherDays>("/api/teacher/days" + qs({ klass })),

  /** 概览：KPI / 分布 / 各科 / 难题榜 */
  overview: (f: TeacherFilter = {}) =>
    request<TeacherOverview>("/api/teacher/overview" + qs(f)),

  /** ★ 5.2.1 P0-4：首屏一次拉全，替代 overview/students/calls/net/banHelp/assign 六连发 */
  dashboard: (f: TeacherFilter = {}) =>
    request<TeacherDashboard>("/api/teacher/dashboard" + qs(f)),


  /** 学生名单（网格 / 表格共用一份数据；顺带返回本轮下发与积分） */
  students: (f: TeacherFilter = {}) =>
    request<
      Omit<Contract.TeacherStudentsData, "items"> & { items: TeacherStudent[] }
    >("/api/teacher/students" + qs(f)),

  /** 呼叫状态（铃铛 / 红条） */
  calls: (klass?: string) =>
    request<{ items: TeacherCall[] }>("/api/teacher/calls" + qs({ klass })),

  /** 库里出现过的题目（排名页 / 讲题下发用） */
  questions: (f: TeacherFilter = {}) =>
    request<{ items: TeacherQuestion[] }>("/api/teacher/questions" + qs(f)),

  /** 排行榜：科目榜 / 题目榜 / 记录榜 + 一组总览数字（6.2 新） */
  board: (f: TeacherFilter = {}) =>
    request<BoardData>("/api/teacher/board" + qs(f)),

  /** 某题的得分排名 */
  rank: (qid: number, f: TeacherFilter = {}) =>
    request<{ qid: number; items: TeacherRankItem[] }>(
      "/api/teacher/rank" + qs(f, { qid: String(qid) }),
    ),

  /** 错题（按题目聚合） */
  wrong: (f: TeacherFilter = {}) =>
    request<{ items: TeacherWrongItem[] }>("/api/teacher/wrong" + qs(f)),

  /** 错题「按人」Tab：在座名单 + 每人错题 + 本堂作答 / 达标线 / 未签到机位。
   *  零作答的人也在里面（分母来自 seen，不依赖他有没有评分）。 */
  wrongByStudent: (f: TeacherFilter = {}) =>
    request<{ items: TeacherWrongItem[]; people: TeacherWrongPerson[];
              scope: TeacherWrongScope }>(
      "/api/teacher/wrong/by_student" + qs(f),
    ),

  /** 导出本堂错题清单（纯 TXT、不带姓名）。mode: class 全班讲义 /
   *  each 每人一份（按机号）/ both 两份都要。下课时还会自动生成一份全班讲义。 */
  exportWrong: (mode: "class" | "each" | "both", f: TeacherFilter = {}) =>
    post<TeacherWrongExport>("/api/teacher/wrong/export", {
      mode,
      hotspot: f.hotspot,
      klass: f.klass,
      day: f.day,
      demo: f.demo,
    }),

  /** 改本堂达标线；"auto" = 回到自动跟随下发题数 */
  setGoal: (goal: number | "auto") =>
    post<{ goal: number; manual: number; auto: boolean; assignCount: number }>(
      "/api/teacher/goal", { goal },
    ),

  /** 某个学生的详情 */
  student: (name: string, f: TeacherFilter = {}) =>
    request<TeacherStudentDetail>(
      "/api/teacher/student" + qs(f, { name }),
    ),

  /** 网络状态（端口 / 本机 IP / 收发计数） */
  net: () => request<TeacherNet>("/api/teacher/net"),

  /** 设置页内容（教师端文案 + 键鼠浮窗 + 网络） */
  settings: () => request<TeacherSettings>("/api/teacher/settings"),

  /** 保存键鼠浮窗样式（C14）。落盘在内核的 teacher.json 里。 */

  /** 归档区概览 */
  archives: () => request<{ items: TeacherArchive[] }>("/api/teacher/archives"),

  /** 当前下发给学生的题目 */
  assign: () =>
    request<{ assign: TeacherAssign | null; server_now: number }>(
      "/api/teacher/assign"),
  /** 「+1 分钟」：把本轮截止时间往后推（服务端算，前端只显示） */
  assignExtend: (sec = 60) =>
    post<{ message: string; duration_sec: number; deadline_ts: number; server_now: number }>(
      "/api/teacher/assign/extend", { sec }),
  /** 单题时长预设（秒）：前端算"本轮自动多少分钟"要用同一份口径 */
  timerPresets: () =>
    request<{ op_sec: number; choice_sec: number; choice_keys: string[] }>(
      "/api/teacher/timer"),

  /** 禁止请教开关状态 */
  banHelp: () => request<{ on: boolean }>("/api/teacher/ban_help"),

  /** 老师的呼叫动作：ask 点名 / note 指导 / reply 回复 / done 已处理 /
   *  ignore 忽略 / close 结束呼叫 */
  call: (
    kind: "ask" | "note" | "reply" | "done" | "ignore" | "close",
    body: { klass: string; student: string; text?: string; host?: string },
  ) => post<{ message: string }>("/api/teacher/call", { kind, ...body }),

  /** 开启/关闭「禁止请教」 */
  setBanHelp: (on: boolean) =>
    post<{ on: boolean }>("/api/teacher/ban_help", { on }),

  /** 一键归档（归档后不再进统计） */
  archive: (label: string) =>
    post<{ path: string; message: string }>("/api/teacher/archive", { label }),

  /** 导入学生成绩包 */
  importRecords: (path: string, mode: "merge" | "replace") =>
    post<{ message: string }>("/api/teacher/import", { path, mode }),

  /** 清空当前库 */
  clear: () => post<{ message: string }>("/api/teacher/clear", {}),

  /** 下发题目给某个班。
   *  ``duration`` 缺省/undefined = 按题型自动；显式 0 = 不计时 */
  setAssign: (ids: number[], klass = "", duration?: number | null) =>
    post<{
      ids: number[]; message: string; duration_sec: number;
      deadline_ts: number; auto_sec: number; server_now: number;
    }>("/api/teacher/assign", {
      ids, klass,
      ...(duration === undefined ? {} : { duration }),
    }),

  /** 结束下发。
   *  ★ 内核的路由是 POST /api/teacher/assign，**ids 传空 = 清除**
   *    （没有 /assign/clear 这个路由 —— 原来调它会 404）。 */
  clearAssign: () => post<{ ok: boolean }>("/api/teacher/assign", { ids: [] }),

  /** 记一条课堂扣分（一人扣分，全组连坐） */
  deduct: (body: {
    klass: string;
    student: string;
    seat?: string;
    reason: string;
    delta: number;
    group?: string;
  }) => post<{ rec: TeacherDeduction }>("/api/teacher/deduct", body),

  /** 当堂扣分记录 + 课堂状态 */
  deductions: (klass?: string) =>
    request<{ items: TeacherDeduction[]; count: number; session: TeacherSession }>(
      "/api/teacher/deductions" + qs({ klass }),
    ),

  /** 开课前检查（只读）：名单是否就绪、机号范围解析、上一堂残留数据 */
  sessionPreflight: (klass: string, seats: string) =>
    request<SessionPreflight>(
      "/api/teacher/session/preflight"
      + qs({}, { klass: klass || "", seats: seats || "" }),
    ),

  /** 当前是否在上课（只读）。5.10：课堂期间题库/数据源入口要锁住。 */
  sessionState: () =>
    request<{
      on: boolean;
      startedAt: number;
      klass: string;
      label: string;
      /** ★ 6.2.2：混班练习（不锁班级，全机房任何班都能登记） */
      mixed?: boolean;
    }>("/api/teacher/session"),

  /** 5.10 内容版本：本堂课钉住的版本 + 各机同步情况（学生卡片「未同步」角标用） */
  contentState: () =>
    request<{
      expected: string;
      items: { klass: string; student: string; version: string; state: string; at: number }[];
      mismatch: number;
      unknown: number;
      synced: number;
      pinned: boolean;
      service: boolean;
      error: string;
      /** 内容分发卡片用的包信息（5.10 台阶 3 起） */
      pkg: ContentPkg;
    }>("/api/teacher/content"),

  /** 改完题库点「重新生成内容包」：重算指纹重打包，并把差异带回来（课中被拦） */
  contentRebuild: () =>
    post<{ info: ContentPkg; diff: ContentDiff }>("/api/teacher/content/rebuild", {}),

  /** 手动解锁本堂内容版本（课后会自动解锁，这里是失败时的手动兜底） */
  contentUnlock: () => post<{ version: string }>("/api/teacher/content/unlock", {}),

  /** 5.11 导入内容包第一步：预检（只读，不动现有题库） */
  bankPrecheck: (path: string) =>
    post<BankImportPrecheck>("/api/teacher/content/bank/precheck", { path }),

  /** 5.11 导入内容包第二步：真导入（旧题库留档 → 新题库补位 → 重出内容包） */
  bankImport: (path: string, name?: string) =>
    post<BankImportResult>("/api/teacher/content/bank/import", {
      path,
      name: name || "",
    }),

  /** 5.11 换题库时留档的旧版列表 */
  bankBackups: () =>
    request<{ items: BankBackup[] }>("/api/teacher/content/bank/backups"),

  /** 上课 / 下课（上课选班级锁定本堂范围；下课导出扣分 JSON、归档成绩、重置全部课堂态） */
  session: (action: "start" | "end", opts?: {
    klass?: string;
    label?: string;
    /** 本堂机号范围（如 "1-56"），用来标出没签到的机位；留空 = 不检查 */
    seats?: string;
    /** 有未归档残留时，确认后强制开课（服务端会重置课堂态） */
    force?: boolean;
    /** ★ 6.2.2 授课模式："single" 单班授课（默认）| "mixed" 混班练习（不锁班级） */
    mode?: "single" | "mixed";
  }) =>
    post<{
      on: boolean;
      count?: number;
      files?: string[];
      message: string;
    }>("/api/teacher/session", {
      action,
      klass: opts?.klass || "",
      label: opts?.label || "",
      seats: opts?.seats || "",
      force: !!opts?.force,
      mode: opts?.mode || (action === "start" ? "single" : ""),
    }),

  /** 小组竞赛开关（L2 开始/结束竞赛，默认关；关着时学生端界面不变） */
  groupRace: () => request<{ on: boolean }>("/api/teacher/group_race"),
  setGroupRace: (on: boolean) =>
    post<{ on: boolean; message: string }>("/api/teacher/group_race", { on }),

  /** 分组模式总开关（L0/L1，默认关） */
  groupMode: () => request<{ on: boolean }>("/api/teacher/group_mode"),
  setGroupMode: (on: boolean) =>
    post<{ on: boolean; message: string }>("/api/teacher/group_mode", { on }),

  /** 把「本组信息」发到组内每个学生的学生端（老师消息窗） */
  pushGroup: (body: {
    name: string;
    count: number;
    rate: number | null;
    worst?: { student: string; seat: string; wrong: number } | null;
    members: { klass: string; student: string }[];
  }) => post<TeacherGroupPush>("/api/teacher/group/push", body),

  /** 写一条评价（默认同时下发到该学生端） */
  review: (body: {
    klass: string;
    student: string;
    level?: string;
    text?: string;
    push?: boolean;
  }) => post<{ review: TeacherReview; sent: number }>("/api/teacher/review", body),

  /** 读评价（分组页回显） */
  reviews: (klass?: string) =>
    request<{ items: TeacherReview[]; count: number }>(
      "/api/teacher/reviews" + qs({ klass }),
    ),

  /** 改某个学生的姓名/班级 */
  rename: (old: string, name: string, klass: string) =>
    post<{ message: string }>("/api/teacher/rename", { old, name, klass }),

  /** 学生页布局（卡片顺序 / 分组）—— 存在内核 flags 表里，重启、换窗口都还在 */
  layout: () =>
    request<{ layout: TeacherStudentsLayout | null }>("/api/teacher/layout"),

  /** 保存学生页布局。传 null = 清除（回到全自动排序/分组） */
  saveLayout: (layout: TeacherStudentsLayout | null) =>
    post<{ layout: TeacherStudentsLayout | null }>("/api/teacher/layout", { layout }),

  /* -------------------------- 奖励礼包（5.2.x） -------------------------- */
  /** 发一份礼包：学生端先收到未拆封卡片，拆开后才显示内容 */
  rewardSend: (body: TeacherRewardSendBody) =>
    post<TeacherRewardSendResult>("/api/teacher/reward/send", body),

  /** 按批次看发送记录 / 已送达 / 已拆开 */
  rewards: (limit = 20) =>
    request<{ items: TeacherRewardItem[] }>("/api/teacher/rewards?limit=" + limit),

  /* ---------------------------------------------------------- 4.3.4 学情追踪诊断
     ★ 故意绕过课中 classroom_scope 的本堂锁定：学情追踪要的是跨课堂全历史。 */

  /** 班级 × 模块 掌握度矩阵（热力图数据源）。
   *  注意：这里用 klass 当作必填（学情按班聚合）；不传则后端按"全库"算，意义不大。
   *  range：``""`` 全部历史 / ``7d`` 近 7 天 / ``30d`` 近 30 天。 */
  diagnosisOverview: (klass: string, range?: string) =>
    request<DiagnosisOverview>(
      "/api/teacher/diagnosis/overview" + qs({ klass }, { range }),
    ),

  /** 学生个人纵向报告（timeline + 模块掌握度 + 顽固点 + 成长 + 建议）。
   *  student 可接受 canonical 或 raw 名；内部经 identity_map 归并。 */
  diagnosisStudent: (klass: string, student: string, range?: string) =>
    request<DiagnosisStudent>(
      "/api/teacher/diagnosis/student" + qs({ klass }, { student, range }),
    ),

  /** 后进生分层（红 / 黄 / 绿 三档，多信号融合）。 */
  diagnosisLaggards: (klass: string, range?: string) =>
    request<DiagnosisLaggards>(
      "/api/teacher/diagnosis/laggards" + qs({ klass }, { range }),
    ),

  /** 考点 → 能力模块映射维护数据（出现的考点 + 已存在的模块）。 */
  diagnosisKpoints: (klass: string, range?: string) =>
    request<DiagnosisKpoints>(
      "/api/teacher/diagnosis/kpoints" + qs({ klass }, { range }),
    ),

  /** 待确认/合并的姓名（按班分组）。 */
  diagnosisIdentity: () =>
    request<IdentityPending>("/api/teacher/diagnosis/identity"),

  /** 设置一条考点的映射（label × subject → module；standard 课标语义；enabled 是否启用）。
   *  subject 省略/空串 = 通用映射；带科目时只对该科目的题生效（优先于通用）。 */
  diagnosisKpointSet: (label: string, module: string, standard?: string, enabled = 1, subject = "") =>
    post<{ ok: boolean }>("/api/teacher/diagnosis/kpoint", {
      label, module, subject, standard: standard ?? "", enabled,
    }),

  /** 把 (klass, raw_name) 归并到 canonical_name（确认/合并姓名）。 */
  diagnosisIdentityMerge: (klass: string, rawName: string, canonicalName: string) =>
    post<{ ok: boolean }>("/api/teacher/diagnosis/identity_merge", {
      klass, raw_name: rawName, canonical_name: canonicalName,
    }),

  // ---- 5.0.2 概览页「堂课驾驶舱」 ----
  /** 本堂（本轮下发之后）的逐题进度与计数。没下发时按上课时刻切分。 */
  sessionView: (klass?: string) =>
    request<SessionView>("/api/teacher/overview/session" + qs({ klass })),
  /** 最近一堂已归档课的成绩摘要（没有归档过返回 null）。 */
  lessonLast: (klass?: string) =>
    request<LessonLast>("/api/teacher/overview/lesson_last" + qs({ klass })),

  // ---- 5.0.1 授课进度 ----
  teachProgress: (klass: string) =>
    request<TeachProgress | null>("/api/teacher/teach_progress" + qs({ klass })),
  teachProgressAll: () =>
    request<TeachProgress[]>("/api/teacher/teach_progress/all"),
  teachProgressHistory: (klass: string, limit = 30) =>
    request<TeachProgress[]>("/api/teacher/teach_progress/history" + qs({ klass }, { limit: String(limit) })),
  /** 全部班级概览：每班已讲题号（分母由前端按题库算） */
  teachProgressOverview: () =>
    request<{
      items: {
        klass: string;
        qids: number[];
        lastAt: number;
        observed?: number;
        sources?: { auto: number; manual: number; observed: number };
        /** qid(字符串) -> auto / manual / observed；详情页逐题来源用 */
        taught?: Record<string, string>;
      }[];
    }>("/api/teacher/teach_progress/overview"),
  /** 取消某题「已讲」——记错了的兜底 */
  teachProgressCancel: (klass: string, qid: number) =>
    post<{ cancelled: boolean; klass: string; qid: number }>(
      "/api/teacher/teach_progress/cancel", { klass, qid }),
  teachProgressSet: (body: {
    klass: string; qid: number; qids?: number[];
    qtitle?: string; subject?: string; note?: string;
  }) => post<TeachProgress>("/api/teacher/teach_progress", body),

  // ---- 5.0.5 学生名单（花名册） ----
  roster: (klass?: string) =>
    request<RosterData>("/api/teacher/roster" + qs({ klass })),
  rosterStrict: (on: boolean) =>
    post<{ strict: boolean }>("/api/teacher/roster/strict", { on }),
  rosterAdd: (body: { klass: string; student: string; seat?: string }) =>
    post<{ result: string; klass: string; student: string }>("/api/teacher/roster/add", body),
  rosterUpdate: (body: { id: number; klass: string; student: string; seat?: string }) =>
    post<{ klass: string; student: string }>("/api/teacher/roster/update", body),
  rosterDelete: (id: number) =>
    post<{ removed: boolean }>("/api/teacher/roster/delete", { id }),
  rosterImport: (body: { rows: (string | number)[][]; source?: string; batch?: string }) =>
    post<RosterImportResult>("/api/teacher/roster/import", body),
  rosterUndo: (batch: string) =>
    post<{ removed: number }>("/api/teacher/roster/undo", { batch }),
  rosterOrphans: (klass?: string) =>
    request<{ rows: RosterOrphan[] }>("/api/teacher/roster/orphans" + qs({ klass })),
  rosterHistory: (klass?: string) =>
    request<{ rows: RosterHistory[] }>("/api/teacher/roster/history" + qs({ klass })),
  // ---- 5.0.7 座位表（教师指定，落库沿用） ----
  seatPlan: (klass: string) =>
    request<SeatPlan>("/api/teacher/roster/seat_plan" + qs({ klass })),
  seatAction: (body: {
    action: "place" | "set" | "swap" | "clear" | "auto" | "from_online" | "clear_all";
    klass: string; student?: string; seat?: string | number;
    a?: string; b?: string; start?: number;
  }) => post<SeatPlan>("/api/teacher/roster/seat", body),
  rosterParseFile: (name: string, b64: string) =>
    post<{
      rows: string[][];
      skipped: number;
      total: number;
      /** 每张工作表读到多少行（多表花名册一眼看出有没有漏表） */
      sheets: { name: string; rows: number }[];
      /** 被归一的班级单元格数（「八年级(1)班」→ 1） */
      normalized: number;
    }>("/api/teacher/roster/parse-xlsx", { name, b64 }),

  // ---- 5.4.0 本机题库 ----
  /* -------------------------- 5.6.0 新功能 -------------------------- */
  /** 本堂课的任务清单 */
  tasks: (klass?: string) =>
    request<{ items: TeacherTask[] }>("/api/teacher/tasks" + qs({ klass })),

  /** 布置课堂任务（目标由内核判定，奖励直接进学生钱包） */
  taskCreate: (body: TeacherTaskCreateBody) =>
    post<{ taskId: string }>("/api/teacher/tasks", body),

  /** 任务完成明细（每人一条） */
  taskProgress: (klass?: string) =>
    request<{ items: TeacherTaskProgress[] }>(
      "/api/teacher/tasks/progress" + qs({ klass }),
    ),

  /** 提前结束本班任务 */
  taskEnd: (klass: string) =>
    post<{ ended: string[] }>("/api/teacher/tasks/end", { klass }),

  /** 碎片商店（含下架项） */
  shop: () => request<{ items: TeacherShopItem[] }>("/api/teacher/shop"),

  /** 整表保存商品（价格护栏在内核） */
  shopSet: (items: TeacherShopItem[]) =>
    post<{ items: TeacherShopItem[] }>("/api/teacher/shop", { items }),

  /** 羁绊规则 */
  bonds: () => request<{ items: TeacherBondRule[] }>("/api/teacher/bonds"),

  /** 整表保存羁绊规则 */
  bondSet: (rules: TeacherBondRule[]) =>
    post<{ items: TeacherBondRule[] }>("/api/teacher/bonds", { rules }),

  /** 运行诊断：成绩库写锁 / TCP 服务存活（内容服务与集中判分已下线） */
  diag: () => request<DiagInfo>("/api/teacher/diag"),
  /** 重新读取本机题库（替换题库文件后用，不用重启软件） */
  bankReload: () =>
    post<{ status: string; message: string; total: number; load_ms: number; at: string }>(
      "/api/bank/reload",
      {},
    ),

  /* ---------------- 6.4.2 程序更新（设置 → 内容与更新 → 程序更新） ----------------
   * ★ 装包逻辑全在内核 core/update.py：这里只发路径，不自己解压、不自己算哈希。
   *   界面上点的和命令行敲的必须是同一条路径，否则迟早有一边出问题。 */
  updateStatus: () => request<UpdateStatus>("/api/system/update/status"),
  /** 只校验一个包（不落盘）：选完包先过这一关，绿了才给"安装" */
  updateInspect: (path: string) => post<UpdateInspect>("/api/system/update/inspect", { path }),
  updateApply: (path: string) => post<UpdateApplied>("/api/system/update/apply", { path }),
  /** 回内置内核 / 撤外置界面（what=all 两个都撤） */
  updateReset: (what: "kernel" | "web" | "all") =>
    post<{ what: string; done: string[]; need_restart: boolean; status: UpdateStatus }>(
      "/api/system/update/reset",
      { what },
    ),
};

/** 6.4.2 程序更新：当前版本与目录 */
export type UpdateStatus = {
  entry: string;
  /** 安装包自带那份内核的版本（壳把自己的版本号传进来） */
  bundled: string;
  /** 已装进更新目录、下次启动会用的版本 */
  external: string;
  /** 正在跑的内核版本 */
  running: string;
  /** 已装外置但还没重启 → true */
  pending: boolean;
  /** 界面是不是外置的（kernel\web 存在） */
  web: boolean;
  kernel_dir: string;
  web_dir: string;
  /** 老师把 .xkupd 丢这里就是"发布"，学生端会来取 */
  update_dir: string;
  at: string;
  source: string;
  sync: { phase?: string; message?: string; remote?: string; local?: string; applied?: string };
};

/** 6.4.2 选包后的预检结果 */
export type UpdateInspect = {
  ok: boolean;
  file: string;
  name: string;
  size: number;
  version: string;
  api_version: string;
  min_shell: string;
  created_at: string;
  entries: string[];
  entry: string;
  entry_kernel: string;
  files: number;
  web: boolean;
  web_files: number;
  rules: string;
  running: string;
  external: string;
  /** 包比当前跑的还老（装下去等于降级） */
  upgrade: boolean;
  message: string;
};

/** 6.4.2 装包结果 */
export type UpdateApplied = {
  ok: boolean;
  version: string;
  entry: string;
  kernel_dir: string;
  web: boolean;
  web_files: number;
  rules: string;
  meta: string;
  pruned: string[];
  need_restart: boolean;
  status: UpdateStatus;
};

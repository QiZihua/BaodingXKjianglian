/* ------------------------------------------------------------------
   内核 API 客户端

   · 开发态：vite 代理 /api → 127.0.0.1:8787（见 vite.config.ts）
   · Tauri 态：启动时注入 window.__XK__ = { baseUrl, token }
   · 统一解包 { ok, data, error }，错误抛 ApiError，页面只处理 code/message
   ------------------------------------------------------------------ */

import type { TeachProgress, RosterCheck } from "./apiTeacher";
import type * as Contract from "./apiContract";

export type XK = { baseUrl?: string; token?: string; entry?: "student" | "teach" | "teacher" };

declare global {
  interface Window {
    __XK__?: XK;
    /** 讲题窗口标记（壳用 initialization_script 打上）。
     *  教师端里的第二个原生窗口 —— 与主窗口共用内核，但用讲题的数据目录。 */
    __XK_TEACH__?: boolean;
  }
}

export type EntryKind = "student" | "teach" | "teacher" | "offline";

/** 是否跑在 Tauri 壳里（浏览器直连开发态为 false） */
export const isTauri =
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

/* ------------------------------------------------------------------
   启动配置的「刷新后记忆」

   壳只在启动后的 6 秒里反复 eval 注入 window.__XK__（src-tauri/src/lib.rs
   的 inject_loop）。WebView 一旦整页重新加载（F5 / 右键刷新 / 崩溃恢复），
   这份注入就没了 —— 旧版前端等 2.5 秒后按 "student" 兜底，教师机就变成
   学生端做题界面，启动动画还会重播一遍。

   把入口与内核地址/令牌存进 sessionStorage：页面加载时先恢复，
   之后每次拿到完整配置再存一份。sessionStorage 按窗口隔离，
   浮窗 / 消息窗 / 讲题窗各有自己的标记，不会互相串。
   ------------------------------------------------------------------ */
const BOOT_KEY = "xk.boot.v1";

function saveBoot(c: XK | undefined): void {
  if (!c || typeof window === "undefined") return;
  try {
    sessionStorage.setItem(
      BOOT_KEY,
      JSON.stringify({ entry: c.entry, baseUrl: c.baseUrl, token: c.token }),
    );
  } catch {
    /* 存储被禁用时退回原来的注入逻辑，不影响主流程 */
  }
}

function restoreBoot(): void {
  if (typeof window === "undefined") return;
  try {
    const cur = window.__XK__;
    if (cur?.entry || cur?.baseUrl) {
      saveBoot(cur);
      return;
    }
    const raw = sessionStorage.getItem(BOOT_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw) as XK;
    if (saved && (saved.entry || saved.baseUrl)) {
      window.__XK__ = { ...(cur ?? {}), ...saved };
    }
  } catch {
    /* 坏数据当作没有，继续等壳注入 */
  }
}

restoreBoot();

let cfg: XK | undefined = typeof window !== "undefined" ? window.__XK__ : undefined;

/**
 * 等壳把 baseUrl/token 注入进来。
 *
 * 时序：Tauri 先建窗口（页面开始加载），再拉起 sidecar，拿到端口后 eval 注入。
 * 所以前端首次请求时 __XK__ 可能还没到 —— 这里最多等 16 秒（sidecar 冷启动
 * 实测 1~3 秒），超时后按"内核未连接"处理，界面显示演示数据而不是白屏。
 */
async function ensureCfg(): Promise<XK | undefined> {
  if (!isTauri) return cfg;
  // ★ 2026-12-10：每次都跟壳的最新注入对一次。
  //   看门狗重启内核后端口会变（bind 0 由系统分配），若一直用缓存的旧
  //   baseUrl，界面会永远"内核未连接"——老师以为软件坏了，其实新内核好好的。
  const live = typeof window !== "undefined" ? window.__XK__ : undefined;
  if (live?.baseUrl) {
    if (!cfg || cfg.baseUrl !== live.baseUrl || cfg.token !== live.token) {
      cfg = live;
      saveBoot(cfg);      // 完整配置（含 token）落一份，刷新页面后能直接连回内核
    }
    return cfg;
  }
  if (cfg?.baseUrl) return cfg;
  for (let i = 0; i < 200; i++) {
    const c = window.__XK__;
    if (c?.baseUrl) {
      cfg = c;
      saveBoot(cfg);
      return cfg;
    }
    await new Promise((r) => setTimeout(r, 80));
  }
  return cfg;
}

/**
 * 等内核换新的地址（看门狗重启后的常见情形）：最多等 ms 毫秒。
 * 返回新配置；超时返回 null。
 */
async function waitKernelSwap(old: XK | undefined, ms = 4000): Promise<XK | null> {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    const live = typeof window !== "undefined" ? window.__XK__ : undefined;
    if (live?.baseUrl && live.baseUrl !== old?.baseUrl) {
      cfg = live;
      saveBoot(cfg);
      return live;
    }
    await new Promise((r) => setTimeout(r, 120));
  }
  return null;
}

/** 当前入口（壳注入；浏览器里默认 student） */
export function entryKind(): EntryKind {
  return ((typeof window !== "undefined" && window.__XK__?.entry) ||
    "student") as EntryKind;
}

export class ApiError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

/** 请求的数据用途：带 "teach" 的请求由内核路由到讲题数据目录（见 core/app.py 的 _purpose 中间件） */
export type Purpose = "teach";

export async function post<T>(path: string, body: unknown, purpose?: Purpose): Promise<T> {
  return request<T>(path, { method: "POST", body: JSON.stringify(body) }, purpose);
}

/**
 * 等一个后台任务跑完（发卷 / 判分都是任务化的，E02/E03）。
 *
 * 进度有两路：
 *  · **WS 事件**（`{"type":"task"}`）—— 内核推过来就更新，不用轮询；
 *  · **轮询兜底**（每 260ms 查一次 /api/tasks/{id}）—— WS 没连上时靠它。
 * 两条都在，谁先到用谁。
 *
 * @param onStage 阶段变化回调（给界面显示"正在发卷 / 正在判分"）。
 */
export async function awaitTask(
  t: TaskInfo,
  onStage?: (stage: string) => void,
  timeoutMs = 120000,
): Promise<TaskInfo> {
  let cur = t;
  const t0 = Date.now();
  onStage?.(cur.stage || "");
  while (cur.state !== "done" && cur.state !== "failed") {
    if (Date.now() - t0 > timeoutMs) {
      throw new ApiError("TIMEOUT", "任务超时，请检查文档是否被占用");
    }
    await new Promise((r) => setTimeout(r, 260));
    cur = await request<TaskInfo>(`/api/tasks/${cur.id}`);
    onStage?.(cur.stage || "");
  }
  if (cur.state === "failed") {
    throw new ApiError(cur.errorCode || "TASK_FAILED", cur.error || "任务失败");
  }
  return cur;
}

export async function request<T>(
  path: string,
  init?: RequestInit,
  purpose?: Purpose,
): Promise<T> {
  const c = await ensureCfg();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (c?.token) headers["X-KX-Token"] = c.token;
  /* ★ 讲题窗口的数据用途（4.0 教师端合并讲题后）：
       教师端同一进程里有主窗口（看成绩）与讲题窗口（做练习），
       两者的答题工作区/练习盘/成绩库必须分开。
       讲题窗口的请求带这个头 → 内核按它选目录。

     ★ 4.2.2 起有**两个**讲题入口，殊途同归都带这个头：
       · 独立讲题窗口（弹出）：壳注入 window.__XK_TEACH__ → 全窗口生效；
       · 教师端主窗口里的「讲题」页：**不能**设那个全局标记 —— 主窗口里
         还有教师数据的 5 秒轮询在并发跑，全局标记会把全班成绩也路由到
         讲题数据目录。所以走 purpose 参数，**按请求**生效：只有讲题页
         自己发出的请求才带（teachApi，见文件末尾）。 */
  if (
    purpose === "teach" ||
    (typeof window !== "undefined" && window.__XK_TEACH__)
  ) {
    headers["X-KX-Purpose"] = "teach";
  }

  let res: Response;
  try {
    res = await fetch((c?.baseUrl ?? "") + path, { ...init, headers });
  } catch {
    // ★ 2026-12-10：内核刚被看门狗换掉（端口变了）时，先等新地址再试一次。
    //   只对 GET 重试 —— POST 可能已经在旧内核上执行过，重发有副作用
    //   （下发/下课/清空这类动作绝不能"自动来两遍"）。
    const next = await waitKernelSwap(c, 4000);
    const method = (init?.method ?? "GET").toUpperCase();
    if (next && method === "GET") {
      const headers2 = { ...headers };
      if (next.token) headers2["X-KX-Token"] = next.token;
      try {
        res = await fetch((next.baseUrl ?? "") + path, { ...init, headers: headers2 });
      } catch {
        throw new ApiError("OFFLINE", "内核未连接：内核正在重启，请稍候几秒再试。");
      }
    } else {
      throw new ApiError("OFFLINE", "内核未连接：请确认程序已启动；若顶栏显示内核在运行，说明这条请求被内核中途断开了，请用「导出诊断日志」反馈。");
    }
  }

  let body: any = null;
  try {
    body = await res.json();
  } catch {
    throw new ApiError("BAD_RESPONSE", `内核返回了无法解析的内容（HTTP ${res.status}）`);
  }
  if (body && body.ok === false) {
    throw new ApiError(body.error?.code ?? "UNKNOWN", body.error?.message ?? "请求失败");
  }
  // ★ 7.2.0：内核能回话但报了错，就把后端的 detail 原样透出来。
  //   以前这里只说"请求失败（HTTP 500）"，老师看到的是"内核未启动"这类
  //   网络层文案，把"名单导入炸 ImportError"误判成"内核没起来"，
  //   白白多排查半天。现在 500 会明确写成「内核报错（HTTP 500）：…」。
  if (!res.ok) {
    const detail = typeof body?.detail === "string" ? body.detail
      : (body?.error?.message ?? "");
    throw new ApiError(
      `HTTP_${res.status}`,
      `内核报错（HTTP ${res.status}）${detail ? "：" + detail : ""}`,
    );
  }
  return body.data as T;
}

/* ----------------------------- 类型（与 core/schemas.py 对应） ----------------------------- */

export type BankStats = {
  word: number; excel: number; ppt: number; win: number;
  net: number; single: number; judge: number;
};

export type BankInfo = {
  loaded: boolean;
  status: "ok" | "empty" | "error";
  name: string;
  path: string;
  total: number;
  stats: BankStats;
  load_ms: number;
  /** 加载失败的原因（题库未加载时给界面做悬停说明） */
  message?: string;
};

export type Health = {
  app: string;
  api_version: string;
  kernel_version: string;
  mode: "student" | "teach" | "teacher";
  pid: number;
  started_at: string;
  bank: BankInfo;
  drive: { mounted: boolean; letter: string; path: string };
};

export type QuestionBrief = {
  id: number;
  code: string;
  type: string;
  kind: string;
  title: string;
  pnt: number;
  is_choice: boolean;
  /** 最高得分率 0~1；null = 没做过（3.x 题库树右列那个百分比） */
  best?: number | null;
};

export type SubjectGroup = {
  key: string;
  name: string;
  count: number;
  questions: QuestionBrief[];
};

/** 老师下发的题（3.x 的 assign） */
export type AssignState = Contract.AssignStateData & {
  /** 下发的题号；空数组 = 没有下发 */
  ids: number[];
  /** 这位同学已经做对几道 */
  done: number;
  /** 一共下发了几道 */
  total: number;
  ts: number;
};

export type BankTree = {
  bank_name: string;
  total: number;
  groups: SubjectGroup[];
};

export type QuestionDetail = QuestionBrief & {
  stem: string;
  /** 题型细分：single / judge（is_choice 为 true 时有效） */
  qtype: string;
  /** [[代号, 文本], …]；判断题由内核补成 [["YES","正确"],["NO","错误"]] */
  options: [string, string][];
  steps: { desc: string; pnt: number; done?: boolean | null }[];
  /** 操作路径提示卡（选择/判断题为空）；与后端 hints.json 对齐 */
  hints: HintItem[];
  asset_dir: string | null;
  target: string | null;
};

/** 一条操作路径提示（得分点名称 + 分值 + 菜单路径 + 题面原句） */
export type HintItem = {
  target: string;
  pnt: number;
  path_hint: string;
  /** 这句要求对应的题面原句（同名评分点靠它区分"做的是哪一件事"；可空） */
  sub?: string;
  /** 对应的评分规则主键（7.1.0 起贯穿 判分明细/错题/学情/提示；负数=程序补的规则） */
  rid?: number;
  /** 评分算子号（跨题同类考点按它聚合） */
  prop?: string;
};

/* ----------------------------- 端点 ----------------------------- */

export const api = {
  health: () => request<Health>("/health"),
  bankTree: () => request<BankTree>("/api/bank/tree"),
  question: (id: number) => request<QuestionDetail>(`/api/bank/question/${id}`),

  // ---- 发卷 / 判分 ----
  /** 发卷 + 打开素材：内核已任务化，这里等它跑完再返回（E02）。 */
  openExam: async (qid: number) => {
    const t = await post<TaskInfo>("/api/exam/open", { qid });
    const done = await awaitTask(t);
    return done.result as OpenResult;
  },
  resetExam: (qid: number) => post<ResetResult>("/api/exam/reset", { qid }),
  // 选择题/判断题要带选项代号（A/B/C/D 或 YES/NO）；实操题不传。
  // usedHint：本题是否打开过提示卡（用过则不触发彩蛋、教师端不给星）。
  gradeExam: (qid: number, answer?: string, usedHint?: boolean) =>
    post<TaskInfo>("/api/exam/grade", { qid, answer, used_hint: !!usedHint }),
  task: (id: string) => request<TaskInfo>(`/api/tasks/${id}`),
  records: (limit = 8) => request<Records>("/api/records?limit=" + limit),
  /** 7.0 离线版「错题本」：历史最高得分率 < 100% 的题（做到满分就自动离开）。 */
  wrongBook: (limit = 200) => request<WrongBook>("/api/records/wrong?limit=" + limit),
  /** 离线版「导出本机成绩」：返回成绩包 JSON（与教师端导入接口互认）。
   *  7.0.3 起可带范围（scope/from/to/subject），不带就是全部。 */
  exportRecords: (body?: ExportScope) =>
    post<ExportPack>("/api/exam/export", body ?? {}),
  /** 导出前预览：本机共几条、当前范围筛出几条、学科可选项。 */
  exportPreview: (body?: ExportScope) =>
    post<ExportPreview>("/api/exam/export/preview", body ?? {}),
  /** 5.0.1 授课进度 */
  teachProgress: (klass: string) => request<TeachProgress | null>(
    "/api/teacher/teach_progress?klass=" + encodeURIComponent(klass)),
  teachProgressSet: (body: { klass: string; qid: number; qids?: number[];
    qtitle?: string; subject?: string; note?: string }) =>
    post<TeachProgress>("/api/teacher/teach_progress", body),

  // ---- 身份 / 求指教 / 关于（3.x 的设置与教室呼叫）----
  profile: () => request<Profile>("/api/profile"),
  /** host 传 null = 不改；enabled 传 null = 不改 */
  saveProfile: (
    klass: string,
    student: string,
    extra?: { host?: string | null; port?: number | null; enabled?: boolean | null },
  ) =>
    post<ProfileSave>("/api/profile", {
      klass,
      student,
      host: extra?.host ?? null,
      port: extra?.port ?? null,
      enabled: extra?.enabled ?? null,
    }),
  /** 登记弹窗的边填边验：只查名单，不保存 */
  checkProfile: (klass: string, student: string) =>
    post<RosterCheck>("/api/profile/check", { klass, student }),
  helpState: () => request<HelpState>("/api/help"),

  /** 小组竞赛面板（老师开开关后才 on=true，关着时右栏整块收起） */
  race: () => request<{ race: RacePanel; points?: number }>("/api/race"),

  // ---- 下发题目（3.x 的「下发本题给全班」，4.0 之前断着）----
  /** 老师当前下发的题；ids 为空 = 没有下发 */
  assign: () => request<AssignState>("/api/assign"),
  /** 下发这几道题给全班（讲题端 / 教师端） */
  setAssign: (ids: number[], klass = "", duration?: number | null) =>
    post<{
      ids: number[]; message: string; duration_sec: number;
      deadline_ts: number; auto_sec: number; assign_ts: number; server_now: number;
    }>("/api/assign/set", {
      ids, klass,
      ...(duration === undefined ? {} : { duration }),
    }),
  /** ★ 5.7.0：下发时顺手配的「达标奖励」——任务绑定当前下发批次。
      ★ 5.8.7：只发星；`qids` 让任务行自带批次快照，结算不再依赖 assign 现状。 */
  taskCreate: (body: {
    klass?: string; template: string; name: string; target: number;
    reward_points?: number; reward_shards?: number; reward_eggs?: number;
    audience?: string; assign_ts?: number;
    qids?: number[]; base_id?: number; deadline_ts?: number;
  }) => post<{ taskId: string }>("/api/teacher/tasks", body),
  /** 结束下发（学生端恢复普通题目列表） */
  clearAssign: () => post<{ message: string }>("/api/assign/clear", {}),
  requestHelp: (on: boolean, qid?: number, text?: string) =>
    post<HelpState>("/api/help", { on, qid, text }),
  about: () => request<AboutInfo>("/api/about"),

  // ---- 教室呼叫（老师点名 / 指导 / 回复）----
  calls: () => request<CallList>("/api/calls"),
  /** 回执：done=false = 知道了，done=true = 我已完成 */
  ackCall: (id: number, done: boolean) =>
    post<CallAckResult>("/api/calls/ack", { id, done }),
};

/* ★ 4.2.2 讲题页客户端（教师端主窗口里的「讲题」页用）。
   与 api 完全同构，但**每个请求**都带 X-KX-Purpose: teach —— 数据落到
   讲题目录（练习盘 / 答题工作区 / 成绩库），绝不污染教师端的班级数据。
   为什么不复用 window.__XK_TEACH__ 全局标记：主窗口里教师数据的 5 秒
   轮询在并发跑，全局标记会把它们也路由过去（见 request 里的说明）。
   任务轮询（awaitTask 的 /api/tasks/{id}）读的是全局任务表，不需要头。 */
const teachReq = <T>(path: string, init?: RequestInit) =>
  request<T>(path, init, "teach");
const teachPost = <T>(path: string, body: unknown) =>
  post<T>(path, body, "teach");

export const teachApi: typeof api = {
  health: () => teachReq<Health>("/health"),
  bankTree: () => teachReq<BankTree>("/api/bank/tree"),
  question: (id: number) => teachReq<QuestionDetail>(`/api/bank/question/${id}`),

  openExam: async (qid: number) => {
    const t = await teachPost<TaskInfo>("/api/exam/open", { qid });
    const done = await awaitTask(t);
    return done.result as OpenResult;
  },
  resetExam: (qid: number) => teachPost<ResetResult>("/api/exam/reset", { qid }),
  gradeExam: (qid: number, answer?: string, usedHint?: boolean) =>
    teachPost<TaskInfo>("/api/exam/grade", { qid, answer, used_hint: !!usedHint }),
  task: (id: string) => teachReq<TaskInfo>(`/api/tasks/${id}`),
  records: (limit = 8) => teachReq<Records>("/api/records?limit=" + limit),
  // 只为满足 typeof api 的类型契约；讲题端不显示错题本。
  wrongBook: (limit = 200) => teachReq<WrongBook>("/api/records/wrong?limit=" + limit),
  // 只为满足 typeof api 的类型契约；讲题端不会调用导出。
  exportRecords: (body?: ExportScope) =>
    teachPost<ExportPack>("/api/exam/export", body ?? {}),
  exportPreview: (body?: ExportScope) =>
    teachPost<ExportPreview>("/api/exam/export/preview", body ?? {}),
  teachProgress: (klass: string) => teachReq<TeachProgress | null>(
    "/api/teacher/teach_progress?klass=" + encodeURIComponent(klass)),
  teachProgressSet: (body: { klass: string; qid: number; qids?: number[];
    qtitle?: string; subject?: string; note?: string }) =>
    teachPost<TeachProgress>("/api/teacher/teach_progress", body),

  profile: () => teachReq<Profile>("/api/profile"),
  checkProfile: (klass: string, student: string) =>
    teachPost<RosterCheck>("/api/profile/check", { klass, student }),
  saveProfile: (
    klass: string,
    student: string,
    extra?: { host?: string | null; port?: number | null; enabled?: boolean | null },
  ) =>
    teachPost<ProfileSave>("/api/profile", {
      klass,
      student,
      host: extra?.host ?? null,
      port: extra?.port ?? null,
      enabled: extra?.enabled ?? null,
    }),
  helpState: () => teachReq<HelpState>("/api/help"),

  race: () => teachReq<{ race: RacePanel; points?: number }>("/api/race"),

  assign: () => teachReq<AssignState>("/api/assign"),
  setAssign: (ids: number[], klass = "", duration?: number | null) =>
    teachPost<{
      ids: number[]; message: string; duration_sec: number;
      deadline_ts: number; auto_sec: number; assign_ts: number; server_now: number;
    }>("/api/assign/set", {
      ids, klass,
      ...(duration === undefined ? {} : { duration }),
    }),
  /** ★ 5.7.0：下发时顺手配的「达标奖励」——任务绑定当前下发批次。 */
  taskCreate: (body: {
    klass?: string; template: string; name: string; target: number;
    reward_points?: number; reward_shards?: number; reward_eggs?: number;
    audience?: string; assign_ts?: number;
  }) => teachPost<{ taskId: string }>("/api/teacher/tasks", body),
  clearAssign: () => teachPost<{ message: string }>("/api/assign/clear", {}),
  requestHelp: (on: boolean, qid?: number, text?: string) =>
    teachPost<HelpState>("/api/help", { on, qid, text }),
  about: () => teachReq<AboutInfo>("/api/about"),

  calls: () => teachReq<CallList>("/api/calls"),
  ackCall: (id: number, done: boolean) =>
    teachPost<CallAckResult>("/api/calls/ack", { id, done }),
};

/* ----------------------------- 判分相关类型 ----------------------------- */

export type OpenResult = {
  qid: number;
  opened: boolean;
  message: string;
  target: string | null;
  examDir: string;
};

export type ResetResult = { qid: number; cleared: number; message: string };

export type GradeCheck = Contract.GradeCheckData & {
  ok: boolean;
  op: string;
  label: string;
  expect: string;
  actual: string;
  pnt: number;
  /** 题面第几小题（1 基）；识别不出小题时为 null */
  sub: number | null;
  /** 备选（OR）组编号：同组只算一个 */
  group: number;
  subText: string;
};

export type GradeStep = Contract.GradeStepData & {
  desc: string;
  score: number;
  got: number;
  sub: number | null;
  subText: string;
  checks: GradeCheck[];
};

export type ChoiceResult = {
  /** 学生选的代号 */
  selected: string;
  /** 正确代号（判分后才下发） */
  answer: string;
  selectedText: string;
  answerText: string;
  right: boolean;
};

export type GradeReport = Contract.GradeReportData & {
  qid: number;
  subject: string;
  total: number;
  got: number;
  percent: number;
  error: string;
  unimplemented: { op: string; count: number }[];
  steps: GradeStep[];
  /** 用时结果（结构化）：egg 满分且够快 / full 满分超时 / normal 没满分 */
  result?: {
    title: string;
    text: string;
    kind?: "egg" | "full" | "normal";
  } | null;
};

export type TaskInfo = {
  id: string;
  kind: string;
  state: "queued" | "running" | "done" | "failed";
  stage: string;
  error: string;
  errorCode: string;
  /** 任务结果：判分是 GradeReport，发卷是 OpenResult —— 通用成 unknown */
  result: unknown;
  elapsedMs: number;
};

export type RecordItem = {
  qid: number;
  subject: string;
  score: number;
  total: number;
  ts: number;
};

export type Records = {
  count: number;
  items: RecordItem[];
  best: Record<string, number>;
};

/** 错题本一行（7.0 离线版）：score/total 是最近一次，best 是历史最高得分率（整数 %） */
export type WrongItem = {
  qid: number;
  subject: string;
  tries: number;
  best: number;
  score: number;
  total: number;
  ts: number;
};

export type WrongBook = { count: number; items: WrongItem[] };

/* --------------------------- 离线版导出成绩（7.0.3） --------------------------- */

/** 导出范围：全部 / 今天 / 最近 7 天 / 自定义日期（只填一端就放开另一端）。
 *  subject 用题库的 type（word/excel/ppt/net…），空或 "all" 表示不分学科。 */
export type ExportScope = {
  scope?: "all" | "today" | "7d" | "custom";
  /** YYYY-MM-DD（★ 与内核字段同名 snake_case：pydantic 会忽略驼峰字段，
   *  写成 dateFrom 会让自定义区间静默失效） */
  date_from?: string;
  date_to?: string;
  subject?: string;
};

/** 导出前的计数预览（面板上直接显示「筛出 N 条 / 本机共 M 条」） */
export type ExportPreview = {
  total: number;
  selected: number;
  todayCount: number;
  subjects: { key: string; count: number }[];
  firstTs: number | null;
  lastTs: number | null;
};

/** 成绩包（与教师端 POST /api/teacher/import 互认） */
export type ExportPack = {
  version: number;
  exported_at?: number;
  scope?: { kind: string; label: string; from: string; to: string; subject: string };
  records: { qid: number; subject: string; score: number; total: number;
    detail: unknown; ts: number }[];
};

/* ----------------------------- 身份 / 求指教 / 关于 ----------------------------- */

/** 当前登记的「班级 + 姓名」（3.x 存在 monitor.json 里） */
export type Profile = {
  klass: string;
  student: string;
  /** 两项都填了才算登记过 */
  hasIdentity: boolean;
  /** 是否向教师端上报 */
  enabled: boolean;
  /** 教师机连接状态文案（3.x reporter.status_text 口径） */
  teacherStatus: string;
  teacherConnected: boolean;
  /** 手填的教师机 IP（空 = 自动发现） */
  host: string;
  /** 教师机端口 */
  port: number;
};

export type ProfileSave = {
  klass: string;
  student: string;
  /** 是否换人（换人会清掉上一位的成绩记录） */
  changed: boolean;
  cleared: number;
  message: string;
};

/** 小组竞赛面板（学生端右栏）—— 由教师端在轮询应答里带回来 */
export type RacePanel = {
  on: boolean;
  group?: {
    name: string;
    index: number;
    size: number;
    rate: number | null;
    /** 综合名次（正确率 50% + 课堂表现 50%） */
    rank: number;
    total: number;
    /** 正确率名次 / 课堂表现名次 */
    rankRate?: number;
    rankPerf?: number;
    /** 课堂表现：扣分合计、10 分制、百分制 */
    deduct?: number;
    score10?: number;
    perf?: number;
    composite?: number;
    /** 本组扣分明细（谁、为什么、扣几分） */
    deductions?: { seat: string; student: string; reason: string; delta: number; ts: number }[];
    wrongs?: { qid: number; student: string; lost: number; text: string }[];
    more?: number;
  } | null;
  wrongs?: { qid: number; student: string; lost: number; text: string }[];
  more?: number;
};

/** 求指教状态：按钮显示「求指教」/「已求助（点击取消）」/「禁止请教」 */
export type HelpState = {
  on: boolean;
  ban: boolean;
  status: string;
  connected: boolean;
  message: string;
  /** 成绩待补发条数（0 = 全部已送达教师端） */
  pending?: number;
  /** 最近一次成绩确认送达 / 发送失败的时间戳（秒） */
  last_ok?: number;
  last_fail?: number;
};

/** 「关于」窗口的内容（内核 /api/about 下发，前端不复制文案） */
export type AboutInfo = {
  app: string;
  version: string;
  kernel_version: string;
  api_version: string;
  contact: string;
  office: string;
  disclaimer: string;
  usage: string;
  features: string;
  thanks: string;
  changes: string;
  bank_name: string;
  bank_total: number;
  /** 本机这份题库的版本名（12-17 17:03）；空 = 还没同步过 */
  content_label?: string;
};

/* ----------------------------- 教室呼叫 ----------------------------- */

/** 一条老师发来的呼叫 / 通知（与 3.x callwin 的卡片一一对应） */
export type CallItem = {
  id: number;
  /** ask 点名 / note 指导 / reply 回复 / help 求助已登记 */
  kind: string;
  text: string;
  qid: string;
  ts: number;
  /** 学生已回执 */
  acked: boolean;
  /** 学生点了「我已完成」 */
  done: boolean;
};

export type CallList = {
  items: CallItem[];
  /** 老师「结束呼叫」的次数；变了就清空并关窗 */
  closeSeq: number;
  /** 还没回执的条数 */
  pending: number;
};

export type CallAckResult = {
  id: number;
  done: boolean;
  /** 回执是否已发到教师端 */
  sent: boolean;
  /** 没发出去，已存待发队列等补发 */
  queued: boolean;
  message: string;
};

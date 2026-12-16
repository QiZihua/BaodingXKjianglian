import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { TeachProgress } from "@/lib/apiTeacher";
import { Badge, Button, Card, PointsBadge } from "@/components/ui/kit";
import AboutDialog from "@/components/AboutDialog";
import ConfirmDialog from "@/components/ConfirmDialog";
import Modal from "@/components/Modal";
import HelpDialog from "@/components/HelpDialog";
import IdentityDialog from "@/components/IdentityDialog";
import ReportDialog from "@/components/ReportDialog";
import CelebrationOverlay, { type EggStar } from "@/components/CelebrationOverlay";
import TaskSettleOverlay from "@/components/TaskSettleOverlay";
import type { TaskSettleItem } from "@/lib/apiPets";
import Empty from "@/components/ui/Empty";
import { Drawer, useToast } from "@/components/ui/feedback";
import GroupRaceRail from "@/components/GroupRaceRail";
import TeacherLinkDialog from "@/components/TeacherLinkDialog";
import PetDialog from "@/components/PetDialog";
import PetMini from "@/components/PetMini";
import { petApi } from "@/lib/apiPets";
import { CheckIcon, CrossIcon } from "@/components/icons";
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";
import {
  api,
  ApiError,
  type AboutInfo,
  type GradeReport,
  type HelpState,
  type Profile,
  type QuestionBrief,
  type QuestionDetail,
  type SubjectGroup,
  type RacePanel,
  type Records,
} from "@/lib/api";
import { invoke, isShell, isTeachWindow, type FloatQuestion } from "@/lib/tauri";
import { awaitTask, teachApi } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { fmtClock } from "@/components/Countdown";
import CountdownFloat from "@/components/CountdownFloat";
import type { AssignState } from "@/lib/api";
import { useLiveEvents } from "@/lib/live";
import { MOCK_REPORT, mockQuestion } from "@/lib/mock";
import { useKernel } from "@/lib/useKernel";


/* 评审钩子 ?egg=mock：满分且够快的演示报告，用来单独复拍彩蛋庆祝层。
   与 ?report=mock（明细抽屉版式）互不干扰。 */
const EGG_DEMO_REPORT: GradeReport = {
  ...MOCK_REPORT,
  got: 10,
  total: 10,
  percent: 100,
  timeText: "1 分 48 秒",
  result: {
    title: "精准且优雅",
    text: "愿此行，终抵群星，用时 1 分 48 秒",
    kind: "egg",
  },
};

/* 学生端主界面 · 1024×768 基准（机房最小分辨率）
   Phase 2：题库树 / 题面卡已接内核真实数据；打开、评分等动作仍是 Phase 3 */

function fmtTs(ts: number): string {
  const d = new Date(ts * 1000);
  const now = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return d.toDateString() === now.toDateString()
    ? `今天 ${hh}:${mm}`
    : `${d.getMonth() + 1}-${d.getDate()} ${hh}:${mm}`;
}

/* 5.6.0：学科色收敛到 tokens.css 的 --color-subj-*（唯一真源，明暗各一套），
   不再与 HelpDialog 各写一份 hex。用 var() 引用，深浅主题自动跟随。 */
const SUBJ_COLOR: Record<string, { main: string; soft: string }> = {
  word: { main: "var(--color-subj-word)", soft: "var(--color-subj-word-soft)" },
  excel: { main: "var(--color-subj-excel)", soft: "var(--color-subj-excel-soft)" },
  ppt: { main: "var(--color-subj-ppt)", soft: "var(--color-subj-ppt-soft)" },
  win: { main: "var(--color-subj-win)", soft: "var(--color-subj-win-soft)" },
  net: { main: "var(--color-subj-net)", soft: "var(--color-subj-net-soft)" },
  single: { main: "var(--color-subj-single)", soft: "var(--color-subj-single-soft)" },
  judge: { main: "var(--color-subj-judge)", soft: "var(--color-subj-judge-soft)" },
};

/**
 * @param mode "student" = 学生端；"teach" = 教师端讲题窗口。
 *   讲题**不是另一套界面**（矩阵 B02），只是同一套组件换几处呈现：
 *   不登记身份、不求指教、不显示联网状态。
 */
export default function StudentMain({ mode = "student", offline = false, progressKlass = "", progressQid = 0 }: { mode?: "student" | "teach"; offline?: boolean; progressKlass?: string; progressQid?: number }) {
  /* ★ 2026-11-13 离线版：壳注入 entry="offline" 或浏览器 ?offline=1 时，
     裁掉教师机/局域网相关功能，但**保留本机内核链路**（127.0.0.1 的
     /api/* 与 WS）——那是选题、发卷、判分、成绩库的生命线。 */
  const isOffline = offline
    || (typeof window !== "undefined" && (window as any).__XK__?.entry === "offline")
    || (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("offline") === "1");
  // ★ 讲题界面有三种来源（4.2.2 起前两种并列）：
  //   ① 独立讲题端（mode="teach"）—— 保留，但默认不装了；
  //   ② **教师端里的讲题窗口**（壳开的第二个原生窗口）；
  //   ③ **教师端主窗口里的「讲题」页**（mode="teach" 由 TeacherMain 传入）——
  //      与 ② 同一个内核、同一个数据源，只是长在主窗口里，顶栏的下发胶囊
  //      天然可见。判定必须在 useKernel 之前：讲题用途决定题库树读哪个目录。
  const isTeach = mode === "teach" || isTeachWindow();
  const kernel = useKernel(isTeach);
  const { health, tree, live, loading, error } = kernel;
  /* ★ 讲题形态下所有请求走 teachApi（每个请求带 X-KX-Purpose: teach，
     内核路由到讲题数据目录）。学生形态照旧走 api。
     不能设 window.__XK_TEACH__ 全局标记 —— 主窗口里教师数据轮询在并发。 */
  const A = isTeach ? teachApi : api;

  const [term, setTerm] = useState("");
  const [openKeys, setOpenKeys] = useState<string[]>([]);
  const [sel, setSel] = useState<number | null>(null);
  const [detail, setDetail] = useState<QuestionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailErr, setDetailErr] = useState<string | null>(null);


  // Phase 3：打开 / 评分 / 重置 / 最近记录
  const [step, setStep] = useState(1);          // 1 选题 2 已打开 3 已评分
  const [busy, setBusy] = useState<"" | "open" | "grade" | "reset">("");
  const [stage, setStage] = useState("");
  // ?toast=... 预置一条提示，用来截图验证「长文案不挤坏按钮」（评审/回归用）
  const demoToast =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("toast")
      : null;
  const [toast, setToast] = useState<string | null>(demoToast);
  // 提示的补充说明（完整路径之类）：只在悬停 title 里显示，不占底部那一行
  const [toastTip, setToastTip] = useState<string | null>(null);
  // ?report=mock 直接展示报告版式（评审用；真实评分走 /api/exam/grade）
  const demoReport =
    typeof window !== "undefined" &&
    new URLSearchParams(window.location.search).get("report") === "mock";
  /* 全局 Toast 放在组件靠前处：下发通知、判分摘要、flash 都复用同一个出口 */
  const toastApi = useToast();
  /* 轮询类拉取失败只提示一次，避免每 5 秒弹一次骚扰学生 */
  const warnedRef = useRef<Set<string>>(new Set());
  const warnOnce = useCallback(
    (key: string, msg: string) => {
      if (warnedRef.current.has(key)) return;
      warnedRef.current.add(key);
      toastApi.push({ message: msg, tone: "warn" });
    },
    [toastApi],
  );

  const [report, setReport] = useState<GradeReport | null>(
    demoReport ? MOCK_REPORT : null,
  );
  /* 本题是否已全对：主按钮据此从「继续改错」变成「已全对」。
     口径与后端 run_grade 里的 full 判定一致（留 1e-6 容差，避免浮点把满分判成未满）。 */
  const allCorrect = !!report && report.total > 0 && report.got >= report.total - 1e-6;
  /* 方案 A：报告不再自动弹全屏 Modal，改为「随时可回看」的 Drawer；
     彩蛋独立成庆祝层。两者共用同一份 report，但互不遮挡。 */
  const [reportOpen, setReportOpen] = useState(demoReport);
  const demoEgg =
    typeof window !== "undefined" &&
    new URLSearchParams(window.location.search).get("egg") === "mock";
  const [celebrate, setCelebrate] = useState<GradeReport | null>(
    demoEgg ? EGG_DEMO_REPORT : null,
  );
  /* ★ 5.8.7 本题彩蛋星三态：判分在本机、加星在教师端，两者异步。
     判完先显示「结算中…」，钱包涨了翻成「★ +1 · 共 N★」，
     一直没涨（离线 / 重复交卷）就转成「已记录，连上后到账」。 */
  const [eggStar, setEggStar] = useState<EggStar | null>(null);
  /* ★ 5.8.7 本轮任务结算播报：教师端算好在轮询里带回来，这里一次弹一个。
     宠物面板的「任务」页已删除，学生只在这个窗里知道"本轮拿了多少星"。 */
  const [settle, setSettle] = useState<TaskSettleItem | null>(null);
  const settleQueue = useRef<TaskSettleItem[]>([]);
  const celebrateRef = useRef<GradeReport | null>(null);
  useEffect(() => { celebrateRef.current = celebrate; }, [celebrate]);
  /** 上一次判分的用时文案（底部步骤条要显示，关掉报告窗后也还在） */
  const [lastTimeText, setLastTimeText] = useState("");  const [records, setRecords] = useState<Records | null>(null);

  /* ---------------- 身份（班级 / 姓名）----------------
     3.x：启动必弹「登记班级和姓名」（同机位每节课换人，不沿用上一位），
     顶栏双击班级姓名可改。4.0 保持同一口径，数据存在内核（monitor.json）。 */
  const [profile, setProfile] = useState<Profile | null>(null);
  const [identityOpen, setIdentityOpen] = useState(false);
  const [identityMode, setIdentityMode] = useState<"register" | "edit">("register");
  const [identityErr, setIdentityErr] = useState<{ title: string; message: string } | null>(null);
  const [identityBusy, setIdentityBusy] = useState(false);
  /* 小组竞赛右栏（课堂可选功能）：老师没开时 on=false，整块不渲染 */
  const [race, setRace] = useState<RacePanel>({ on: false });
  /* ★ 4.3.1 本堂积分：每轮下发题全部满分 +1，粉红五角星常驻状态栏。
     搭小组竞赛那趟 5 秒轮询回来，不额外加定时器。 */
  const [points, setPoints] = useState(0);

  /* ---------------- 小组竞赛（右栏）+ 本堂积分 ----------------
     ★ 4.3.3 交互层优化：竞赛状态经 WebSocket 实时推送，老师一点开关学生端零延迟响应；
        这里从「5 秒轮询」降为「WS 触发 + 20 秒保活轮询」兜底（断线 / 内核重启时靠轮询顶着）。 */
  const loadRace = useCallback(async () => {
    if (isOffline) return;
    try {
      const r = await A.race();
      setRace(r.race ?? { on: false });
      if (!isTeach) setPoints(r.points ?? 0);
      warnedRef.current.delete("race");
    } catch (e) {
      /* ★ 失败时**保留上一次状态**，不要置成 {on:false}。
         启动竞态下偶发一次读取失败，原来会把竞赛栏直接藏掉 ——
         学生会以为老师关了竞赛，要等 20 秒保活轮询才恢复。
         现在只是这一次没刷新，界面维持原样，下一次轮询自然补上。

      ★ 5.5.2：内核重启（OFFLINE）同样静默 —— 那几秒里所有请求都失败，
        没必要为此打扰学生做题。 */
      if (e instanceof ApiError && e.code === "OFFLINE") return;
      warnOnce("race", "小组竞赛状态暂时读不到，不影响做题");
    }
  }, [isTeach, warnOnce]);

  useEffect(() => {
    let alive = true;
    void loadRace();
    const t = window.setInterval(() => {
      if (alive) void loadRace();
    }, 20000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [loadRace]);

  /* ---------------- 求指教（教室呼叫）---------------- */
  const [help, setHelp] = useState<HelpState | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [helpBusy, setHelpBusy] = useState(false);
  const [helpErr, setHelpErr] = useState<string | null>(null);

  /* ---------------- 本轮任务结算播报（★ 5.8.7）----------------
     教师端把结算结果放在轮询回包里（取走即置"已播"），这里 4 秒取一次。
     一次只弹一个：弹窗开着时先排队，关掉再弹下一个，不叠窗。
     彩蛋层还在（刚判完满分那题）时也先压住 —— 两个窗叠一起学生会懵。 */
  const closeSettle = useCallback(() => {
    setSettle(settleQueue.current.shift() ?? null);
  }, []);

  useEffect(() => {
    if (isOffline) return;
    let alive = true;
    const tick = async () => {
      if (!alive) return;
      try {
        const items = await petApi.taskSettle();
        if (items.length) settleQueue.current.push(...items);
      } catch {
        return;                 // 内核重启 / 教师端离线：下一轮再取
      }
      setSettle((cur) => {
        if (cur) return cur;
        if (celebrateRef.current) return cur;   // 让彩蛋窗先说完
        return settleQueue.current.shift() ?? null;
      });
    };
    void tick();
    const t = window.setInterval(() => { void tick(); }, 4000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [isOffline]);

  /* 彩蛋关掉后，把排队中的结算补弹出来（否则要等下一轮 4 秒） */
  useEffect(() => {
    if (celebrate) return;
    setSettle((cur) => cur ?? (settleQueue.current.shift() ?? null));
  }, [celebrate]);

  /* ---------------- 关于（3.x 的「设置」改名而来）---------------- */
  const [aboutOpen, setAboutOpen] = useState(false);
  const [petOpen, setPetOpen] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [aboutInfo, setAboutInfo] = useState<AboutInfo | null>(null);

  /* ---------------- 题面浮窗（3.x 的题面浮窗）---------------- */
  const [floatOn, setFloatOn] = useState(false);

  /* 操作失败（打开/判分）时**常驻显示**在题面区的红条。
     3.x 把这类提示写在报告区里，学生看得见；4.0 原来只用 4 秒的 toast，
     一闪而过，学生只看到"没反应"。 */
  const [actionErr, setActionErr] = useState<string | null>(null);

  /* ---------------- 下发的题目（3.x 的 assign）----------------
     老师讲完一题，点「下发本题给全班」→ 学生端题目栏**只显示**这批题。
     内核侧：core/routers/profile.py 的 on_assign 回调在教室呼叫轮询里拿到，
     存到 core/routers/assign.py，再由 GET /api/assign 暴露给前端。 */
  const [assign, setAssign] = useState<AssignState>({
    ids: [],
    done: 0,
    total: 0,
    ts: 0,
  });
  const [assignBusy, setAssignBusy] = useState(false);

  /* ★ 讲题模式的多选下发（对齐 3.x teach.py：左边题目树带复选框、可勾整组，
     勾几道就下发几道 —— 一题也可以，几题也可以）。
     不勾任何题时，按钮退回"下发当前这道题"的老行为。 */
  const [picked, setPicked] = useState<number[]>([]);
  /* ★ 5.1.1 下发计时：单题预设从内核拿（不在前端写死 180/120），
     手改值 customSec 为 null 时 = 按题型自动 */
  const [presets, setPresets] = useState<{ op: number; choice: number }>({
    op: 180,
    choice: 120,
  });
  const [customMin, setCustomMin] = useState<number | null>(null);
  const [timerEdit, setTimerEdit] = useState(false);
  /* ★ 5.7.0：下发弹窗 —— 任务与下发合并（方案 B）。
     点「下发」先弹窗：确认题数、选限时、可手填达标奖励；确认后一次完成
     "推题 + 限时 + 建任务（绑定本批）"，不再有独立的任务入口。 */
  const [assignDlg, setAssignDlg] = useState(false);
  const [dlgMin, setDlgMin] = useState<number | null>(null);
  /* ★ 5.8.7：弹窗只填一个"本轮总星数"。本轮题数 T 就是下发的题数，
     全对拿满 S，没全对按 floor(S×全对题数/T) 结算（见 docs/5.8.7 §2）。 */
  const [dlgStars, setDlgStars] = useState<number | "">("");
  const togglePick = (id: number) =>
    setPicked((ks) => (ks.includes(id) ? ks.filter((k) => k !== id) : [...ks, id]));
  useEffect(() => {
    if (!isTeach || !live) return;
    let alive = true;
    (async () => {
      try {
        const r = await teacherApi.timerPresets();
        if (alive && r) setPresets({ op: r.op_sec || 180, choice: r.choice_sec || 120 });
      } catch {
        /* 读不到就用默认 3′/2′，不影响下发 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [isTeach, live]);

  /** qid → 科目 key（判断"这题算操作题还是选择判断"） */
  const subjectOf = useCallback(
    (qid: number) => {
      for (const g of tree.groups) {
        if (g.questions.some((q) => q.id === qid)) return g.key;
      }
      return "";
    },
    [tree.groups],
  );

  /** 本轮自动时长（秒）：按勾选题型累加；一道没勾时按当前打开的题算 */
  const autoSec = useMemo(() => {
    const ids = picked.length ? picked : sel !== null ? [sel] : [];
    let sec = 0;
    for (const id of ids) {
      const k = subjectOf(id);
      sec += k === "single" || k === "judge" ? presets.choice : presets.op;
    }
    return sec;
  }, [picked, sel, subjectOf, presets]);

  /** 实际要下发的秒数：手改为空 = 自动；0 = 不计时 */
  const planSec = customMin === null ? autoSec : Math.round(customMin * 60);

  const togglePickGroup = (ids: number[]) =>
    setPicked((ks) =>
      ids.every((i) => ks.includes(i))
        ? ks.filter((k) => !ids.includes(k))
        : Array.from(new Set([...ks, ...ids])),
    );

  /* 上次下发的题号串：只在「新一批题」时主动通知学生（原来只有状态栏一行字，
     学生完全感知不到老师下发了题）。 */
  const prevAssign = useRef("");
  /* ★ 下发状态读取失败要**自动重试**，不能只提示一次就作罢。
     现场反馈（2026-12-10 之后）：刚打开软件时偶发「下发状态暂时读不到，
     题目栏可能不是最新」。根因是启动竞态 —— 壳把前端拉起后，内核还在加载
     355 题题库（机房老机器 3~10 秒），这时 /api/assign 偶尔接不上。
     旧实现失败一次就只弹个警告、再也不重试：学生端又没有兜底轮询
     （只有讲题页才 5 秒刷），于是一旦这次失败，题目栏就一直停着不动，
     直到老师重新下发触发 WS 事件为止。
     现在：失败按 1.5/3/6 秒退避重试 3 次，全部失败才提示一次，
     并且提示文案说明会自己恢复，学生不用去找老师。 */
  const loadAssignRef = useRef<(attempt?: number) => void>(() => {});
  /* ★ 5.7.0：下发弹窗打开时，把待下发的题号暂存在这里（弹窗确认后取用） */
  const pendingAssignRef = useRef<number[]>([]);
  /** 连续失败次数（跨轮询周期累计，成功即清零） */
  const assignFails = useRef(0);
  const loadAssign = useCallback(async (attempt = 0) => {
    if (!live || isOffline) return;
    try {
      const a = await A.assign();
      const ids = a.ids ?? [];
      const key = ids.join(",");
      if (key && key !== prevAssign.current) {
        toastApi.push({
          message: `老师下发了 ${ids.length} 道题`,
          tone: "info",
          action: { label: "查看第一题", onClick: () => setSel(ids[0]) },
        });
      }
      prevAssign.current = key;
      setAssign(a);
      assignFails.current = 0;
      warnedRef.current.delete("assign");   // 恢复正常后允许下次故障再提示
    } catch (e) {
      /* ★ 5.5.2：先分清「内核正在重启」和「真出问题」。
         看门狗在 25 秒未就绪时会换掉内核，换的那几秒里**所有**请求都会抛 OFFLINE。
         旧逻辑不分原因：失败就退避重试 3 次、然后弹「下发状态读不到」——
         等于每次内核重启都给老师弹一次，这正是真机上「偶尔弹」的来源。
         内核重启是系统自己的事，兜底轮询会自动接上，不该打扰上课。 */
      const offline = e instanceof ApiError && e.code === "OFFLINE";
      if (offline) {
        assignFails.current = 0;   // 不算失败：是内核在换，等它回来
        return;
      }
      if (attempt < 1) {           // 瞬时不稳（丢包 / 单次超时）：快重试一次就够
        window.setTimeout(() => loadAssignRef.current(attempt + 1), 1500);
        return;
      }
      assignFails.current += 1;
      /* 要连续 3 个轮询周期（讲题页约 15 秒、学生端约 30 秒）都失败才提示，
         避免一次抖动就弹。 */
      if (assignFails.current >= 3) {
        warnOnce("assign", "下发状态暂时读不到，题目栏可能稍后自动更新");
      }
    }
  }, [live, isOffline, A, toastApi, warnOnce]);

  useEffect(() => {
    loadAssignRef.current = (attempt?: number) => void loadAssign(attempt);
  }, [loadAssign]);

  useEffect(() => {
    void loadAssign();
    /* ★ 兜底轮询：讲题页 5 秒（它在顶栏点了「结束下发」要立刻看到按钮变灰）；
       普通学生端 10 秒 —— 学生端原来完全靠 WS 推送，事件一旦丢
       （内核重启、切换网络、托盘隐藏后恢复）题目栏就再也不会自愈。
       本机接口开销可忽略，换来的是"永远能自己追上老师的状态"。 */
    const gap = isTeach ? 5000 : 10000;
    const t = window.setInterval(() => void loadAssign(), gap);
    return () => window.clearInterval(t);
  }, [loadAssign, isTeach]);

  /* 「重置本题」二次确认（会清掉这道题的成绩记录） */
  const [resetAsk, setResetAsk] = useState(false);

  /* 教师机连接设置（点顶栏「教师机」徽标打开） */
  const [teacherOpen, setTeacherOpen] = useState(false);
  const [teacherBusy, setTeacherBusy] = useState(false);

  /* ---------------- 选择题 / 判断题（3.x 的内嵌作答）---------------- */
  // 所选选项代号（A/B/C/D 或 YES/NO）
  const [answer, setAnswer] = useState("");
  // 选择题判分结果（不走报告弹窗，3.x 也是就地显示）
  const [choiceResult, setChoiceResult] = useState<GradeReport | null>(null);

  /* 统一成功/失败反馈走全局 Toast（可点、可带撤销/查看动作）。
     题面卡底部那一行保留为「默认提示 / ?toast= 评审钩子」，不再被 flash 覆盖。 */
  const flash = (msg: string, tip?: string) => {
    toastApi.push({ message: msg, detail: tip, tone: "info" });
  };

  const loadRecords = async () => {
    if (!live) return;
    try {
      setRecords(await A.records(20));
    } catch {
      warnOnce("records", "最近记录暂时读不到，做题不受影响");
    }
  };

  useEffect(() => {
    loadRecords();
  }, [live]);

  /* 启动时读身份并弹登记框：3.x 是**每次启动都问**（机房同一机位每节课换人，
     沿用上一位的姓名会让教师端张冠李戴）。上次填过的预填进输入框，
     同一人连着用直接回车即可。

     ?noask=1：**只给截图/回归用**的钩子 —— 身份已登记时不再弹框（同 ?q= /
     ?toast= / ?report=mock 一类）。正常启动不传这个参数，行为不变。 */
  const skipIdentityAsk =
    typeof window !== "undefined" &&
    ["1", "true"].includes(
      new URLSearchParams(window.location.search).get("noask") || "",
    );
  useEffect(() => {
    if (!live) return;
    /* ★ 讲题不登记身份：老师讲题时是**演示**，不是考试 ——
       3.x 的讲题窗口同样不问班级姓名（src/teacher/teach.py 的模块说明）。 */
    if (isTeach || isOffline) return;
    let alive = true;
    (async () => {
      try {
        const pr = await A.profile();
        if (!alive) return;
        setProfile(pr);
        if (skipIdentityAsk && pr.hasIdentity) return;   /* 截图钩子：已登记就不弹 */
        setIdentityMode("register");
        setIdentityErr(null);
        setIdentityOpen(true);
      } catch {
        /* 读不到身份就不打扰学生做题 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [live, skipIdentityAsk]);

  /* 求指教状态：老师端的「禁止请教」开关与求助状态靠这个同步。
     3.x 是后台线程推给界面，4.0 用轻量轮询（5 秒一次），不吃性能。 */
  useEffect(() => {
    if (!live) return;
    if (isTeach || isOffline) return;   /* 讲题 / 离线版都不联网 */
    let alive = true;
    const tick = async () => {
      try {
        const h = await A.helpState();
        if (alive) setHelp(h);
      } catch {
        /* 读不到就保持现状 */
      }
    };
    tick();
    const t = window.setInterval(tick, 5000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [live]);

  /* 教室呼叫：老师点名 / 发指导 / 回你求助时，把「老师的消息」窗叫出来。
     ★ 为什么由主窗口来叫：消息窗是壳开的第三个原生窗口（置顶），学生正在
       Office 里做题时主窗口被盖住 —— 但主窗口的 JS 还在跑（只是看不见），
       所以它能可靠地感知到"有呼叫"并把窗叫出来；窗自己再轮询内核拿内容。
     浏览器里（设计稿 / 纯前端）没有壳，就退回到页内提示。 */
  const [callCount, setCallCount] = useState(0);
  const seenCallIds = useRef<Set<number>>(new Set());
  /* 拉一次呼叫列表，有**新**呼叫就叫窗（同一批别反复弹）。 */
  const pollCalls = useCallback(async () => {
    try {
      const r = await A.calls();
      const fresh = (r.items ?? []).filter((i) => !i.acked);
      setCallCount(fresh.length);
      let hasNew = false;
      for (const it of fresh) {
        if (!seenCallIds.current.has(it.id)) {
          seenCallIds.current.add(it.id);
          hasNew = true;
        }
      }
      if (hasNew) {
        if (isShell()) {
          // ★ 5.8.0：呼叫/指导/奖励统一唤起屏幕正中的通知窗，
          //   一次一条、必须处理；call 窗退居多消息回溯，不再自动弹出。
          invoke("notice_show").catch(() => {});
        } else {
          flash("老师发来消息（桌面版里会弹出屏幕正中的通知窗）");
        }
      }
    } catch {
      /* 读不到就保持现状 */
    }
  }, []);

  useEffect(() => {
    if (!live || isOffline) return;
    let alive = true;
    const tick = async () => {
      if (!alive) return;
      await pollCalls();
    };
    tick();
    const t = window.setInterval(tick, 2000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [live, pollCalls]);

  /* ★ WS 推送（E07）：老师点名一到就拉一次，不用等 2 秒轮询周期。
     轮询照旧留着（3.x 混跑 + WS 断线自愈）。
     ★ 顺带接任务进度（E02/E03）：内核推阶段文案过来，界面立刻显示
       「正在发卷 / 正在判分」，不用等下一次轮询才发现。 */
  useLiveEvents((ev) => {
    if (ev.type === "calls") void pollCalls();
    else if (ev.type === "task") {
      const t = ev.task as { id?: string; stage?: string } | undefined;
      if (t?.stage) setStage(t.stage);
    } else if (ev.type === "assign") {
      // 老师下发了题（或这批题做完了）→ 立刻刷新题目栏
      void loadAssign();
    } else if (ev.type === "bank") {
      /* 本机题库被替换 / 重新读取后 → 重拉目录。
         ★ 5.4.0：题库来自本机安装目录，教师端不再推送题库版本；
           这条事件只剩「老师在本机换题库、点重新读取」一种来源，
           保留是因为重读后题目栏必须跟着刷新，否则新题刷不出来。 */
      kernel.reload();
    } else if (ev.type === "race") {
      // 老师开 / 关竞赛：增量直达，学生端右栏零延迟出现 / 收起（再补一次全量拿榜单数据）
      void loadRace();
    }
  });

  /** 把题下发给全班（3.x 讲题窗口的「下发本题给全班」）。
   *
   *  `ids` 为空 → 下发当前打开的这道题；传了就是"勾选的那几道"（多题下发）。
   *  ★ 5.7.0：先开弹窗（限时 + 达标奖励），确认后走 confirmAssign。
   */
  const doAssign = (ids?: number[]) => {
    if (!live) return;
    const targets = (ids && ids.length ? ids : detail ? [detail.id] : []).slice(0, 50);
    if (!targets.length) return;
    setAssignDlg(true);
    setDlgMin(customMin);
    setDlgStars("");
    pendingAssignRef.current = targets;
  };

  /** 弹窗确认：一次完成「下发 + 限时 + 建任务（绑定本批）」。 */
  const confirmAssign = async () => {
    const targets = pendingAssignRef.current;
    if (!targets.length) return;
    setAssignBusy(true);
    try {
      const sec = dlgMin === null ? undefined : Math.max(0, Math.round(dlgMin * 60));
      const r = await A.setAssign(targets, "", sec);
      const tMin = Math.round((r.duration_sec || 0) / 60);
      // ★ 5.8.7：只有一处奖励设置 —— 本轮总星数 S（本轮题数 T = 下发的题数）。
      //   结算完全在教师端自动完成：全对当场结算，没全对等到截止按比例结算。
      let taskNote = "";
      const stars = Math.max(0, Math.min(50, Number(dlgStars) || 0));
      if (stars > 0 && r.assign_ts) {
        try {
          await A.taskCreate({
            klass: (r as { klass?: string }).klass || "",
            template: "correct_n",
            name: `本轮 ${targets.length} 题 · 全对 ${stars} 星`,
            target: targets.length,
            reward_points: stars,
            reward_shards: 0,
            reward_eggs: 0,
            audience: "all",
            assign_ts: r.assign_ts,
            qids: targets,
          });
          taskNote = ` · 本轮奖励：全对 ${targets.length} 题得 ${stars} 星（不够全对按完成比例结算）`;
        } catch (e) {
          // 任务建失败不影响下发本身，只提示
          taskNote = " · 但本轮奖励没设置成功，可稍后重试";
          console.warn("task create failed", e);
        }
      }
      flash(
        (r.message ||
          (targets.length > 1 ? `已下发 ${targets.length} 道题` : "已下发本题")) +
          (tMin > 0 ? ` · 计时 ${tMin} 分钟` : " · 不计时") + taskNote,
      );
      setAssignDlg(false);
      await loadAssign();
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "下发失败";
      setActionErr("下发失败：" + msg);
      flash(msg);
    } finally {
      setAssignBusy(false);
    }
  };

  /** 结束下发：学生端题目栏恢复成普通列表。 */
  const doUnassign = async () => {
    setAssignBusy(true);
    try {
      const r = await A.clearAssign();
      flash(r.message || "已结束下发");
      await loadAssign();
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "结束下发失败";
      setActionErr(msg);
      flash(msg);
    } finally {
      setAssignBusy(false);
    }
  };

  const doOpen = async () => {
    if (!detail || !live) return;
    /* 选择题 / 判断题在题面卡里直接作答，没有"打开素材"这一步 ——
       走 openExam 既没素材可发，还会顺带把题面浮窗弹出来。 */
    if (detail.is_choice) {
      flash("选择题在题面里直接选答案，再点「提交并判分」");
      return;
    }
    setBusy("open");
    try {
      const r = await A.openExam(detail.id);
      /* ★ 判分后再点「继续改错」不能把 step 退回 2：一退，步骤条、评分明细入口、
         「已评分」提示会一起消失，学生会以为成绩被清了。取 max 保住已评分态。 */
      setStep((s) => (s > 2 ? s : 2));
      setActionErr(null);
      // 成功文案只说"已打开"，完整路径丢进 title —— 底部那一行放不下长路径
      flash(r.message, r.target ?? undefined);
      // Office 会盖住主界面 → 自动把题面浮出来（3.x _on_opened 同款）。
      // 选择题不走这里（上面已 return），它本来就在软件内作答。
      void showFloat(true);
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "打开失败";
      setActionErr("打开本题失败：" + msg);
      flash(msg);
    } finally {
      setBusy("");
    }
  };

  /* ★ 离线版「导出成绩」：把本机成绩打包成 .json 下载，格式与教师端导入接口互认，全程不联网、不需要身份。 */
  const doExport = async () => {
    setExportBusy(true);
    try {
      const data = await A.exportRecords();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const d = new Date();
      const stamp = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}`
        + `${String(d.getDate()).padStart(2, "0")}`;
      const a = document.createElement("a");
      a.href = url;
      a.download = `信考练习离线版_成绩_${stamp}.json`;
      a.click();
      URL.revokeObjectURL(url);
      flash(`已导出 ${data.records?.length ?? 0} 条成绩`);
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "导出失败");
    } finally {
      setExportBusy(false);
    }
  };

  /* ★ 5.8.7：判完后的"星到没到"—— 判分在本机，加星在教师端，走一趟异步上报。
     这里以"钱包余额涨了"为准翻状态，绝不先写 +1（那正是以前对不上的根源）。 */
  const trackEggStar = async () => {
    setEggStar({ state: "pending", delta: 0, total: 0 });
    let base = -1;
    try {
      base = (await petApi.state()).wallet.points;
    } catch {
      base = -1;
    }
    if (base < 0) {
      setEggStar({ state: "wait", delta: 0, total: 0 });
      return;
    }
    for (let i = 0; i < 8; i += 1) {
      await new Promise((r) => window.setTimeout(r, 700));
      try {
        const s = await petApi.state();
        if (s.wallet.points > base) {
          setEggStar({
            state: "paid",
            delta: s.wallet.points - base,
            total: s.wallet.points,
          });
          return;
        }
      } catch {
        /* 内核重启或教师端离线：继续等下一轮，最终落到 wait 态 */
      }
    }
    setEggStar({ state: "wait", delta: 0, total: 0 });
  };

  const doGrade = async (ans?: string) => {
    if (!detail || !live) return;
    setBusy("grade");
    setStage("正在准备判分");
    try {
      // 选择题/判断题要把所选代号带上；实操题不带（答案在文档里）
      const t = await A.gradeExam(detail.id, ans);
      // 等任务跑完（进度有两路：WS 事件 + 250ms 轮询兜底）
      const cur = await awaitTask(t, (s) => setStage(s || "正在判分"));
      const rep = cur.result as GradeReport | null;
      if (!rep) throw new ApiError("NO_RESULT", "判分没有返回结果");
      // ★ 内核说"读不到文件 / 文档没关"这类问题要显式呈现，别只给一个 0 分报告。
      //   **判分没完成时绝不能推进到"已评分"**：以前这里照样 setStep(3) 并弹明细，
      //   学生看到的是"0/10 分"，会以为自己考砸了 —— 实际上根本没判。
      //   保持未评分态，主按钮仍是「打开素材」，学生关掉文档再评即可。
      if (rep.error) {
        setActionErr("判分没能完成：" + rep.error);
        setLastTimeText("");
        return;                 // finally 会复位 busy / stage
      }
      setActionErr(null);
      // 选择题就地显示（3.x 不弹报告窗）。
      // ★ 实操题弹出规则（2026-11-13 用户拍板）：
      //   · 学生端满分且够快(kind=egg)：只弹彩蛋，明细靠手动点「查看明细」；
      //   · 学生端不满分 / 满分但超时(kind=full，本来就没有彩蛋)：直接弹明细；
      //     —— 补这个洞是必要的，否则「满分但超时」既不弹彩蛋也不弹明细，
      //        学生只能看到一条 Toast，等于看不到结果。
      //   · 教师端讲题页(isTeach)：一律直接弹明细，且**不弹彩蛋**
      //     （彩蛋层 z-[var(--z-ceremony)] 会盖住明细 Drawer，老师要先等 3.8 秒）。
      //   Toast 摘要三种情况都给，满分够快时「查看明细」用显眼版按钮。
      if (detail.is_choice) setChoiceResult(rep);
      else {
        setReport(rep);
        const egg =
          rep.result?.kind === "egg" ||
          (!!rep.result && !rep.result.kind && rep.result.title !== "本题用时");
        const full = rep.total > 0 && rep.got >= rep.total - 1e-6;
        toastApi.push({
          message: `本题 ${rep.got}/${rep.total} 分${rep.timeText ? ` · 用时 ${rep.timeText}` : ""}`,
          tone: full ? "ok" : "info",
          action: {
            label: "查看明细",
            onClick: () => setReportOpen(true),
            big: !isTeach && egg,
          },
        });
        if (isTeach || !egg) setReportOpen(true);
        else {
          setCelebrate(rep);
          void trackEggStar();
        }
      }
      // 用时记在步骤条上（3.x 是底部那行「用时 3 分 25 秒」）
      setLastTimeText(detail.is_choice ? "" : rep.timeText ?? "");
      setStep(3);
      loadRecords();
      kernel.reload();          // 题库树的成绩列要跟着更新（3.x 判完就能看到百分比）
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "判分失败";
      // 判分失败要**留在屏幕上**：文档还开着、文件没读到这类原因，
      // 闪一下就没了学生只会以为软件坏了（3.x 是写在报告区里常驻的）
      setActionErr("判分失败：" + msg);
      flash(msg);
    } finally {
      setBusy("");
      setStage("");
    }
  };

  const doReset = async () => {
    if (!detail || !live) return;
    setBusy("reset");
    try {
      const r = await A.resetExam(detail.id);
      setStep(1);
      setReport(null);
      setReportOpen(false);
      setCelebrate(null);
      setChoiceResult(null);
      setAnswer("");
      setLastTimeText("");
      flash(r.message);
      loadRecords();
      kernel.reload();          // 成绩列要跟着更新（这道题的成绩被清了）
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "重置失败");
    } finally {
      setBusy("");
    }
  };

  /* ---------------- 身份：登记 / 修改 ---------------- */
  const openIdentity = (mode: "register" | "edit") => {
    setIdentityMode(mode);
    setIdentityErr(null);
    setIdentityOpen(true);
  };

  const submitIdentity = async (klass: string, student: string) => {
    setIdentityBusy(true);
    setIdentityErr(null);
    try {
      const r = await A.saveProfile(klass, student);
      setProfile((p) =>
        p ? { ...p, klass: r.klass, student: r.student, hasIdentity: true } : p,
      );
      setIdentityOpen(false);
      flash(r.message);
      loadRecords();          // 换人清了上一位的成绩，列表要跟着刷
    } catch (e) {
      if (e instanceof ApiError) {
        const title =
          e.code === "CLASS_INVALID"
            ? "班级不合规"
            : e.code === "NAME_INVALID"
              ? "姓名不合规"
              : "请填完整";
        setIdentityErr({ title, message: e.message });
      } else {
        setIdentityErr({ title: "登记失败", message: "保存班级姓名失败，请重试。" });
      }
    } finally {
      setIdentityBusy(false);
    }
  };

  /* ---------------- 求指教 ---------------- */
  const toggleHelp = async () => {
    if (!live) {
      flash("内核未连接，无法求指教");
      return;
    }
    if (help?.on) {
      // 已求助 → 再点一次 = 撤回
      try {
        const r = await A.requestHelp(false);
        setHelp(r);
        flash(r.message || "已取消求助。");
      } catch (e) {
        flash(e instanceof ApiError ? e.message : "取消求助失败");
      }
      return;
    }
    setHelpErr(null);
    setHelpOpen(true);
  };

  const submitHelp = async (qid: number, label: string) => {
    setHelpBusy(true);
    setHelpErr(null);
    try {
      const r = await A.requestHelp(true, qid, label);
      setHelp(r);
      setHelpOpen(false);
      flash(r.message);
    } catch (e) {
      setHelpErr(e instanceof ApiError ? e.message : "求助发送失败，请重试。");
    } finally {
      setHelpBusy(false);
    }
  };

  /* ---------------- 关于 ---------------- */
  const openAbout = async () => {
    try {
      setAboutInfo(await A.about());
    } catch {
      setAboutInfo(null);
      flash("「关于」内容暂时读不到，检查内核连接后重试");
    }
    setAboutOpen(true);
  };

  /* ---------------- 教师机连接设置 ---------------- */
  const saveTeacher = async (v: { host: string; port: number; enabled: boolean }) => {
    setTeacherBusy(true);
    try {
      const k = profile?.klass ?? "";
      const n = profile?.student ?? "";
      await A.saveProfile(k, n, { host: v.host, port: v.port, enabled: v.enabled });
      const pr = await A.profile();
      setProfile(pr);
      setTeacherOpen(false);
      flash(
        v.enabled
          ? v.host
            ? `已保存：教师机 ${v.host}${v.port ? ":" + v.port : ""}`
            : "已保存：教师机地址改为自动发现"
          : "已保存：已关闭上报，成绩只存本机",
      );
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "保存失败");
    } finally {
      setTeacherBusy(false);
    }
  };

  /* ---------------- 题面浮窗 ---------------- */
  const floatPayload: FloatQuestion | null = useMemo(
    () =>
      detail
        ? {
            id: detail.id,
            kind: detail.kind,
            title: detail.title,
            stem: detail.stem,
          }
        : null,
    [detail],
  );

  /** 显示/收起题面浮窗（打开本题成功后自动浮出；按钮也能开关） */
  const showFloat = async (show: boolean) => {
    if (!isShell()) return;
    try {
      if (show) {
        const on = await invoke<boolean>("float_show", { payload: floatPayload });
        setFloatOn(on);
      } else {
        await invoke("float_hide");
        setFloatOn(false);
      }
    } catch {
      /* 浮窗开不了不影响做题，但要让学生知道，别以为已经浮出来了 */
      if (show) flash("题面浮窗没打开，点题面卡右上角的「题面浮窗」重试");
    }
  };

  const toggleFloat = async () => {
    if (!isShell()) {
      flash("题面浮窗只能在桌面版里使用");
      return;
    }
    try {
      const on = await invoke<boolean>("float_toggle", { payload: floatPayload });
      setFloatOn(on);
      flash(on ? "题面浮窗已打开" : "题面浮窗已关闭");
    } catch (e) {
      flash(e instanceof Error ? e.message : "题面浮窗打开失败");
    }
  };

  /* 浮窗被学生自己关掉（浮窗上的 ✕）时，主界面按钮要跟着复位。
     浮窗是**独立 webview**，关闭只是 hide，主窗口收不到任何通知 ——
     所以按钮为"已开"时轻量查一次真实可见性（本地 IPC，1.5s）。 */
  useEffect(() => {
    if (!isShell() || !floatOn) return;
    let alive = true;
    const t = window.setInterval(() => {
      invoke<boolean>("float_visible")
        .then((v) => {
          if (alive && !v) setFloatOn(false);
        })
        .catch(() => {});
    }, 1500);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [floatOn]);

  /* 切到选择题时收起浮窗：选择题在题面卡里作答，浮窗只会挡住自己的选项。
     上一题若是 Office 会把浮窗留着，这里要主动收（用户反馈"选择题也弹窗"）。 */
  useEffect(() => {
    if (detail?.is_choice && floatOn) void showFloat(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail?.id, detail?.is_choice]);

  // 换题时把新题面推进浮窗（浮窗开着才推）。
  // 返回值是"浮窗当前是否可见"：用户在浮窗上点了 ✕，这里就把按钮状态改回来，
  // 也不会把已经关掉的浮窗又弹出来。
  useEffect(() => {
    if (!floatOn) return;
    invoke<boolean>("float_set", { payload: floatPayload })
      .then((visible) => {
        if (!visible) setFloatOn(false);
      })
      .catch(() => {});
  }, [floatOn, floatPayload]);

  // 换题就回到第 1 步，并收起上一题的报告
  useEffect(() => {
    setStep(1);
    /* 换题要连庆祝层一起收起，别把 A 题的彩蛋留在 B 题界面上。
       report 保留在内存里由 Drawer 按需回看，只关掉打开状态。 */
    if (!demoReport) {
      setReport(null);
      setReportOpen(false);
      /* ?egg=mock 评审钩子下保留庆祝层：这个 effect 首次挂载也会跑，
         否则刚渲染出来的演示彩蛋会被立刻清掉。 */
      if (!demoEgg) setCelebrate(null);
    }
    setStage("");
    setAnswer("");            // 选择题的所选项也要跟着换题清掉
    setChoiceResult(null);
  }, [sel, demoReport]);

  // 分组：搜索时过滤题目；空组不显示（与 3.x 树一致）
  // ★ 老师下发了题 → **只显示下发的题**（3.x browser.set_assign 的同一口径）：
  //   「讲完一题，全班就做这一题」——题库里几百道题，学生不该自己找。
  const groups = useMemo(() => {
    const t = term.trim().toLowerCase();
    const keep = assign.ids.length ? new Set(assign.ids) : null;
    return tree.groups
      .map((g) => ({
        ...g,
        questions: g.questions
          .filter((q) => (keep ? keep.has(q.id) : true))
          .filter((q) =>
            t
              ? String(q.id).includes(t) ||
                q.title.toLowerCase().includes(t) ||
                q.kind.toLowerCase().includes(t)
              : true,
          ),
      }))
      .filter((g) => g.questions.length > 0);
  }, [tree, term, assign.ids]);

  // ★ 启动时**不自动展开、不自动选题**：与 3.x 一致。
  //   3.x 的展开条件是「有搜索词 / 用户手动点开过 / 当前选中的题属于该组」，
  //   首屏没有任何选中项，所以全是收起的（practice/browser.py 的 open_ 判断）。
  //   早先这里会自动 setOpenKeys([首组]) + 选中第一题，结果是"一打开软件 Word
  //   就展开把 20 道题全铺出来"，学生要的是一眼看到科目、自己点进去。

  // 选中的题若不在已展开的组里（典型场景：点「最近记录」跳回去），把组展开。
  // 3.x 的 open_ 判断里也有这一条（sel_bucket），否则选中项藏在收起的分组里。
  //
  // ★ 5.2.1 修正：只在**换了一道题**时展开一次。
  //   原依赖是 [sel, groups]，而 groups 随 tree / 下发列表刷新就会换新对象 ——
  //   于是学生"选中 A 组某题 → 折叠 A → 去点 B 组的题"时，这个 effect
  //   又因为 groups 变化跑了一遍，把 A 重新展开（用户反馈的"自动展开"）。
  //   现在用 ref 记住"已经为哪道题展开过"，同一道题不会重复展开，
  //   手动折叠的状态就能保持住。
  const expandedForSel = useRef<number | null>(null);
  useEffect(() => {
    if (sel === null) return;
    if (expandedForSel.current === sel) return;
    expandedForSel.current = sel;
    const g = groups.find((x) => x.questions.some((q) => q.id === sel));
    if (!g) return;
    setOpenKeys((ks) => (ks.includes(g.key) ? ks : [...ks, g.key]));
  }, [sel, groups]);

  // ?q=<题号>：直接选中某道题（回归/截图用；同 ?toast= / ?report=mock 一类钩子）
  const demoQid = useMemo(() => {
    if (typeof window === "undefined") return null;
    const v = Number(new URLSearchParams(window.location.search).get("q"));
    return Number.isFinite(v) && v > 0 ? v : null;
  }, []);
  useEffect(() => {
    if (demoQid) setSel(demoQid);
  }, [demoQid]);

  /* ★ 5.0.2：从「进度」页点某道题跳进来，自动选中该题。 */
  useEffect(() => {
    if (isTeach && progressQid) setSel(progressQid);
  }, [isTeach, progressQid]);

  // ?open=<组key>：展开指定的分组（回归/截图用；同 ?q= 一类钩子）。
  // ★ 为什么需要它：自动化截图时"点开分组"这一步总出问题 ——
  //   点一下页面就重渲染，CDP 的执行上下文随之失效。
  //   用 URL 参数直接进目标状态，截图链路才稳。
  const demoOpen = useMemo(() => {
    if (typeof window === "undefined") return null;
    return new URLSearchParams(window.location.search).get("open");
  }, []);
  useEffect(() => {
    if (!demoOpen) return;
    setOpenKeys((ks) => (ks.includes(demoOpen) ? ks : [...ks, demoOpen]));
  }, [demoOpen]);

  // 拉题目详情
  useEffect(() => {
    if (sel === null) return;
    let alive = true;
    setDetailLoading(true);
    setDetailErr(null);
    (async () => {
      try {
        const d = live ? await A.question(sel) : mockQuestion(sel);
        if (alive) setDetail(d);
      } catch (e) {
        if (!alive) return;
        setDetailErr(e instanceof ApiError ? e.message : "题目加载失败");
        setDetail(null);
      } finally {
        if (alive) setDetailLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [sel, live]);

  /* ★ 5.0.1 讲题接续：显示该班上次讲到哪，支持一键跳回与手动标记。 */
  const [teachProgress, setTeachProgress] = useState<TeachProgress | null>(null);
  const [progressNoteOpen, setProgressNoteOpen] = useState(false);
  const [progressNote, setProgressNote] = useState("");
  const [progressBusy, setProgressBusy] = useState(false);

  const loadTeachProgress = useCallback(async () => {
    if (!isTeach || !progressKlass) return;
    try {
      setTeachProgress(await A.teachProgress(progressKlass));
    } catch {
      setTeachProgress(null);
    }
  }, [isTeach, progressKlass, A]);

  useEffect(() => {
    void loadTeachProgress();
  }, [loadTeachProgress]);

  const markProgress = async () => {
    if (!progressKlass || sel === null) return;
    setProgressBusy(true);
    try {
      const r = await A.teachProgressSet({
        klass: progressKlass,
        qid: sel,
        qids: assign.ids?.length ? assign.ids : [sel],
        qtitle: detail?.title || "",
        subject: "",
        note: progressNote.trim(),
      });
      setTeachProgress(r);
      setProgressNoteOpen(false);
      setProgressNote("");
      flash("已记录本班进度");
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "记录进度失败");
    } finally {
      setProgressBusy(false);
    }
  };

  const toggle = (key: string) =>
    setOpenKeys((ks) => (ks.includes(key) ? ks.filter((k) => k !== key) : [...ks, key]));

  const bankOk = health.bank.loaded;
  const total = health.bank.total || tree.total;

  /* ★ 教师机连接状态：以**内核每 5 秒的 /api/help** 为准。
     `profile` 只在启动/登记那一刻读一次 —— 教师端先关后开（或先开学生端、
     后开教师端），徽标就永远停在「未连接」不动（2026-11 机房反馈）。
     内核那边也是按"最近 20 秒有没有真收到回包"判的，不是看地址缓存。 */
  const teacherConnected = help ? help.connected : !!profile?.teacherConnected;
  const teacherStatus =
    help?.status ?? profile?.teacherStatus ?? "未找到教师机（单机模式，做题不受影响）";

  /** 求指教按钮的悬停说明（禁用必须给原因） */
  const helpTitle = help?.ban
    ? "老师已开启「禁止请教」，暂时无法求助。"
    : help?.on
      ? "已向老师求助，再点一次取消"
      : "把你在哪道题上卡住了告诉老师";

  /** 请教老师的题目下拉（按科目分组，默认当前题） */
  const helpGroups = useMemo(
    () =>
      tree.groups.map((g) => ({
        key: g.key,
        name: g.name,
        questions: g.questions.map((q) => ({ id: q.id, title: q.title })),
      })),
    [tree],
  );

  return (
    <div className="relative flex h-full w-full flex-col bg-bg text-ink">
      {/* 顶栏 */}
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-card px-4">
        <div className="flex items-baseline gap-2">
          <span className="text-[15px] font-semibold tracking-tight">
            {isTeach ? "信考讲练教师端 · 讲题" : isOffline ? "信考练习离线版" : "信考讲练学生端"}
          </span>
          <span
            className="tnum text-[12px] text-ink-faint"
            title={`内核 ${health.kernel_version} · API ${health.api_version}`}
          >
            v{__APP_VERSION__}
          </span>
        </div>

        {/* min-w-0 + overflow-hidden：顶栏元素多（1024 宽），徽标区可以被压缩，
            但按钮组永远不被挤扁 —— 宁可徽标少显示一个字，也不能让按钮折行 */}
        <div className="ml-4 flex min-w-0 items-center gap-2 overflow-hidden">
          {bankOk ? (
            <Badge tone="ok">● 题库就绪 · {total} 题</Badge>
          ) : (
            <Badge
              tone="danger"
              title={health.bank.message || "题库没读出来：检查安装目录下「题库」文件夹"}
            >
              ● 题库未加载
            </Badge>
          )}
          {health.drive.mounted ? (
            <Badge tone="brand">练习盘 {health.drive.letter}</Badge>
          ) : (
            <Badge
              tone="muted"
              title="4.0 暂未启用虚拟盘（Z:）：素材在本机工作目录直接打开，操作与判分不受影响"
            >
              练习盘未启用
            </Badge>
          )}
          {!isTeach && !isOffline && (
            <button type="button"
              onClick={() => setTeacherOpen(true)}
              title={teacherStatus}
            >
              <Badge
                tone={teacherConnected ? "ok" : "muted"}
                className="cursor-pointer"
              >
                {teacherConnected ? "教师机 已连接" : "教师机 未连接"}
              </Badge>
            </button>
          )}
          {/* ★ 成绩送达状态独立显示：连接绿 ≠ 成绩到了。
              待补发时给红徽标，连上教师端后 reporter 会自动补发并消失。 */}
          {!isTeach && !isOffline && (help?.pending ?? 0) > 0 ? (
            <Badge
              tone="danger"
              title={`有 ${help?.pending} 条成绩还没送达教师端；已存到本机，连上后自动补发`}
            >
              成绩待补发 {help?.pending}
            </Badge>
          ) : null}
          {!live && <Badge tone="warn">演示数据</Badge>}
        </div>

        <div className="ml-auto flex items-center gap-2">
          {/* 有老师的呼叫时给个显眼的提示（点一下直接弹屏幕正中的通知窗） */}
          {!isTeach && !isOffline && callCount > 0 && (
            <button type="button"
              onClick={() => {
                if (isShell()) {
                  invoke("notice_show").catch(() => {});
                } else {
                  flash("老师发来消息（桌面版里会弹出屏幕正中的通知窗）");
                }
              }}
              title="老师发来消息，点这里打开"
            >
              <Badge tone="danger" className="cursor-pointer">
                老师消息 {callCount}
              </Badge>
            </button>
          )}
          {/* 班级 / 姓名只在状态栏（左下角）显示这一处：
              顶栏再挂一份会让人以为有两套身份，还白占 1024 宽的顶栏空间。*/}

          {/* 求指教：三态跟 3.x 一致 —— 橙=可求助、绿=已求助、灰=老师禁止请教。
              讲题模式没有"老师"，整个按钮不出现（3.x 讲题窗口同样没有）。 */}
          {!isTeach && !isOffline && (
            <Button
              size="sm"
              variant={help?.ban ? "ghost" : help?.on ? "ok" : "warn"}
              disabled={!!help?.ban}
              onClick={toggleHelp}
              title={helpTitle}
            >
              {help?.ban ? "禁止请教" : help?.on ? "已求助（点击取消）" : "求指教"}
            </Button>
          )}

          {isOffline ? (
            <>
              <Badge tone="ok" title="不联网、不连接教师机，成绩只保存在本机">
                离线版 · 不联网
              </Badge>
              <Button size="sm" variant="secondary" disabled={exportBusy}
                onClick={() => void doExport()}>
                {exportBusy ? "导出中…" : "导出成绩"}
              </Button>
            </>
          ) : null}

          <PetMini enabled={!isTeach && !isOffline} onOpen={() => setPetOpen(true)} />
          <Button size="sm" variant="ghost" onClick={openAbout}>
            关于
          </Button>
        </div>
      </header>

      {/* ★ 5.4.0：教师端连接状态 + 四步链路（常驻一行，不弹窗、不挡操作）。
            判分已回到本机，所以"连不上教师端"不再是"不能评分"——
            只是成绩晚一点补交。连接状态取自 /api/help（内核每 5 秒实测）。 */}
      {!isTeach && !isOffline ? (
        <div
          className={cn(
            "flex h-8 shrink-0 items-center gap-3 border-b px-4 text-[12px]",
            teacherConnected
              ? "border-ok/20 bg-ok-soft text-ok"
              : "border-danger/20 bg-danger-soft text-danger",
          )}
        >
          {teacherConnected ? (
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="h-3.5 w-3.5 shrink-0">
              <path d="M5 12.5a10 10 0 0114 0M8.5 16a5 5 0 017 0M12 20h.01" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="h-3.5 w-3.5 shrink-0">
              <path d="M2 8.8a15 15 0 0111-4.8c2.2 0 4.3.5 6.1 1.5M5 12.5a10 10 0 0111.5-1.7M8.5 16a5 5 0 014.8-.6M12 20h.01M2 2l20 20" />
            </svg>
          )}
          <span className="min-w-0 truncate">
            {teacherConnected
              ? `已连接教师端 · ${profile?.host || "自动发现"} · 本机题库 ${total} 题`
              : `教师端暂时连不上（${teacherStatus}） · 判分在本机，成绩恢复后补交`}
          </span>
          <span className="ml-auto flex shrink-0 items-center gap-1 text-[11px] opacity-90">
            {["看题面", "拉素材", "做题", "交卷判分"].map((label, i) => {
              const current = step >= 3 ? 3 : step >= 2 ? 2 : 0;
              return (
                <span
                  key={label}
                  className={cn(
                    "rounded-full px-2 py-0.5",
                    i === current && "bg-card font-semibold",
                    i < current && "opacity-70",
                  )}
                >
                  {i + 1} {label}
                </span>
              );
            })}
          </span>
        </div>
      ) : null}

      {/* 离线提示：不弹窗、不挡操作，只说明"现在看到的是演示数据" */}
      {!loading && !live && (
        <div className="flex h-8 shrink-0 items-center gap-2 border-b border-warn/20 bg-warn-soft px-4 text-[12px] text-ink-sub">
          <span className="text-warn">●</span>
          内核未连接：{error} 当前显示演示数据，接上内核后自动切换为真实题库。
        </div>
      )}

      {/* ★ 5.0.1 讲题接续横幅：换班后一眼看到上次讲到哪 */}
      {isTeach && progressKlass && teachProgress ? (
        <div className="shrink-0 border-b border-brand/20 bg-info px-4 py-2 text-[12px]">
          <div className="flex items-center justify-between gap-3">
            <span className="flex min-w-0 items-center gap-2">
              <span className="shrink-0 font-semibold">{klassLabel(teachProgress.klass)}</span>
              <span className="truncate text-ink-sub">
                上次讲到 <b>{teachProgress.qtitle || `题目 #${teachProgress.qid}`}</b>
                {" "}#{teachProgress.qid}
              </span>
              {teachProgress.note ? (
                <span className="truncate text-ink-faint">· {teachProgress.note}</span>
              ) : null}
              {teachProgress.source === "auto" ? <Badge tone="warn">自动推断</Badge> : null}
            </span>
            <span className="flex shrink-0 gap-1.5">
              <Button size="sm" variant="ghost" onClick={() => setProgressNoteOpen((v) => !v)}>
                标记讲到此处
              </Button>
              <Button size="sm" variant="secondary" onClick={() => setSel(teachProgress.qid)}>
                跳到这题 →
              </Button>
            </span>
          </div>
          {progressNoteOpen ? (
            <div className="mt-2 flex items-center gap-2">
              <input
                value={progressNote}
                onChange={(e) => setProgressNote(e.target.value)}
                placeholder="备注（选填，如：下次从排序继续）"
                className="h-8 min-w-0 flex-1 rounded-[8px] border border-line bg-card px-2 text-[12px]"
              />
              <Button size="sm" variant="primary" disabled={progressBusy || sel === null}
                onClick={() => void markProgress()}>
                {progressBusy ? "保存中…" : "保存"}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* 步骤条 */}
      <div className="flex h-[58px] shrink-0 items-center gap-3 border-b border-line bg-card px-4">
        {(detail?.is_choice
          ? [
              { n: 1, t: "选题" },
              { n: 2, t: "作答" },
              { n: 3, t: "查看结果" },
            ]
          : [
              { n: 1, t: "选题" },
              { n: 2, t: "打开本题" },
              { n: 3, t: isTeach ? "自主评分" : "评分上报" },
            ]
        ).map((x, i) => {
          const st = step > x.n ? "done" : step === x.n ? "current" : "todo";
          return (
          <div key={x.n} className="flex items-center gap-2">
            <span
              className={cn(
                "tnum grid h-6 w-6 place-items-center rounded-full text-[12px] font-semibold",
                st === "done" && "bg-ok text-white",
                st === "current" && "bg-brand text-white",
                st === "todo" && "bg-line text-ink-faint",
              )}
            >
              {st === "done" ? "✓" : x.n}
            </span>
            <span
              className={cn(
                "text-[13px]",
                st === "todo" ? "text-ink-faint" : "font-medium text-ink",
              )}
            >
              {x.t}
            </span>
            {i < 2 && <span className="mx-1 h-px w-10 bg-line-strong" />}
          </div>
          );
        })}
        <span className="ml-4 text-[13px] text-ink-sub">
          {step === 1 &&
            (detail
              ? detail.is_choice
                ? "选一个答案，再点「提交并判分」"
                : "已选好题目，点「打开本题」开始"
              : "先点左侧科目展开，选一道题")}
          {step === 2 &&
            (detail?.is_choice
              ? "选好答案后点「提交并判分」，当场给对错"
              : "已打开本题，做完后保存并关闭文档，再回来点「评分上报」")}
          {step === 3 &&
            (detail?.is_choice
              ? "已判分，可看对错；点「重置本题」能重做"
              : allCorrect
                ? `全对${lastTimeText ? `（用时 ${lastTimeText}）` : ""}，不用再改；想重做点「重置本题」`
                : `已评分${lastTimeText ? `（用时 ${lastTimeText}）` : ""}，点「继续改错」接着改，卷面不会重发`)}
          {step === 3 && !detail?.is_choice && report ? (
            <button
              type="button"
              onClick={() => setReportOpen(true)}
              className="ml-2 rounded-[8px] border border-brand/35 bg-brand-soft px-2.5 py-1 text-[12px] font-medium text-brand-dark transition-colors dur-fast hover:bg-brand/20"
            >
              查看评分明细
            </button>
          ) : null}
        </span>
      </div>

      {/* 主体 */}
      <main className="flex min-h-0 flex-1 gap-4 p-4">
        {/* 左：题库 */}
        <Card className="flex w-[286px] shrink-0 flex-col overflow-hidden">
          <div className="flex items-center gap-2 border-b border-line px-3 py-2.5">
            <span className="text-[13px] font-semibold">题库</span>
            <span className="tnum text-[12px] text-ink-faint">共 {total} 题</span>
            <input
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="搜索题号/关键词"
              className="ml-auto h-7 w-[112px] rounded-[8px] border border-line bg-bg px-2 text-[12px] outline-none placeholder:text-ink-faint focus:border-brand/50"
            />
          </div>

          <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-2 py-2">
            {loading && (
              <div className="space-y-2 p-2">
                {[0, 1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-6 animate-pulse rounded bg-card-alt" />
                ))}
              </div>
            )}

            {!loading && groups.length === 0 && (
              <Empty
                compact
                title={term ? "没有匹配的题目" : "题库里还没有题目"}
                hint={
                  term
                    ? "换个关键词，或清空搜索框看全部科目"
                    : "把上级下发的题库文件夹放进安装目录「题库」，重启软件即可"
                }
              />
            )}

            {groups.map((g) => {
              const color = SUBJ_COLOR[g.key] ?? SUBJ_COLOR.word;
              const opened = term.trim() !== "" || openKeys.includes(g.key);
              /* 讲题多选：整组勾选 / 半选（与 3.x 的父项三态复选框同语义） */
              const groupIds = g.questions.map((q) => q.id);
              const allPicked =
                groupIds.length > 0 && groupIds.every((i) => picked.includes(i));
              const somePicked =
                !allPicked && groupIds.some((i) => picked.includes(i));
              return (
                <div key={g.key} className="mb-1">
                  <button type="button"
                    onClick={() => toggle(g.key)}
                    className={cn(
                      "flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left",
                      opened ? "bg-card-alt" : "hover:bg-card-alt",
                    )}
                  >
                    <span className="h-3.5 w-1 rounded-full" style={{ background: color.main }} />
                    <span className="text-[13px] font-medium">{g.name}</span>
                    {/* 讲题模式：整组勾选（半选显示横杠），与 3.x 的父项复选框一致 */}
                    {isTeach && (
                      <span
                        role="checkbox"
                        aria-checked={allPicked ? "true" : somePicked ? "mixed" : "false"}
                        title={allPicked ? "取消勾选本组" : "勾选本组全部题目"}
                        onClick={(e) => {
                          e.stopPropagation();
                          togglePickGroup(groupIds);
                        }}
                        className={cn(
                          "ml-auto flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[4px] border text-[11px] leading-none",
                          allPicked
                            ? "border-brand bg-brand text-white"
                            : somePicked
                              ? "border-brand bg-brand/15 text-brand"
                              : "border-line-strong bg-card text-transparent",
                        )}
                      >
                        {allPicked ? "✓" : somePicked ? "－" : "✓"}
                      </span>
                    )}
                    <span
                      className={cn(
                        "tnum text-[12px] text-ink-faint",
                        !isTeach && "ml-auto",
                      )}
                    >
                      {g.count}
                    </span>
                    <span className="w-3 text-center text-[11px] text-ink-faint">
                      {opened ? "▾" : "▸"}
                    </span>
                  </button>

                  {opened && (
                    <div className="anim-fade-in mt-1 space-y-0.5 pl-3">
                      {g.questions.map((q) => (
                        <button type="button"
                          key={q.id}
                          onClick={() => setSel(q.id)}
                          className={cn(
                            "flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left transition-colors",
                            sel === q.id
                              ? "bg-brand-soft ring-1 ring-brand/25"
                              : "hover:bg-card-alt",
                          )}
                        >
                          {/* 讲题模式：单选勾选（点方框只勾选，不动"当前打开"） */}
                          {isTeach && (
                            <span
                              role="checkbox"
                              aria-checked={picked.includes(q.id) ? "true" : "false"}
                              title="勾选这道题（可多选，一次下发多道）"
                              onClick={(e) => {
                                e.stopPropagation();
                                togglePick(q.id);
                              }}
                              className={cn(
                                "flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[4px] border text-[11px] leading-none transition-colors",
                                picked.includes(q.id)
                                  ? "border-brand bg-brand text-white"
                                  : "border-line-strong bg-card text-transparent",
                              )}
                            >
                              ✓
                            </span>
                          )}
                          <span
                            className="h-1.5 w-1.5 shrink-0 rounded-full"
                            style={{ background: sel === q.id ? color.main : "#D5DBE8" }}
                          />
                          {/* ★ 题号是题树里**唯一的标识**（题面文字不显示），
                             所以要显眼：13px 半粗 + 深墨色；选中时用品牌色。 */}
                          <span
                            className={cn(
                              "tnum shrink-0 text-[13px] font-semibold",
                              sel === q.id ? "text-brand" : "text-ink",
                            )}
                          >
                            {q.id}
                          </span>
                          {/* ★ 题面文字**不显示**（用户要求：题树里只要 ID）。
                               题干很长（几十字），树里只占位置、看不出区别；
                               需要看题面时点开题目详情面板即可。 */}
                          {/* 成绩列：3.x 题库树右列就是这个百分比（做过才有） */}
                          {q.best != null && (
                            <span
                              className={cn(
                                "tnum ml-auto shrink-0 text-[11px] font-medium",
                                q.best >= 1 ? "text-ok" : "text-danger",
                              )}
                              title={
                                q.best >= 1
                                  ? "本题做过，得分率 100%（满分）"
                                  : "本题做过，最高得分率 " + Math.round(q.best * 100) + "%（未满分）"
                              }
                            >
                              {Math.round(q.best * 100)}%
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </Card>

        {/* 右：题面 */}
        <div className="flex min-w-0 flex-1 flex-col gap-4">
          {/* ★ 5.2.1 下发计时改为「置顶浮窗」（可自由拖动、位置记忆）：
              浮窗到点自己切「时间截止」并保留 5 秒后淡出，不再另弹 toast（避免双重打扰）。
              到点只提示、不锁作答（on_expire=none 是默认口径）。 */}
          {!isTeach && assign.duration_sec && assign.deadline_ts ? (
            <CountdownFloat
              deadline={assign.deadline_ts}
              serverNow={assign.server_now || Date.now() / 1000}
              total={assign.duration_sec}
            />
          ) : null}
          <Card className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <div className="flex items-center gap-2 border-b border-line px-4 py-3">
              <span
                className="rounded-[8px] px-2 py-0.5 text-[12px] font-medium"
                style={{
                  background: (SUBJ_COLOR[detail?.type ?? "word"] ?? SUBJ_COLOR.word).soft,
                  color: (SUBJ_COLOR[detail?.type ?? "word"] ?? SUBJ_COLOR.word).main,
                }}
              >
                {detail?.kind ?? "—"}
              </span>
              <span className="tnum text-[13px] font-semibold">{detail?.id ?? "—"}</span>
              <span className="truncate text-[15px] font-semibold">
                {detail?.title ?? "选择左侧题目查看要求"}
              </span>
              {/* 题面浮窗：浮的就是这一题的题面，所以放在题面卡头部（顶栏 1024 宽放不下）。
                  选择题 / 判断题不显示 —— 它在题面卡里就能作答，浮出来反而挡自己的选项。 */}
              {!detail?.is_choice && (
              <Button
                size="sm"
                variant="ghost"
                className="ml-auto shrink-0"
                onClick={toggleFloat}
                title={
                  isShell()
                    ? "做题时把题面浮在屏幕上，边看边做"
                    : "题面浮窗只能在桌面版里使用"
                }
              >
                {floatOn ? "题面浮窗已开" : "题面浮窗"}
              </Button>
              )}
              <span className="shrink-0 text-[13px] text-ink-sub">
                本题 <b className="tnum text-ink">{detail?.pnt ?? 0}</b> 分
              </span>
            </div>

            <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-5 py-4">
              {detailLoading && (
                <div className="space-y-2">
                  {[0, 1, 2, 3].map((i) => (
                    <div key={i} className="h-4 animate-pulse rounded bg-card-alt" />
                  ))}
                </div>
              )}

              {detailErr && (
                <div className="rounded-[8px] border border-danger/20 bg-danger-soft px-3 py-2 text-[13px] text-ink">
                  题目加载失败：{detailErr}
                </div>
              )}

              {/* 操作失败常驻提示（打开失败 / 判分失败 / 读不到文件）*/}
              {actionErr && (
                <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] leading-6 text-ink">
                  {actionErr}
                </div>
              )}

              {/* 首屏未选题时的空态：不自动选题（与 3.x 一致），这里给个明确的下一步 */}
              {!detailLoading && !detail && !detailErr && (
                <Empty
                  className="h-full"
                  title="从左侧展开科目，点一道题开始"
                  hint="打开题目后会启动 Office；做完保存并关闭，再回到这里点「评分上报」"
                />
              )}

              {!detailLoading && detail && (
                /* 换题 = 视图切换：淡入 + 上浮 6px（180ms）。
                   key 用题号，换题才重播，重新判分不会让整块题面再闪一次。 */
                <div key={detail.id} className="anim-view-in">
                  <div className="whitespace-pre-line text-[13px] leading-[1.7] text-ink">
                    {detail.stem}
                  </div>

                  {/* 选择题 / 判断题：选项就是作答区（3.x 内嵌在题面里作答） */}
                  {detail.is_choice && (
                    <div className="mt-4 space-y-2">
                      {choiceResult && (
                        <div
                          className={cn(
                            /* 判分结果从"没有"变成"有"：上浮进场 180ms，
                               让"我看到结果了"这件事有明确的一次反馈 */
                            "anim-view-in rounded-[8px] border px-3 py-2 text-[13px] leading-6",
                            choiceResult.choice?.right
                              ? "border-ok/25 bg-ok-soft"
                              : "border-danger/25 bg-danger-soft",
                          )}
                        >
                          <div
                            className={cn(
                              "font-semibold",
                              choiceResult.choice?.right ? "text-ok" : "text-danger",
                            )}
                          >
                            {choiceResult.choice?.right ? "回答正确" : "回答错误"}　得分{" "}
                            {choiceResult.got}/{choiceResult.total}
                          </div>
                          <div className="text-ink-sub">
                            你的答案：{choiceResult.choice?.selectedText || "—"}　　正确答案：
                            {choiceResult.choice?.answerText || "—"}
                          </div>
                        </div>
                      )}

                      {detail.options.map(([k, t]) => {
                        const key = String(k).toUpperCase();
                        const isJudge = detail.qtype === "judge";
                        const picked = answer.toUpperCase() === key;
                        const right = (choiceResult?.choice?.answer || "").toUpperCase() === key;
                        const done = !!choiceResult;
                        return (
                          <button type="button"
                            key={k}
                            disabled={done}
                            onClick={() => {
                              setAnswer(key);
                              setStep(2);
                            }}
                            className={cn(
                              "flex w-full items-start gap-2 rounded-[8px] border px-3 py-2 text-left text-[13px] transition-colors",
                              /* 判定后正确项 / 自己选错的那项轻轻落定一次（240ms）：
                                 桌面端没有声音反馈，靠这一下让人确认"结果出来了" */
                              done && (right || picked) && "anim-pop-in",
                              done
                                ? right
                                  ? "border-ok bg-ok text-white"
                                  : picked
                                    ? "border-danger bg-danger text-white"
                                    : "border-line bg-card-alt text-ink-faint"
                                : picked
                                  ? "border-brand bg-brand-soft font-medium text-ink"
                                  : "border-line bg-card hover:border-brand/40 hover:bg-brand-soft/40",
                            )}
                          >
                            {/* 判断题直接显示"正确/错误"，不带 YES/NO 前缀 */}
                            {isJudge ? (
                              <span className="font-semibold">{t}</span>
                            ) : (
                              <>
                                <span className="tnum font-semibold opacity-80">{k}.</span>
                                <span>{t}</span>
                              </>
                            )}
                            {/* 判定后给形状反馈：光靠红绿色，色弱学生和偏色的投影都分不清 */}
                            {done && (right || picked) && (
                              <span className="anim-tick-in ml-auto mt-0.5 shrink-0 text-white">
                                {right ? (
                                  <CheckIcon className="h-4 w-4" />
                                ) : (
                                  <CrossIcon className="h-4 w-4" />
                                )}
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {/* 选中后给一句明确的文字确认（原来只有高亮，感知弱） */}
                  {detail.is_choice && answer && !choiceResult ? (
                    <div className="mt-2 text-[12px] font-medium text-brand-dark">
                      已选 {answer.toUpperCase()}，点「提交并判分」看结果
                    </div>
                  ) : null}

                  {/* 非选择题的选项（题库里偶尔带选项文本）照旧只读展示 */}
                  {!detail.is_choice && detail.options.length > 0 && (
                    <div className="mt-4 space-y-1.5">
                      {detail.options.map(([k, t]) => (
                        <div
                          key={k}
                          className="flex items-start gap-2 rounded-[8px] border border-line px-3 py-2 text-[13px]"
                        >
                          <span className="tnum font-semibold text-ink-sub">{k}.</span>
                          <span>{t}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {detail.steps.length > 0 && (
                    <div className="mt-5">
                      <div className="mb-1.5 flex items-center gap-2">
                        <span className="text-[12px] text-ink-faint">评分点</span>
                        <span className="tnum text-[12px] text-ink-faint">
                          {detail.steps.length} 项
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {detail.steps.map((s, i) => (
                          <span
                            key={i}
                            className="rounded-full bg-card-alt px-2 py-0.5 text-[12px] text-ink-sub"
                            title={s.desc}
                          >
                            {s.desc.length > 18 ? s.desc.slice(0, 18) + "…" : s.desc}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="flex items-center gap-2 border-t border-line bg-card-alt px-4 py-3">
              {/* 按钮一律 shrink-0：右侧提示文案再长，也不能把按钮压到折行 */}
              {detail?.is_choice ? (
                /* 选择题 / 判断题：没有素材可打开，主操作就是「提交并判分」 */
                <>
                  <Button
                    variant="primary"
                    className="shrink-0"
                    disabled={!live || !detail || busy !== "" || !answer || !!choiceResult}
                    title={
                      !answer
                        ? "请先选择一个答案"
                        : choiceResult
                          ? "已判分，点「重置本题」可以重做"
                          : undefined
                    }
                    onClick={() => doGrade(answer)}
                  >
                    {busy === "grade" ? stage || "判分中…" : "提交并判分"}
                  </Button>
                  <Button
                    variant="ghost"
                    className="shrink-0"
                    disabled={!live || !detail || busy !== ""}
                    title={!live ? "内核未连接" : undefined}
                    onClick={() => setResetAsk(true)}
                  >
                    {busy === "reset" ? "正在重置…" : "重置本题"}
                  </Button>
                </>
              ) : (
                <>
                  <Button
                    variant="primary"
                    size="lg"
                    className="shrink-0"
                    disabled={!live || !detail || busy !== "" || (step >= 3 && allCorrect)}
                    title={
                      !live
                        ? "内核未连接，无法打开素材"
                        : step >= 3 && allCorrect
                          ? "本题已全部答对。想重做请点「重置本题」"
                          : step >= 3
                            ? "打开刚才做的那份接着改，不会重新发卷，成绩保留"
                            : undefined
                    }
                    onClick={doOpen}
                  >
                    {busy === "open"
                      ? "正在打开…"
                      : step >= 3
                        ? allCorrect
                          ? "已全对"
                          : "继续改错"
                        : step === 2
                          ? "打开素材"
                          : "打开本题"}
                  </Button>
                  <Button
                    variant="secondary"
                    className="shrink-0"
                    /* 没点过「打开本题」就禁用（用户拍板保留这个行为）：
                       顺序清楚，也避免在还没发卷时去判一份不存在的文件。 */
                    disabled={
                      !live || !detail || busy !== "" || step < 2 || (step >= 3 && allCorrect)
                    }
                    title={
                      step < 2
                        ? "未打开本题，先点「打开本题」"
                        : step >= 3 && allCorrect
                          ? "已全部答对，不需要再评分"
                          : undefined
                    }
                    onClick={() => doGrade()}
                  >
                    {busy === "grade" ? stage || "评分中…" : isTeach ? "自主评分" : "评分上报"}
                  </Button>
                  <Button
                    variant="ghost"
                    className="shrink-0"
                    disabled={!live || !detail || busy !== ""}
                    title={!live ? "内核未连接" : undefined}
                    onClick={() => setResetAsk(true)}
                  >
                    {busy === "reset" ? "正在重置…" : "重置本题"}
                  </Button>
                </>
              )}
              {/* ★ 讲题模式：3.x 讲题窗口的同款两个按钮（讲完一题，让全班就做这一题）。
                  学生端没有这两个按钮 —— 学生是被下发的，不是下发方。 */}
              {isTeach && (
                <>
                  {/* ★ 5.1.1 本轮时长：勾选变化实时算；点开可手改（优先于自动） */}
                  <span className="relative shrink-0">
                    <button
                      type="button"
                      onClick={() => setTimerEdit((v) => !v)}
                      title={
                        "本轮总时长：勾选题目后按题型自动累加（操作题 3 分钟 / 选择判断 2 分钟）。\n" +
                        "点这里可以改成固定时长，改完只对这一次下发有效。"
                      }
                      className={cn(
                        "inline-flex h-7 items-center gap-1.5 rounded-[8px] border px-2.5",
                        "text-[12px] transition-colors dur-fast",
                        customMin === null
                          ? "border-line bg-card text-ink-sub hover:border-brand/40"
                          : "border-brand/40 bg-brand-soft text-brand-dark",
                      )}
                    >
                      <span className="text-[10.5px] text-ink-faint">本轮</span>
                      <b className="tnum">
                        {planSec > 0 ? fmtClock(planSec) : "—"}
                      </b>
                      <span className="text-[10px]">
                        {planSec <= 0 ? "先选题" : customMin === null ? "自动" : "手改"}
                      </span>
                    </button>
                    {timerEdit ? (
                      <>
                        <span
                          className="fixed inset-0 z-[var(--z-sticky)]"
                          onClick={() => setTimerEdit(false)}
                        />
                        <span className="absolute bottom-full right-0 z-[var(--z-inline)] mb-1 block w-[236px] rounded-[10px] border border-line bg-card p-2.5 shadow-[0_10px_28px_rgba(27,34,51,.16)]">
                          <span className="mb-[6px] block text-[10.5px] text-ink-faint">
                            按题型自动 {fmtClock(autoSec)}（{picked.length || (sel ? 1 : 0)} 题）
                          </span>
                          <span className="mb-[6px] flex flex-wrap gap-1">
                            {[5, 10, 15, 20, 30].map((m) => (
                              <button
                                key={m}
                                type="button"
                                onClick={() => {
                                  setCustomMin(m);
                                  setTimerEdit(false);
                                }}
                                className="rounded-[6px] border border-line px-2 py-[2px] text-[11.5px] hover:border-brand/40 hover:text-brand-dark"
                              >
                                {m} 分钟
                              </button>
                            ))}
                          </span>
                          <span className="flex items-center gap-1.5">
                            <input
                              type="number"
                              min={1}
                              max={720}
                              value={customMin ?? ""}
                              placeholder="自定义"
                              onChange={(e) => {
                                const v = Number(e.target.value);
                                setCustomMin(Number.isFinite(v) && v > 0 ? Math.min(720, v) : null);
                              }}
                              className="h-7 w-[92px] rounded-[6px] border border-line px-2 text-[12px] outline-none focus:border-brand"
                            />
                            <span className="text-[11px] text-ink-faint">分钟</span>
                            <button
                              type="button"
                              onClick={() => {
                                setCustomMin(null);
                                setTimerEdit(false);
                              }}
                              className="ml-auto text-[11px] text-brand-dark hover:underline"
                            >
                              恢复自动
                            </button>
                          </span>
                        </span>
                      </>
                    ) : null}
                  </span>
                  <Button
                    variant="primary"
                    className="shrink-0"
                    disabled={
                      !live ||
                      busy !== "" ||
                      assignBusy ||
                      (picked.length === 0 && !detail)
                    }
                    title={
                      !live
                        ? "内核未连接"
                        : "把题目下发给全班：学生端的题目栏只剩这几道题。\n" +
                          "① 在左边题目树里勾选（可勾整组），勾几道就下发几道；\n" +
                          "② 一道没勾时，下发的是当前打开的那道题。\n" +
                          "（下发要经**教师端**转发给局域网里的学生 —— 请确保教师端主界面开着。）"
                    }
                    onClick={() => void doAssign(picked)}
                  >
                    {assignBusy
                      ? "下发中…"
                      : picked.length > 1
                        ? `下发勾选的 ${picked.length} 道题`
                        : "下发本题给全班"}
                  </Button>
                  <Button
                    variant="ghost"
                    className="shrink-0"
                    disabled={!live || assignBusy || assign.ids.length === 0}
                    title="结束下发：学生端题目栏恢复成普通列表"
                    onClick={doUnassign}
                  >
                    结束下发
                  </Button>
                </>
              )}
              {/* min-w-0 + flex-1：提示文案是这一行的"弹性项"，只能是它被截断，
                  不能反过来挤压按钮。完整内容走 title，鼠标悬停可见。 */}
              <span
                title={toastTip ?? toast ?? undefined}
                className={cn(
                  "ml-auto min-w-0 flex-1 truncate text-right text-[12px]",
                  toast ? "text-warn" : "text-ink-faint",
                )}
              >
                {toast ??
                  (detail?.is_choice
                    ? "选择题直接在这里作答，判分当场给对错"
                    : "打开后 Office 会盖住本窗口，可用「题面浮窗」边看边做")}
              </span>
            </div>
          </Card>

          {/* 最近记录（本机成绩库） */}
          <Card className="shrink-0 px-4 py-3">
            <div className="mb-2 flex items-center gap-2">
              <span className="text-[13px] font-semibold">最近记录</span>
              <span className="tnum text-[12px] text-ink-faint">
                {records ? `${records.count} 条` : "本机成绩库"}
              </span>
              <span className="ml-auto text-[12px] text-ink-faint">
                {live ? "本机保存" : "内核未连接"}
              </span>
            </div>

            {records && records.items.length > 0 ? (
              /* 成绩记录：3.x 的成绩统计页是完整列表；4.0 底部这块放不下全量，
                 所以显示最近若干条并可滚动，标题行给出总条数。 */
              <div className="thin-scroll grid max-h-[124px] grid-cols-3 gap-2 overflow-y-auto pr-1">
                {records.items.slice(0, 12).map((r) => (
                  <button type="button"
                    key={`${r.qid}-${r.ts}`}
                    onClick={() => setSel(r.qid)}
                    className="rounded-[8px] border border-line px-2.5 py-2 text-left hover:bg-card-alt"
                  >
                    <div className="tnum flex items-baseline gap-1">
                      <span
                        className={cn(
                          "text-[15px] font-semibold",
                          r.score >= r.total && r.total > 0 ? "text-ok" : "text-ink",
                        )}
                      >
                        {r.score}
                      </span>
                      <span className="text-[12px] text-ink-faint">/ {r.total}</span>
                      <span className="ml-auto text-[12px] text-ink-faint">{r.qid}</span>
                    </div>
                    <div className="mt-1 text-[12px] text-ink-faint">{fmtTs(r.ts)}</div>
                  </button>
                ))}
              </div>
            ) : (
              <div className="rounded-[8px] border border-dashed border-line-strong px-3 py-4 text-center text-[12px] text-ink-faint">
                还没有成绩记录 —— 打开一道题，做完后点「评分上报」
              </div>
            )}
          </Card>
        </div>
        {/* 右：小组竞赛（老师开启时才出现） */}
        {!isOffline && race.on ? <GroupRaceRail race={race} /> : null}
      </main>

      {/* 状态栏 */}
      <footer className="flex h-9 shrink-0 items-center gap-3 border-t border-line bg-card px-4 text-[12px] text-ink-sub">
        {!isTeach && !isOffline && (
          <>
            <span
              onDoubleClick={() => openIdentity("edit")}
              title="双击修改班级和姓名"
              className="cursor-pointer select-none"
            >
              班级：{profile?.klass || "—"}
            </span>
            <span className="text-line-strong">|</span>
            <span
              onDoubleClick={() => openIdentity("edit")}
              title="双击修改班级和姓名"
              className="cursor-pointer select-none"
            >
              姓名：{profile?.student || "—"}
            </span>
            <span className="text-line-strong">|</span>
          </>
        )}
        <span className="flex items-center gap-1">
          <span className={cn("h-1.5 w-1.5 rounded-full", live ? "bg-ok" : "bg-warn")} />
          {live ? (isTeach ? "讲题演示中" : "成绩已保存本机") : "演示数据"}
        </span>
        {/* 本堂积分：每轮下发题全部满分 +1，下课后自动清零 */}
        {!isTeach && !isOffline && points > 0 ? (
          <>
            <span className="text-line-strong">|</span>
            <PointsBadge
              n={points}
              title={`我的本堂积分：${points} 轮下发题全部满分（每轮全对 +1）`}
            />
          </>
        ) : null}
        {/* ★ 老师下发了题 → 说清"只剩这几道"和"做对几道"（3.x 同一口径）。
            讲题形态看到的是"我下发了什么"（教师视角），不是"我被下发"。 */}
        {!isOffline && assign.ids.length > 0 && (
          <>
            <span className="text-line-strong">|</span>
            <span className="text-brand">
              {isTeach
                ? `已下发 ${assign.ids.length} 道题${assign.klass ? ` · ${klassLabel(assign.klass)}` : ""} · 学生端题目栏只剩这几道（顶栏可随时结束，全班做完自动结束）`
                : `老师下发 ${assign.ids.length} 道题（已做对 ${assign.done}/${assign.total}，全部做对后恢复）`}
            </span>
          </>
        )}
        <span className="ml-auto flex items-center gap-3 text-ink-faint">
          <span className="truncate">题库：{tree.bank_name || "未加载"}</span>
          <span>
            内核 {health.api_version}
            {live ? " · 已连接" : " · 未连接"}
          </span>
        </span>
      </footer>

      {/* 评分明细：Drawer（可反复打开、关闭不丢数据），不再是结果 Modal */}
      <Drawer
        open={!!report && reportOpen}
        onClose={() => setReportOpen(false)}
        title="评分明细"
        subtitle={report ? `题 ${report.qid} · ${report.got}/${report.total} 分` : undefined}
        width={620}
        /* 关闭入口移到底部左侧，远离系统标题栏右上角的窗口关闭按钮 */
        footerClose="关闭明细"
      >
        <ReportDialog report={report} live={live} />
      </Drawer>

      {/* 彩蛋：与评分详情完全分开的独立庆祝层 */}
      <CelebrationOverlay
        report={celebrate}
        points={points}
        star={eggStar}
        /* ?egg=mock 评审钩子常驻；真实判分 3.8 秒自动收起 */
        persist={demoEgg}
        onClose={() => { setCelebrate(null); setEggStar(null); }}
      />

      {/* ★ 5.8.9 本轮任务结算：完成=恭喜拿满，未完成=鼓励 + 按比例到的星。
          item 在彩蛋窗开着时一律传 null —— 5.8.7 只用 ref 判断"彩蛋在不在"，
          而 ref 要等渲染提交后才更新：最后一题触发彩蛋、同时轮询刚好取回
          本轮结算时，两个 setState 落在同一批，ref 还是 null，两张卡会同时出现
          （结算卡在彩蛋下面，3.8 秒后彩蛋一收，它已经烧掉一半停留时间）。
          改成渲染层互斥：彩蛋在 → 结算不渲染也不计时；彩蛋收 → 重新计满 7 秒。 */}
      <TaskSettleOverlay item={celebrate ? null : settle} onClose={closeSettle} />

      {/* 登记 / 修改班级姓名（启动必弹；双击班级姓名可改） */}
      {!isOffline && identityOpen && (
        <IdentityDialog
          mode={identityMode}
          klass={profile?.klass ?? ""}
          student={profile?.student ?? ""}
          busy={identityBusy}
          error={identityErr}
          onSubmit={submitIdentity}
          onCancel={() => setIdentityOpen(false)}
          /* 边填边验：内核去问教师机"这个人在名单里吗"（连不上会自动降级放行） */
          onCheck={(kk, nn) => A.checkProfile(kk, nn)}
        />
      )}

      {/* 请教老师 */}
      {!isOffline && helpOpen && (
        <HelpDialog
          klass={profile?.klass ?? ""}
          student={profile?.student ?? ""}
          groups={helpGroups}
          currentId={sel}
          busy={helpBusy}
          error={helpErr}
          onSubmit={submitHelp}
          onCancel={() => setHelpOpen(false)}
        />
      )}

      {/* 重置本题的二次确认（会清掉这道题的成绩记录）*/}
      {resetAsk && detail && (
        <ConfirmDialog
          title="重置本题"
          body={
            "将把本题恢复到初始状态：\n\n" +
            "　· 练习盘上的素材恢复到刚发卷的样子（题库原件不受影响，下次打开自动重发）\n" +
            "　· 本题的成绩记录被清空\n\n" +
            "此操作不可撤销。"
          }
          okText="重置"
          cancelText="取消"
          danger
          onOk={() => {
            setResetAsk(false);
            void doReset();
          }}
          onCancel={() => setResetAsk(false)}
        />
      )}

      {/* 教师机连接设置（点顶栏「教师机」徽标打开）*/}
      {!isOffline && teacherOpen && (
        <TeacherLinkDialog
          status={teacherStatus}
          connected={teacherConnected}
          host={profile?.host ?? ""}
          port={profile?.port ?? 0}
          enabled={profile?.enabled ?? true}
          busy={teacherBusy}
          onSave={saveTeacher}
          onCancel={() => setTeacherOpen(false)}
        />
      )}

      {/* 关于（3.x 的「设置」）*/}
      {petOpen && <PetDialog onClose={() => setPetOpen(false)} />}

      {/* ★ 5.7.0 下发弹窗：推题 + 限时 + 达标奖励一次配完（方案 B） */}
      {assignDlg ? (
        <Modal
          title={`下发给全班 · ${pendingAssignRef.current.length} 道题`}
          subtitle="学生端题目栏只显示这几道；做完全班自动恢复"
          size="M"
          onClose={() => setAssignDlg(false)}
          footer={
            <>
              <Button variant="ghost" onClick={() => setAssignDlg(false)}>取消</Button>
              <Button variant="primary" className="ml-auto" loading={assignBusy}
                disabled={assignBusy} onClick={() => void confirmAssign()}>
                {assignBusy ? "下发中…" : "确认下发"}
              </Button>
            </>
          }
        >
          <div className="space-y-3">
            {/* 限时 */}
            <div>
              <div className="mb-1 flex items-center gap-2">
                <span className="text-[12.5px] font-medium">限时</span>
                <span className="text-[11px] text-ink-faint">
                  按题量自动 {fmtClock(autoSec)}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <button type="button"
                  onClick={() => setDlgMin(null)}
                  className={cn("rounded-[7px] border px-2.5 py-1 text-[12px]",
                    dlgMin === null ? "border-brand bg-brand-soft text-brand-dark" : "border-line text-ink-sub hover:border-brand/40")}>
                  自动
                </button>
                {[0, 5, 10, 15, 20, 30].map((m) => (
                  <button key={m} type="button"
                    onClick={() => setDlgMin(m)}
                    className={cn("rounded-[7px] border px-2.5 py-1 text-[12px]",
                      dlgMin === m ? "border-brand bg-brand-soft text-brand-dark" : "border-line text-ink-sub hover:border-brand/40")}>
                    {m === 0 ? "不计时" : `${m} 分钟`}
                  </button>
                ))}
                <input type="number" min={1} max={720} placeholder="自定义"
                  value={dlgMin ?? ""}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setDlgMin(Number.isFinite(v) && v > 0 ? Math.min(720, v) : 0);
                  }}
                  className="h-7 w-[86px] rounded-[7px] border border-line px-2 text-[12px] outline-none focus:border-brand" />
                <span className="text-[11px] text-ink-faint">分钟</span>
              </div>
            </div>

            {/* 本轮任务奖励（★ 5.8.8：预设星胶囊 + 换算预览，不再让学生/老师心算） */}
            <div className="rounded-[9px] border border-line bg-card-alt p-2.5">
              <div className="mb-1.5 flex items-center gap-2">
                <span className="text-[12.5px] font-medium">本轮任务奖励</span>
                <Badge tone="warn">可选</Badge>
                <span className="text-[11px] text-ink-faint">
                  只统计这批下发的题 · 全对拿满，做对一部分按比例
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {[0, 8, 10, 12, 15, 20].map((s) => (
                  <button key={s} type="button"
                    onClick={() => setDlgStars(s === 0 ? "" : s)}
                    className={cn("h-7 rounded-[7px] border px-2.5 text-[12px] tnum",
                      Number(dlgStars) === s && !(s === 0 && dlgStars === "")
                        ? "border-brand bg-brand-soft text-brand-dark"
                        : "border-line text-ink-sub hover:border-brand/40")}>
                    {s === 0 ? "不发星" : `${s} ★`}
                  </button>
                ))}
                <input type="number" min={0} max={50} placeholder="自定"
                  value={dlgStars}
                  onChange={(e) => setDlgStars(e.target.value === "" ? "" : Number(e.target.value))}
                  className="h-7 w-[64px] rounded-[7px] border border-line px-2 text-center text-[12px] outline-none focus:border-brand"
                  aria-label="本轮总星数" />
                <span className="text-[11px] text-ink-faint">0–50</span>
              </div>
              <div className="mt-2 space-y-1 rounded-[7px] bg-card px-2.5 py-2 text-[10.5px] leading-4">
                {Number(dlgStars) > 0 ? (
                  <>
                    <div className="flex items-center gap-1.5">
                      <span className="w-[86px] shrink-0 text-ink-faint">全对（{pendingAssignRef.current.length} 题）</span>
                      <b className="tnum text-ink">{Number(dlgStars)} ★</b>
                      <span className="text-ink-faint">直接拿满</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="w-[86px] shrink-0 text-ink-faint">对一半</span>
                      <b className="tnum text-ink">
                        {Math.floor((Number(dlgStars) * Math.ceil(pendingAssignRef.current.length / 2)) / Math.max(1, pendingAssignRef.current.length))} ★
                      </b>
                      <span className="text-ink-faint">按 floor(总星 × 全对题数 ÷ 题量)</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="w-[86px] shrink-0 text-ink-faint">全错 / 没交</span>
                      <b className="tnum text-ink">0 ★</b>
                      <span className="text-ink-faint">不扣已有的星</span>
                    </div>
                    <div className="pt-0.5 text-ink-faint">
                      完成或限时到点<b className="text-ink">自动结算进钱包</b>，学生端弹结算窗；单题彩蛋星另算、可叠加。
                    </div>
                  </>
                ) : (
                  "留空 = 只下发题目、不发星。选了星数后，完成或截止时自动结算到账。"
                )}
              </div>
            </div>
          </div>
        </Modal>
      ) : null}

      {aboutOpen && (
        <AboutDialog info={aboutInfo} onClose={() => setAboutOpen(false)} />
      )}
    </div>
  );
}

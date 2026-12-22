import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { TeachProgress } from "@/lib/apiTeacher";
import { Button, Card } from "@/components/ui/kit";
import AboutDialog from "@/components/AboutDialog";
import ConfirmDialog from "@/components/ConfirmDialog";
import Modal from "@/components/Modal";
import HelpDialog from "@/components/HelpDialog";
import IdentityDialog from "@/components/IdentityDialog";
import ReportDialog from "@/components/ReportDialog";
import CeremonyLayer from "@/components/student/CeremonyLayer";
import AssignDialog from "@/components/student/AssignDialog";
import StatusBar from "@/components/student/StatusBar";
import QuestionTree from "@/components/student/QuestionTree";
import RecentRecords from "@/components/student/RecentRecords";
import WrongBookCard from "@/components/student/WrongBookCard";
import QuestionCard from "@/components/student/QuestionCard";
import ActionBar from "@/components/student/ActionBar";
import { subjColor } from "@/lib/subject";
import StepBar from "@/components/student/StepBar";
import TopBar from "@/components/student/TopBar";
import {
  OfflineStrip,
  TeachProgressBanner,
  TeacherLinkStrip,
} from "@/components/student/Strips";
import { useCeremony } from "@/features/student/useCeremony";
import { useAssign } from "@/features/student/useAssign";
import { useGrade } from "@/features/student/useGrade";
import { useQuestionFloat } from "@/features/student/useQuestionFloat";
import { useQuestionHint } from "@/features/student/useQuestionHint";
import Empty from "@/components/ui/Empty";
import { Drawer, useToast } from "@/components/ui/feedback";
import GroupRaceRail from "@/components/GroupRaceRail";
import TeacherLinkDialog from "@/components/TeacherLinkDialog";
import PetDialog from "@/components/PetDialog";
import PetMini from "@/components/PetMini";
import { CheckIcon, CrossIcon } from "@/components/icons";
import { cn } from "@/lib/cn";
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
  type WrongBook,
} from "@/lib/api";
import {
  invoke,
  isShell,
  isTeachWindow,
  hintMarkUsed,
  hintUsedList,
  hintClearUsed,
  hintUnmarkUsed,
} from "@/lib/tauri";
import { teachApi } from "@/lib/api";
import { fmtClock } from "@/components/Countdown";
import CountdownFloat from "@/components/CountdownFloat";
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

/**
 * @param mode "student" = 学生端；"teach" = 教师端讲题窗口。
 *   讲题**不是另一套界面**（矩阵 B02），只是同一套组件换几处呈现：
 *   不登记身份、不求指教、不显示联网状态。
 */
export default function StudentMain({ mode = "student", offline = false, progressKlass = "", progressQid = 0, inClass = true }: { mode?: "student" | "teach"; offline?: boolean; progressKlass?: string; progressQid?: number; inClass?: boolean }) {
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

  /* ---------------- 操作提示 · usedHint 限制状态 ----------------
   * 本轮打开过提示卡的题号集合。作用域：本轮下发 + 本题；新一轮下发清空。
   * 跨 webview：浮窗确认后写入壳集合，这里轮询并入本地镜像，判分前从本地取。 */
  const [usedHintIds, setUsedHintIds] = useState<Set<number>>(new Set());
  const markUsedHint = useCallback((qid: number) => {
    setUsedHintIds((prev) => {
      if (prev.has(qid)) return prev;
      const next = new Set(prev);
      next.add(qid);
      return next;
    });
    void hintMarkUsed(qid).catch(() => {});
  }, []);
  const usedThis = !!detail && usedHintIds.has(detail.id);
  /* 规则1：仅操作题且有提示点才显示入口；未作答（无报告）或满分 → 禁用；失分 → 可点标红 */
  const hintHas = !!detail && !detail.is_choice && (detail.hints?.length ?? 0) > 0;
  const hintLocked = !detail || !report || allCorrect;
  /* 方案 A：报告不再自动弹全屏 Modal，改为「随时可回看」的 Drawer；
     彩蛋独立成庆祝层。两者共用同一份 report，但互不遮挡。 */
  const [reportOpen, setReportOpen] = useState(demoReport);
  const demoEgg =
    typeof window !== "undefined" &&
    new URLSearchParams(window.location.search).get("egg") === "mock";
  /* 彩蛋 + 本轮结算：状态与排队规则搬到 features/student/useCeremony.ts，
     渲染层互斥在 components/student/CeremonyLayer.tsx（见两处文件头注释） */
  const {
    celebrate, setCelebrate, eggStar, setEggStar, settle, closeCelebrate, closeSettle,
  } = useCeremony({ offline: isOffline, demoEgg: demoEgg ? EGG_DEMO_REPORT : null });
  /** 上一次判分的用时文案（底部步骤条要显示，关掉报告窗后也还在） */
  const [lastTimeText, setLastTimeText] = useState("");  const [records, setRecords] = useState<Records | null>(null);
  const [wrongBook, setWrongBook] = useState<WrongBook | null>(null);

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

  /* ---------------- 关于（3.x 的「设置」改名而来）---------------- */
  const [aboutOpen, setAboutOpen] = useState(false);
  const [petOpen, setPetOpen] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [aboutInfo, setAboutInfo] = useState<AboutInfo | null>(null);

  /* 题面浮窗状态由 features/student/useQuestionFloat.ts 持有（见下方调用点） */

  /* 操作失败（打开/判分）时**常驻显示**在题面区的红条。
     3.x 把这类提示写在报告区里，学生看得见；4.0 原来只用 4 秒的 toast，
     一闪而过，学生只看到"没反应"。 */
  const [actionErr, setActionErr] = useState<string | null>(null);

  /* ---------------- 下发的题目（3.x 的 assign）----------------
     老师讲完一题，点「下发本题给全班」→ 学生端题目栏**只显示**这批题。
     内核侧：core/routers/profile.py 的 on_assign 回调在教室呼叫轮询里拿到，
     存到 core/routers/assign.py，再由 GET /api/assign 暴露给前端。 */
  /* 下发状态、勾题、限时、弹窗星数：全在 features/student/useAssign.ts
     （含"失败退避重试 + 区分内核重启"的两段注释，别在本文件重写） */
  const {
    assign, assignBusy, setAssignBusy, picked, setPicked,
    customMin, setCustomMin, timerEdit, setTimerEdit,
    assignDlg, setAssignDlg, dlgMin, setDlgMin, dlgStars, setDlgStars,
    togglePick, togglePickGroup, autoSec, planSec, pendingAssignRef, loadAssign,
  } = useAssign({
    live,
    isOffline,
    isTeach,
    tree,
    sel,
    openQuestion: setSel,
    api: A,
    toastApi,
    warnOnce,
    clearWarn: (k) => {
      warnedRef.current.delete(k);
    },
  });

  /* 新一轮下发（assign.ts 变）→ 清空本轮用过提示卡的记录，本地镜像与壳集合都清。 */
  useEffect(() => {
    setUsedHintIds(new Set());
    void hintClearUsed().catch(() => {});
  }, [assign.ts]);

  /* 并入浮窗入口确认后写入壳的 usedHint 记录（跨 webview 回传）。 */
  useEffect(() => {
    if (!isShell()) return;
    let alive = true;
    const t = window.setInterval(() => {
      hintUsedList()
        .then((ids) => {
          if (!alive || !ids.length) return;
          setUsedHintIds((prev) => {
            const merged = new Set(prev);
            ids.forEach((i) => merged.add(i));
            return merged;
          });
        })
        .catch(() => {});
    }, 1500);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);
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

  /* 错题本只给离线版（联网学生端在看板/教师端有错题页，这里不重复占地方）。 */
  const loadWrongBook = async () => {
    if (!live || !isOffline) return;
    try {
      setWrongBook(await A.wrongBook(200));
    } catch {
      /* 错题本读不到不影响做题，别用 toast 打扰 */
    }
  };

  useEffect(() => {
    loadRecords();
    void loadWrongBook();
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
    /* ★ 6.2.2：还没点「上课」不能下发 —— 先在顶栏点「上课」，选「单班授课」或「混班练习」 */
    if (isTeach && !inClass) {
      toastApi.push({
        message: "还没开始上课",
        detail: "请先在顶栏点「上课」，选择「单班授课」或「混班练习」，再下发题目。",
        tone: "info",
      });
      return;
    }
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

  /* 判分 + 彩蛋星跟踪：整段在 features/student/useGrade.ts（四条不变式写在文件头） */
  const { doGrade } = useGrade({
    live,
    detail,
    isTeach,
    setBusy,
    setStage,
    setActionErr,
    setLastTimeText,
    setChoiceResult,
    setReport,
    setReportOpen,
    setCelebrate,
    setEggStar,
    setStep,
    loadRecords: () => { void loadRecords(); void loadWrongBook(); },
    reloadTree: () => kernel.reload(),
    isHintUsed: (qid: number) => usedHintIds.has(qid),
    toastApi,
    flash,
  });

  const doReset = async () => {
    if (!detail || !live) return;
    const qid = detail.id;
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
      /* 重置等于回炉重做：本题的「看过提示」标记要一起清掉，
         否则判分后按钮还停在「已查看提示」、无法正常再开提示。
         只清本地不行——轮询会把壳里的记录并回来，壳里也要抹掉。 */
      setUsedHintIds((prev) => {
        if (!prev.has(qid)) return prev;
        const next = new Set(prev);
        next.delete(qid);
        return next;
      });
      if (isShell()) void hintUnmarkUsed(qid).catch(() => {});
      flash(r.message);
      loadRecords();
      void loadWrongBook();     // 重置后这道题的成绩清了，错题本要跟着重算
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

  /* ---------------- 题面浮窗（独立 webview，逻辑在 features/student/useQuestionFloat.ts）---------------- */
  const { floatOn, showFloat, toggleFloat } = useQuestionFloat({
    detail,
    usedHint: usedThis,
    hintLocked,
    flash,
  });

  /* 操作提示窗（独立置顶原生窗；逻辑在 features/student/useQuestionHint.ts） */
  const { hintOn, toggleHint } = useQuestionHint({
    detail,
    graded: !!report,
    allCorrect,
    markUsed: markUsedHint,
    flash,
  });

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
      {/* 顶栏：components/student/TopBar.tsx */}
      <TopBar
        isTeach={isTeach}
        isOffline={isOffline}
        live={live}
        appVersion={__APP_VERSION__}
        kernelVersion={health.kernel_version}
        apiVersion={health.api_version}
        bankOk={bankOk}
        bankTitle={health.bank.message || ""}
        totalQuestions={total}
        driveMounted={health.drive.mounted}
        driveLetter={health.drive.letter}
        teacherConnected={teacherConnected}
        teacherStatus={teacherStatus}
        teacherPending={help?.pending ?? 0}
        callCount={callCount}
        helpBan={!!help?.ban}
        helpOn={!!help?.on}
        helpTitle={helpTitle}
        exportBusy={exportBusy}
        onOpenTeacher={() => setTeacherOpen(true)}
        onOpenPet={() => setPetOpen(true)}
        onOpenAbout={() => void openAbout()}
        onToggleHelp={() => void toggleHelp()}
        onExport={() => void doExport()}
        onNotice={() => {
          if (isShell()) {
            invoke("notice_show").catch(() => {});
          } else {
            flash("老师发来消息（桌面版里会弹出屏幕正中的通知窗）");
          }
        }}
      />

      {/* ★ 5.4.0：教师端连接状态 + 四步链路（常驻一行，不弹窗、不挡操作）。
      {/* ★ 5.4.0：教师端连接状态 + 四步链路（常驻一行，不弹窗、不挡操作）。
            判分已回到本机，所以"连不上教师端"不再是"不能评分"——只是成绩晚一点补交。
            连接状态取自 /api/help（内核每 5 秒实测），见 components/student/Strips.tsx */}
      <TeacherLinkStrip
        visible={!isTeach && !isOffline}
        connected={teacherConnected}
        status={teacherStatus}
        host={profile?.host || ""}
        total={total}
        step={step}
      />

      {/* 离线提示：不弹窗、不挡操作，只说明"现在看到的是演示数据" */}
      <OfflineStrip visible={!loading && !live} error={error ?? ""} />

      {/* ★ 5.0.1 讲题接续横幅：换班后一眼看到上次讲到哪 */}
      <TeachProgressBanner
        progress={isTeach && progressKlass ? teachProgress : null}
        noteOpen={progressNoteOpen}
        note={progressNote}
        busy={progressBusy}
        onToggleNote={() => setProgressNoteOpen((v) => !v)}
        onChangeNote={setProgressNote}
        onSave={() => void markProgress()}
        onJump={(qid) => setSel(qid)}
      />

      {/* 步骤条 */}
      {/* 步骤条：components/student/StepBar.tsx */}
      <StepBar
        step={step}
        isChoice={!!detail?.is_choice}
        isTeach={isTeach}
        hasDetail={!!detail}
        allCorrect={allCorrect}
        lastTimeText={lastTimeText}
        canOpenReport={!!report}
        onOpenReport={() => setReportOpen(true)}
      />
      {/* 主体 */}
      <main className="flex min-h-0 flex-1 gap-4 p-4">
        {/* 左：题库 */}
        {/* 左：题库（components/student/QuestionTree.tsx） */}
        <QuestionTree
          total={total}
          term={term}
          onTerm={setTerm}
          loading={loading}
          groups={groups}
          openKeys={openKeys}
          onToggle={toggle}
          sel={sel}
          onSelect={setSel}
          isTeach={isTeach}
          picked={picked}
          onTogglePick={togglePick}
          onToggleGroup={togglePickGroup}
        />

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
          <QuestionCard
            detail={detail}
            loading={detailLoading}
            err={detailErr}
            actionErr={actionErr}
            choiceResult={choiceResult}
            answer={answer}
            onPick={(key) => {
              setAnswer(key);
              setStep(2);
            }}
            floatOn={floatOn}
            onToggleFloat={() => void toggleFloat()}
            hintOn={hintOn}
            hintHas={hintHas}
            hintLocked={hintLocked}
            hintUsed={usedThis}
            onToggleHint={() => void toggleHint()}
            shell={isShell()}
            footer={
              <ActionBar
                isChoice={!!detail?.is_choice}
                isTeach={isTeach}
                live={live}
                busy={busy}
                stage={stage}
                answer={answer}
                graded={!!choiceResult}
                step={step}
                allCorrect={allCorrect}
                tip={toast ?? null}
                tipTitle={toastTip ?? undefined}
                onGrade={(ans) => void doGrade(ans)}
                onOpen={() => void doOpen()}
                onReset={() => setResetAsk(true)}
                onAssign={() => void doAssign(picked)}
                onUnassign={() => void doUnassign()}
                assignBusy={assignBusy}
                assignCount={assign.ids.length}
                hasDetail={!!detail}
                timer={{
                  customMin,
                  setCustomMin,
                  edit: timerEdit,
                  setEdit: setTimerEdit,
                  planSec,
                  autoSec,
                  pickedCount: picked.length || (sel ? 1 : 0),
                }}
              />
            }
          />

          {/* 最近记录（本机成绩库）：components/student/RecentRecords.tsx */}
          <RecentRecords records={records} live={live} onSelect={setSel} />

          {/* 错题本（7.0 离线版）：components/student/WrongBookCard.tsx */}
          {isOffline ? (
            <WrongBookCard book={wrongBook} live={live} onSelect={setSel} />
          ) : null}
        </div>

        {/* 右：小组竞赛（老师开启时才出现） */}
        {!isOffline && race.on ? <GroupRaceRail race={race} /> : null}
      </main>

      {/* 状态栏：components/student/StatusBar.tsx */}
      <StatusBar
        isTeach={isTeach}
        isOffline={isOffline}
        live={live}
        profile={profile}
        points={points}
        assign={assign}
        bankName={tree.bank_name}
        apiVersion={health.api_version}
        onEditIdentity={() => openIdentity("edit")}
      />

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

      {/* 彩蛋 + 本轮任务结算：互斥规则只在 CeremonyLayer 里写一次 */}
      <CeremonyLayer
        celebrate={celebrate}
        eggStar={eggStar}
        settle={settle}
        points={points}
        persist={demoEgg}
        onCloseCelebrate={closeCelebrate}
        onCloseSettle={closeSettle}
      />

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

      {/* ★ 5.7.0 下发弹窗：整段在 components/student/AssignDialog.tsx */}
      <AssignDialog
        open={assignDlg}
        count={pendingAssignRef.current.length}
        autoSec={autoSec}
        minutes={dlgMin}
        setMinutes={setDlgMin}
        stars={dlgStars}
        setStars={setDlgStars}
        busy={assignBusy}
        onClose={() => setAssignDlg(false)}
        onConfirm={() => void confirmAssign()}
      />

      {aboutOpen && (
        <AboutDialog info={aboutInfo} onClose={() => setAboutOpen(false)} />
      )}
    </div>
  );
}

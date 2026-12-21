import { lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { isTauri, request, type EntryKind } from "@/lib/api";

/* ★ 5.2.1 P1-2：画廊三页只在评审时打开，别把它们塞进主包。 */
const StudentMain = lazy(() => import("@/screens/StudentMain"));
const TeacherOverview = lazy(() => import("@/screens/TeacherOverview"));
const TeacherStudents = lazy(() => import("@/screens/TeacherStudents"));
const DesignSystem = lazy(() => import("@/screens/DesignSystem"));
import FloatWindow from "@/components/FloatWindow";
import HintWindow from "@/components/HintWindow";
import NoticeWindow from "@/components/NoticeWindow";
import BootIntro from "@/components/BootIntro";
import { cn } from "@/lib/cn";
import { isFloatWindow, isHintWindow, isNoticeWindow, isTeachWindow } from "@/lib/tauri";
import { Entry } from "@/app/Entry";

type BoardDef = {
  key: string;
  label: string;
  w: number;
  h: number;
  note: string;
  points: string[];
  render: () => ReactNode;
};

const BOARDS: BoardDef[] = [
  {
    key: "student",
    label: "学生端 · 主界面",
    w: 1024,
    h: 768,
    note: "机房最小分辨率 1024×768，不允许横向滚动",
    points: [
      "顶栏四态：环境 / 练习盘 / 教师机连接 / 版本，一眼可判",
      "三步主线保留（选题 → 打开本题 → 评分上报），当前步高亮",
      "题库树保留科目色标识，题号用 id（无前导 0）",
      "主操作「打开本题」每屏唯一，评分与重置为次操作",
    ],
    render: () => <StudentMain />,
  },
  {
    key: "overview",
    label: "教师端 · 概览",
    w: 1366,
    h: 768,
    note: "1366×768 是最常见的教师机分辨率",
    points: [
      "KPI 用 tabular-nums，刷新时不跳动",
      "题目进度 = 已交卷人数，比「平均分」更能反映课堂进度",
      "求助用独立红条置顶，铃铛 + 题目名 + 回复/忽略直达",
      "侧栏保留演示浮窗开关（文字 + 开关），讲题入口独立",
    ],
    render: () => <TeacherOverview />,
  },
  {
    key: "students",
    label: "教师端 · 学生网格",
    w: 1920,
    h: 1080,
    note: "8 列 × 7 行，卡片尺寸固定；1366 下自动降为 7 列",
    points: [
      "卡片固定 92px 高：机号 / 姓名 / 题目 / 分数 / 进度，五行信息不溢出",
      "离线降饱和但不灰到看不清；求助用红边 + 铃铛双编码",
      "详情抽屉 420px：最近提交、薄弱考点、改班级姓名、呼叫按钮分区清楚",
      "呼叫按钮按状态显隐，不把 5 个按钮平铺挤成一行",
    ],
    render: () => <TeacherStudents />,
  },
  {
    key: "ds",
    label: "设计系统",
    w: 1366,
    h: 1120,
    note: "颜色/字号/圆角/阴影全部从 3.x theme.py 派生",
    points: [
      "80% 画面是骨架色，品牌蓝只出现在主操作与当前选中",
      "科目色与 3.x 一字不差，老师换版本没有陌生感",
      "6 态规范：加载 / 空 / 错误 / 离线 / 禁用 / 部分成功",
      "禁用要配 tooltip 说明原因，不直接隐藏功能",
    ],
    render: () => <DesignSystem />,
  },
];

function BoardFrame({ def }: { def: BoardDef }) {
  const [scale, setScale] = useState(1);

  useEffect(() => {
    const calc = () =>
      setScale(Math.min(1, (window.innerWidth - 72) / def.w));
    calc();
    window.addEventListener("resize", calc);
    return () => window.removeEventListener("resize", calc);
  }, [def.w]);

  return (
    <div className="mx-auto" style={{ width: def.w * scale }}>
      <div className="mb-2 flex items-center gap-3">
        <span className="text-[13px] font-semibold text-ink">{def.label}</span>
        <span className="tnum text-[12px] text-ink-faint">
          {def.w} × {def.h}
        </span>
        <span className="text-[12px] text-ink-faint">·</span>
        <span className="text-[12px] text-ink-faint">{def.note}</span>
        {scale < 1 && (
          <span className="tnum ml-auto text-[11px] text-ink-faint">
            缩放 {Math.round(scale * 100)}%
          </span>
        )}
      </div>

      <div
        className="board overflow-hidden rounded-[8px] bg-white"
        style={{ width: def.w * scale, height: def.h * scale }}
      >
        <div
          style={{
            width: def.w,
            height: def.h,
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
        >
          <Suspense fallback={<div className="p-6 text-[13px] text-ink-faint">加载设计稿…</div>}>
            {def.render()}
          </Suspense>
        </div>
      </div>

      <ul className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1">
        {def.points.map((p) => (
          <li key={p} className="flex gap-1.5 text-[12px] leading-5 text-ink-sub">
            <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-brand" />
            {p}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** 设计稿画廊（?board=xxx 可直接定位到某一页；评审与截图用） */
export function Gallery() {
  // 支持 ?board=overview 直接打开某一页：截图评审、给同事发链接都用得上
  const initial = new URLSearchParams(window.location.search).get("board");
  const [active, setActive] = useState(
    BOARDS.some((b) => b.key === initial) ? (initial as string) : BOARDS[0].key,
  );
  const def = BOARDS.find((b) => b.key === active) ?? BOARDS[0];

  const pick = (key: string) => {
    setActive(key);
    const url = new URL(window.location.href);
    url.searchParams.set("board", key);
    window.history.replaceState(null, "", url);
  };

  return (
    <div className="min-h-screen bg-bg pb-16">
      <header className="sticky top-0 z-10 border-b border-line bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-4 px-6">
          <div className="flex items-baseline gap-2">
            <span className="text-[15px] font-semibold">信考讲练 4.0</span>
            <span className="text-[12px] text-ink-faint">界面设计稿 v0.1</span>
          </div>

          <nav className="ml-6 flex items-center gap-1">
            {BOARDS.map((b) => (
              <button type="button"
                key={b.key}
                onClick={() => pick(b.key)}
                className={cn(
                  "rounded-[8px] px-2.5 py-1.5 text-[13px] transition-colors",
                  active === b.key
                    ? "bg-brand-soft font-medium text-brand-dark"
                    : "text-ink-sub hover:bg-card-alt",
                )}
              >
                {b.label}
              </button>
            ))}
          </nav>

          <span className="ml-auto text-[12px] text-ink-faint">
            数据为示意 · 文案取自 3.x 基线
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-[1600px] px-6 pt-5">
        <BoardFrame def={def} />
      </main>
    </div>
  );
}

/**
 * 入口分流：壳里直接进对应界面，浏览器里默认是设计稿画廊。
 *
 * 为什么不在画廊里"覆盖"一个入口，而是整页替换：
 *   画廊是评审工具，不是产品界面。壳（Tauri）启动时应该像 3.x 一样直接是
 *   学生端/教师端，不能让老师先看到一排"设计稿"标签。
 *
 * 启动画面见 components/BootIntro.tsx（3.x 静态 splash.png 的动画版）。
 */

/**
 * 入口分流：壳里直接进对应界面，浏览器里默认是设计稿画廊。
 *
 * 壳的时序是「先建窗口 → 再拉 sidecar → 再 eval 注入 __XK__」，所以首帧时
 * entry 可能还没到。这里最多等 2.5 秒（正常 100ms 内），等不到就按学生端启动，
 * 绝不让用户看到设计稿画廊。
 */
export default function App() {
  /* 题面浮窗：壳开的**第二个原生窗口**（置顶、可拖动）。
     壳用 initialization_script 打上 __XK_FLOAT__ 标记；浏览器里调试用 ?float=1。
     必须在入口分流之前判断 —— 浮窗里没有 entry 注入，等 2.5 秒会白屏。 */
  const params = new URLSearchParams(window.location.search);
  if (isFloatWindow() || params.get("float") === "1") {
    return <FloatWindow />;
  }
  /* 操作提示窗：壳开的第三个独立置顶窗（居中、不抢焦点、压浮窗之上）。
     壳用 initialization_script 打上 __XK_HINT__ 标记；浏览器调试用 ?hint=1。 */
  if (isHintWindow() || params.get("hint") === "1") {
    return <HintWindow />;
  }
  /* 屏幕正中的「通知窗」：5.8.0 起呼叫/指导/奖励都走这个独立置顶窗，
     一次一条、必须处理，替换了旧的「老师的消息」列表窗（CallWindow 5.8.9 已归档）。
     浏览器里调试用 ?notice=1。 */
  if (isNoticeWindow() || params.get("notice") === "1") {
    return <NoticeWindow />;
  }
  /* 讲题窗口：教师端里的**第二个原生窗口**（同一进程、同一内核）。
     界面复用学生端的练习界面，但走讲题模式（不登记身份、不联网报成绩、
     多出「下发本题给全班」）。壳用 initialization_script 打上 __XK_TEACH__ 标记；
     浏览器里调试用 ?teach=1。 */
  if (isTeachWindow() || params.get("teach") === "1") {
    return (
      <div className="h-screen w-screen overflow-hidden">
        <Suspense fallback={null}>
          {/* ★ 2026-11-13：?teach=1 是浏览器调试钩子，以前没传 mode，
              StudentMain 会按学生端跑（判分规则、请求源都不对），
              与真实讲题窗口不一致。补上 mode="teach" 才能复现讲题形态。 */}
          <StudentMain mode="teach" />
        </Suspense>
      </div>
    );
  }
  return <MainApp />;
}

/** 主界面入口分流（学生端 / 教师端 / 讲题 / 设计稿画廊）。 */
function MainApp() {
  const params = new URLSearchParams(window.location.search);
  /* URL 的 ?entry= 优先（浏览器调试）；其次用壳注入 / 刷新后从 sessionStorage
     恢复的入口（api.ts 模块加载时已恢复好）。
     ★ 页面被整页重载后教师端必须还是教师端：以前这里只读 URL，注入丢了就
       等 2.5 秒按 "student" 兜底 → 教师机弹出学生端做题界面，还重播启动动画。 */
  const forced =
    (params.get("entry") as EntryKind | undefined) ??
    (window.__XK__?.entry as EntryKind | undefined);
  const [entry, setEntry] = useState<EntryKind | undefined>(forced);
  const [ready, setReady] = useState<boolean>(!isTauri || !!forced);

  /* 启动过场：5.15s 开始淡出、5.65s 卸载（动画在 boot.css 里按 ~5.6s 排的）。
     定稿方向：动画形式沿用最初那套，但**元素变化必须看得见** ——
     圆环 1.15s 描出 → 对勾等圆环走完再落笔 0.55s → 牌匾上下两条线长出 →
     邮箱字距展开 → 下划线扫过 → 静止停留 1.85s → 淡出。
     不加任何闪烁/呼吸；内核起得慢时停在最后一帧继续等，不会闪出空白页。

     ★ 2026-11-05 修「启动太快看不到动画」：
       旧判断用 `!!forced` 认"这是重载，跳过过场"，但壳的 initialization_script
       在页面脚本**之前**就注入了 window.__XK__，冷启动时 forced 一样非空 ——
       于是冷启动被当成 F5 重载，启动动画一帧都没播。实机启动越快，越必然走到
       这条分支，症状就是"根本来不及显示"。
       现在改用会话级标记区分：同一次运行里 F5 重载不重播（免得像软件重启），
       冷启动则必定完整播一遍。
     另外动画本身加了起播闸门（见 BootIntro / boot.css）：窗口预热期不消耗动画时间。 */
  /* 系统开了「减少动态效果」时（Windows：设置 → 辅助功能 → 视觉效果 → 动画效果 关），
     boot.css 里的动画会被压成 0.01s、直接落到终帧。这时候若还按 5.6 秒等，
     用户就得盯着一张不动的画面干等 5 秒 —— 所以这里把节奏一起缩到 1.2s：
     终帧（产品名 + 邮箱全亮）静置约 1 秒，然后交接主界面。 */
  const reducedMotion =
    typeof window !== "undefined" &&
    !!window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const introHold = reducedMotion ? 1200 : 5150;
  const introEnd = reducedMotion ? 1500 : 5650;

  /* 冷启动才播过场：浏览器调试（非壳）不播，同一次运行的页面重载也不播。 */
  const coldBoot = isColdBoot();
  const showIntro = isTauri && coldBoot;
  const intro = useBootGate(showIntro, introHold, introEnd);

  useEffect(() => {
    if (!isTauri || forced) return;
    let stop = false;
    const tick = () => {
      const e = window.__XK__?.entry as EntryKind | undefined;
      if (e) {
        setEntry(e);
        setReady(true);
        return;
      }
      if (!stop) window.setTimeout(tick, 60);
    };
    tick();
    /* 只有**冷启动且壳注入完全失败**才会走到这里（注入正常时 100ms 内 tick 就 return）。
       刷新页面时 forced 非空、本 effect 直接跳过 —— 教师端不会再被兜底成学生端。 */
    const hard = window.setTimeout(() => {
      if (!stop) {
        setEntry((window.__XK__?.entry as EntryKind) ?? "student");
        setReady(true);
      }
    }, 2500);
    return () => {
      stop = true;
      window.clearTimeout(hard);
    };
  }, [forced]);

  /* 5.10 开机整包同步：过场期间轮询内核进度，内容没就绪就停在过场上等。
     学生端先开机（教师端还没开）时，这里会一直显示"正在等待教师端上线"，
     不提供跳过入口 —— 用上节课的旧题库上课，比多等两分钟更危险。 */
  const [boot, setBoot] = useState<BootProgress | null>(null);
  useEffect(() => {
    if (!showIntro || !isTauri) return;
    let stop = false;
    (async () => {
      let fails = 0;
      const t0 = Date.now();
      while (!stop) {
        try {
          const ctl = new AbortController();
          const timer = window.setTimeout(() => ctl.abort(), 1500);
          const r = await request<BootProgress>("/api/boot/progress", {
            signal: ctl.signal,
          });
          window.clearTimeout(timer);
          if (stop) return;
          setBoot(r);
          fails = 0;
          if (r.ready) return;
        } catch {
          fails += 1;
          /* 内核没起来 / 鉴权失败：连问 6 次都不通就交给原来的兜底逻辑，
             不让过场无限停在一张画面上（主界面会自己报"内核未连接"）。 */
          if (fails >= 6) return;
        }
        if (Date.now() - t0 > 200000) return;
        await new Promise((res) => window.setTimeout(res, fails > 2 ? 1200 : 350));
      }
    })();
    return () => {
      stop = true;
    };
  }, [showIntro]);

  const blocked = showIntro && !!boot && !boot.ready;
  const waitStage = blocked ? bootStageText(boot!) : "";
  const waitDetail = blocked ? bootDetailText(boot!) : "";

  /* 动画没播完（或内核还没就绪）就先停留在过场画面上。
     ready 之后才允许淡出 —— 内核慢的时候停在终帧等待，不会闪一帧空白。 */
  if (showIntro && (!intro.done || !ready || blocked))
    return (
      <BootIntro
        exiting={intro.exiting && ready && !blocked}
        percent={boot?.content ? boot.content.percent : null}
        stage={waitStage}
        detail={waitDetail}
      />
    );
  if (entry) return <Entry entry={entry} />;
  return <Gallery />;
}

/* ------------------------------------------------------------------
   启动过场闸门

   目标：**启动动画至少完整播放一次**之后，才把画面交给主界面。
   旧实现是 setTimeout 固定 5.65s，看似"等够了"，但有两个坑：
     1. 冷启动被误判成重载 → 直接跳过（见 MainApp 里的注释）；
     2. 窗口从创建到 WebView 画出第一帧有预热期，CSS 动画在这段时间已经跑掉了，
        用户看到的只是后半段。

   所以这里不再用墙钟，而是累计「窗口可见」的时长：
     · 只在 document.visibilityState === "visible" 时推进；
     · 最小化 / 切到后台时 rAF 会被浏览器挂起，hidden 期间不计时；
     · 单帧最多计 100ms —— 掉帧或从后台回来时不会一次跳掉一大段。
   动画侧的 animation-play-state 也做了同样的暂停，两边节奏对齐。
   ------------------------------------------------------------------ */
function useBootGate(enabled: boolean, holdMs: number, endMs: number) {
  const [exiting, setExiting] = useState(!enabled);
  const [done, setDone] = useState(!enabled);

  useEffect(() => {
    if (!enabled) return;
    let acc = 0;
    let last = performance.now();
    let raf = 0;
    let stopped = false;

    /* 从后台切回来时重置基准，避免把隐藏时长算进累计 */
    const reset = () => {
      last = performance.now();
    };

    const step = (now: number) => {
      if (stopped) return;
      const dt = Math.min(now - last, 100);
      last = now;
      if (document.visibilityState !== "hidden") acc += dt;
      if (acc >= holdMs) setExiting(true);
      if (acc >= endMs) {
        setDone(true);
        return;
      }
      raf = requestAnimationFrame(step);
    };

    raf = requestAnimationFrame(step);
    document.addEventListener("visibilitychange", reset);
    return () => {
      stopped = true;
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", reset);
    };
  }, [enabled, holdMs, endMs]);

  return { exiting, done };
}

/* ------------------------------------------------------------------
   5.10 启动同步进度

   内核在后台线程里找教师端、拉整包题库；前端只读它的状态，不改写。
   状态字段与 src/content_sync.py 的 status() 一一对应。
   ------------------------------------------------------------------ */
type BootProgress = {
  ok: boolean;
  mode: string;
  offline: boolean;
  bank: { loaded: boolean; status?: string; name?: string; total?: number };
  content: null | {
    phase: string;
    percent: number;
    done: boolean;
    degraded?: boolean;
    message?: string;
    teacher?: string;
    port_ok?: boolean;
    attempts?: number;
    waited_ms?: number;
    remote?: string;
  };
  ready: boolean;
};

/* 只报"用户能判断的信息"：在找谁、找没找到、等了多久、试了几次。
   刻意不给「跳过/先用旧题库」入口 —— 用过期题库上课比多等一会儿更糟。 */
function bootStageText(b: BootProgress): string {
  const c = b.content;
  if (!c) return b.bank.loaded ? "正在进入课堂…" : "正在载入题目…";
  switch (c.phase) {
    case "idle":
      return "正在准备课堂内容…";
    case "discover":
      return "正在查找教师端…";
    case "waiting":
      return "正在等待教师端上线…";
    case "manifest":
      return "正在检查题目版本…";
    case "download":
      return `正在下载题目 ${c.percent ?? 0}%`;
    case "unpack":
      return "正在更新题目…";
    case "reload":
      return "正在载入题目…";
    case "error":
      return "更新没成功，稍后自动重试…";
    default:
      return c.message || "正在准备题目…";
  }
}

function bootDetailText(b: BootProgress): string {
  const c = b.content;
  if (!c) return "";
  const bits: string[] = [];
  if (c.teacher) {
    bits.push("教师机 " + c.teacher);
    bits.push(c.port_ok ? "已连上" : "连上了，但内容服务没响应");
  } else {
    bits.push("暂未连上教师端");
  }
  bits.push("已等 " + Math.max(0, Math.round((c.waited_ms ?? 0) / 1000)) + " 秒");
  if (c.attempts) bits.push("第 " + c.attempts + " 次尝试");
  bits.push("请联系老师确认教师端已开课");
  return bits.join(" · ");
}

/* ------------------------------------------------------------------
   冷启动判定

   壳把 window.__XK__ 注入得很早（initialization_script），所以"有没有 entry"
   无法区分冷启动和页面重载。改用 sessionStorage 标记：
     · 冷启动（新进程）：没有标记 → 播过场，并立刻打标记；
     · 同一次运行里 F5 / 崩溃恢复：有标记 → 不重播，直接回主界面。
   结果缓存在模块变量里 —— 即便 React 严格模式把 useState 初始化函数跑两遍，
   也不会第二次读到"已有标记"而误判成重载。
   ------------------------------------------------------------------ */
const COLD_BOOT_KEY = "xk.coldboot.v1";
let COLD_BOOT: boolean | null = null;

function isColdBoot(): boolean {
  if (COLD_BOOT !== null) return COLD_BOOT;
  if (typeof window === "undefined") return (COLD_BOOT = false);
  try {
    if (sessionStorage.getItem(COLD_BOOT_KEY)) {
      COLD_BOOT = false;
    } else {
      sessionStorage.setItem(COLD_BOOT_KEY, "1");
      COLD_BOOT = true;
    }
  } catch {
    /* 存储被禁用（隐私模式）：当作冷启动，宁可多播一次也不要吞掉动画 */
    COLD_BOOT = true;
  }
  return COLD_BOOT;
}

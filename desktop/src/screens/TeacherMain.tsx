/* 教师端主界面（4.0）。
 *
 * 与 3.x 的 src/teacher/ui6.py 对应：
 *   侧栏（C01）· 顶栏（C02/C17/C18）· 五个页面（概览/学生/排名/错题/设置）
 *
 * ★ 数据全部来自内核 /api/teacher/*（3.x 的 TeacherDB），前端不自己算统计口径。
 * ★ 空态、禁用、提示文案都照 3.x 的口径来 —— 老师换版本不该看到陌生的界面。
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLiveEvents } from "@/lib/live";
import { POLL, usePolling } from "@/lib/poll";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import Modal from "@/components/Modal";
import ConfirmDialog from "@/components/ConfirmDialog";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Popconfirm, useDraft, useToast } from "@/components/ui/feedback";
import Countdown from "@/components/Countdown";
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";
import { ApiError } from "@/lib/api";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import {
  CLASS_MAX,
  classError,
  normalizeClassText,
  normalizeSeatText,
  parseSeatText,
  type SeatParse,
} from "@/lib/sessionRules";
import { invoke, isShell } from "@/lib/tauri";
import type {
  TeacherAssign,
  TeacherCall,
  TeacherNet,
  TeacherOverview,
  TeacherStudent,
  SessionPreflight,
} from "@/lib/apiTeacher";
import OverviewPage from "@/screens/teacher/OverviewPage";
import StudentsPage from "@/screens/teacher/StudentsPage";
import WrongPage from "@/screens/teacher/WrongPage";
import SettingsPage from "@/screens/teacher/SettingsPage";
import RewardDrawer from "@/components/teacher/RewardDrawer";
import { NavIcon, SidebarToggleIcon, type NavIconName } from "@/components/icons";
import LearnPage from "@/screens/teacher/LearnPage";
import ProgressPage from "@/screens/teacher/ProgressPage";
import PetPage from "@/screens/teacher/PetPage";
import RankPage from "@/screens/teacher/RankPage";
import StudentMain from "@/screens/StudentMain";
import StudentDrawer from "@/components/StudentDrawer";
import { appLabel } from "@/lib/version";
import { dataMaintenanceApi, type DataHealth } from "@/lib/dataMaintenanceApi";

/* ★ 6.2 导航重排：从「上课 / 分析」改成「授课 / 数据」，并把合并页拆开。
 *
 *   授课（课堂进行时一直在点）：学生 · 讲题 · 错题 · 宠物
 *   数据（课前课后看结果）：进度 · 学情 · 排名
 *
 * 为什么把 5.5.0 合起来的「学情」四标签又拆开：合并的本意是少占侧栏位置，
 * 但四件事的动线完全不同 —— 进度是课前查覆盖率，学情是课后看掌握，
 * 排名是横向比。挤在一页里，老师每次都要先点一次标签才看到想看的东西。
 * 宠物则相反：它是上课时给学生发/看的东西，本该在授课组，
 * 5.5.0 因为"只读总览"把它降成标签，实际用起来反而更远。
 */
export type PageKey =
  | "overview" | "students" | "teach" | "wrong" | "pets"
  | "progress" | "learn" | "rank" | "settings";

/** 旧版直达链接（?page=group 等）落到新位置，避免老师收藏的地址变成空白页 */
const LEGACY_PAGE: Record<string, PageKey> = {
  group: "students",
  roster: "students",
  reward: "students",
  pet: "pets",
};

/* 导航分组：概览置顶 → 「授课」组（课堂上真要动手的四项）→ 「数据」组
   （课后横向看的三个视角）→ 设置置底。 */
const NAV_ITEMS: { key: PageKey; label: string }[] = [
  { key: "overview", label: "概览" },
  { key: "students", label: "学生" },
  { key: "teach", label: "讲题" },
  { key: "wrong", label: "错题" },
  { key: "pets", label: "宠物" },
  { key: "progress", label: "进度" },
  { key: "learn", label: "学情" },
  { key: "rank", label: "排名" },
  { key: "settings", label: "设置" },
];
const NAV_TOP: PageKey[] = ["overview"];
const NAV_GROUPS: { title: string; keys: PageKey[] }[] = [
  { title: "授课", keys: ["students", "teach", "wrong", "pets"] },
  { title: "数据", keys: ["progress", "learn", "rank"] },
];
const NAV_BOTTOM: PageKey[] = ["settings"];
const navLabel = (k: PageKey) => NAV_ITEMS.find((n) => n.key === k)?.label ?? k;

/* ★ 5.10.0：侧栏不再标「Beta」。那三个字母的意思是"功能还可能变"，
   但错题与学情已经连着几个版本天天在上课用，标着反而像没做完。
   功能还没定型的提示改在页面内用一句话说明，不在导航上挂状态。 */

/** 侧栏单个导航项：选中态在左侧加 3px 品牌竖条（本次改造新增）。 */
function NavButton({
  pageKey,
  label,
  active,
  collapsed,
  onSelect,
}: {
  pageKey: PageKey;
  label: string;
  active: boolean;
  collapsed: boolean;
  onSelect: (k: PageKey) => void;
}) {
  return (
    <button type="button"
      data-nav-key={pageKey}
      onClick={() => onSelect(pageKey)}
      aria-label={label}
      aria-current={active ? "page" : undefined}
      className={cn(
        "relative flex h-9 w-full items-center rounded-[8px] text-[13px] text-left transition-colors duration-200 motion-reduce:transition-none",
        collapsed ? "justify-center gap-0 px-0" : "gap-2.5 px-3",
        active ? "bg-nav-active font-medium text-white" : "hover:bg-nav-hover",
      )}
    >
      <NavIcon
        name={pageKey as NavIconName}
        className={cn(
          "h-4 w-4 shrink-0 transition-opacity duration-200",
          active ? "opacity-100" : "opacity-75",
        )}
      />
      <span
        className={cn(
          "min-w-0 overflow-hidden whitespace-nowrap transition-[max-width,opacity,transform] duration-200 ease-out motion-reduce:transition-none",
          collapsed
            ? "max-w-0 -translate-x-1 opacity-0"
            : "max-w-[120px] translate-x-0 opacity-100",
        )}
      >
        {label}
      </span>
    </button>
  );
}

/** 侧栏主题切换图标：深色时给太阳（切回浅色），浅色时给月亮。 */
function ThemeIcon({ dark, className }: { dark: boolean; className?: string }) {
  if (dark) {
    return (
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" className={className} aria-hidden>
        <circle cx="8" cy="8" r="2.5" />
        <path d="M8 1.6v1.6M8 12.8v1.6M1.6 8h1.6M12.8 8h1.6M3.5 3.5l1.1 1.1M11.4 11.4l1.1 1.1M12.5 3.5l-1.1 1.1M4.6 11.4l-1.1 1.1" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" className={className} aria-hidden>
      <path d="M13.2 9.7A5.4 5.4 0 0 1 6.3 2.8 5.8 5.8 0 1 0 13.2 9.7Z" />
    </svg>
  );
}

/** 3.x 的自动刷新间隔（秒） */

/* ★ 4.3.1「课堂主线」：学生端那条是「做题三步」，教师端不能照抄 ——
   老师的一堂课是一条**周期**：上课选班 → 讲题下发 → 看进度讲评 → 下课归档。
   只做状态指示 + 下一步提示（与学生端步骤条同构、不可点），不新增按钮，
   免得和顶栏的「上课 / 下发中 / 下课」胶囊重复、也免得误触下课。 */
const MAINLINE = [
  { n: 1, t: "上课选班" },
  { n: 2, t: "讲题 · 下发" },
  { n: 3, t: "看进度 · 讲评" },
  { n: 4, t: "下课归档" },
] as const;

const MAINLINE_HINT: Record<number, string> = {
  1: "点右上角「上课」填班级与节次（用过的班级会记住），开始这一堂课",
  2: "进「讲题」页勾题下发；顶栏随时可「结束下发」",
  3: "学生卡看「全对 N/M」「本堂作答 x/N」与绿边完成态，排名 / 错题页讲评",
  4: "本轮已收尾，点「下课」把三份归档存进「课堂记录」并重置",
};

/* ★ 4.3.2 上课班级簿。
   原来「上课」弹窗只有一个下拉，选项来自成绩库里出现过的班级；可下课归档
   会清空成绩表，于是每堂课上课前下拉必然是空的 —— 上课恰恰发生在数据产生
   之前，这是先有鸡还是先有蛋。现在：
     ① 班级可以直接打字输入（第一次用也能上课）；
     ② 用过的班级存内核 flags（跨下课保留）+ 本机 localStorage（换库兜底）；
     ③ 下次点一下候选即可，还能把输错的班级从候选里移除。 */
const SESSION_BOOK_KEY = "xk.teacher.sessionbook.v1";
/* ★ 4.3.3 多记一个「机号范围」：上课时填一次，下一堂课自动带出来。
   它是「未签到机位」的分母 —— 学生端根本没开 / 没登记 / 断网的人，
   成绩表与 seen 里都不会出现，只能靠座位表发现。 */
type SessionBook = {
  klasses: string[];
  labels: string[];
  hidden: string[];
  seats: string[];
};

function readSessionBook(): SessionBook {
  const empty: SessionBook = { klasses: [], labels: [], hidden: [], seats: [] };
  try {
    if (typeof localStorage === "undefined") return empty;
    const v = JSON.parse(localStorage.getItem(SESSION_BOOK_KEY) || "{}");
    const strs = (x: unknown): string[] =>
      Array.isArray(x) ? x.filter((s): s is string => typeof s === "string" && !!s.trim()) : [];
    return {
      klasses: strs(v?.klasses).slice(0, 20),
      labels: strs(v?.labels).slice(0, 12),
      hidden: strs(v?.hidden).slice(0, 60),
      seats: strs(v?.seats).slice(0, 6),
    };
  } catch {
    return empty;
  }
}

function writeSessionBook(b: SessionBook): SessionBook {
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(SESSION_BOOK_KEY, JSON.stringify(b));
    }
  } catch { /* 隐私模式禁写不影响上课 */ }
  return b;
}

/** 把一次用过的班级 / 节次顶到最前，去重、限量。 */
function pushSessionValue(
  b: SessionBook, key: "klasses" | "labels" | "seats", value: string, max: number,
): SessionBook {
  const v = value.trim();
  if (!v) return b;
  const hidden = key === "klasses" ? b.hidden.filter((x) => x !== v) : b.hidden;
  return writeSessionBook({
    ...b,
    [key]: [v, ...b[key].filter((x) => x !== v)].slice(0, max),
    hidden,
  });
}

/** 合并多个名单并去重，保持传入顺序（班级簿优先于成绩库）。 */
function mergeNames(...lists: (string[] | undefined)[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const list of lists) {
    for (const raw of list || []) {
      const v = (raw || "").trim();
      if (v && !seen.has(v)) { seen.add(v); out.push(v); }
    }
  }
  return out;
}

/* ---------------- 上课弹窗：输入归一化 / 机号预览（5.2.1） ----------------
   口径与内核 src/validate.py、TeacherDB.parse_seats() 对齐：
   · 班级全角数字直接转半角、去空白，最长 6 位；
   · 机号 1~99，支持 1-56、01,03,05-12，超过 99 截到 99 并提示；
   · 机号范围留空 = 不检查未签到，并清掉上一堂的范围。 */
/** 开课前冲突：后端只读检查 + 顶栏当前筛选，统一成一句句可执行提示。 */
function sessionConflicts(p: SessionPreflight | null, targetKlass: string, topKlass: string): string[] {
  if (!p) return [];
  const out: string[] = [];
  const c = p.conflicts;
  if (c.assign) out.push("还有下发中的题（会被结束）");
  if (c.groupMode) out.push("分组模式已开启（会被关闭）");
  if (c.groupRace) out.push("小组竞赛已开启（会被关闭）");
  if (c.deductions) out.push(`${c.deductions} 条课堂扣分（会被清空）`);
  if (c.seenAll || c.reportsAll) {
    out.push(`上一堂残留 ${c.seenAll} 条在座 / ${c.reportsAll} 条作答（不会归档，会串进新课堂）`);
  }
  if (topKlass && targetKlass && topKlass !== targetKlass) {
    out.push(`顶栏当前筛选的是 ${topKlass} 班，与弹窗班级不一致（上课后会强制切到 ${targetKlass} 班）`);
  }
  return out;
}


export default function TeacherMain() {
  const [page, setPage] = useState<PageKey>("overview");
  /* ★ 5.2.1：教师端深浅主题；默认浅色，存 localStorage，切换只改 html[data-theme] */
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    if (typeof document === "undefined") return "light";
    return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("xk.teacher.theme", theme);
    } catch {
      /* 隐私模式 / 存储不可用时只影响记忆，不影响本次主题 */
    }
  }, [theme]);
  /* ★ 5.0.1：从进度页点「去讲题」时带入该班，供讲题页接续横幅显示。 */
  const [progressKlass, setProgressKlass] = useState("");
  const [progressQid, setProgressQid] = useState(0);
  /* 学情页「看错题」带过来的热点过滤；离开错题页自动清空，避免下次点错题还停在上次热点。 */
  const [wrongHotspot, setWrongHotspot] = useState("");
  useEffect(() => {
    if (page !== "wrong") setWrongHotspot("");
  }, [page]);
  const [navCollapsed, setNavCollapsed] = useState(false);
  /* 5.3.2：宠物发奖励统一弹窗，null=关闭，字符串=预选学生 */
  /* ★ 5.5.3 统一发放：整个教师端只有一个「发礼包」抽屉。
   *   null = 关闭；[] = 打开不预选；["张三",...] = 打开并预选这些人。
   *   原来还有一条「宠物补偿弹窗」的旁路（只能改钱包、不发礼包卡），已合并进来。 */
  const [rewardPreset, setRewardPreset] = useState<string[] | null>(null);
  /* ★ 5.2.1：单个滑动选中条。只动 transform，不动 top/height；
     折叠侧栏、组标题、主题按钮都会改变按钮的 offsetTop，所以要重新量。 */
  const navInnerRef = useRef<HTMLDivElement | null>(null);
  const [navIndicatorY, setNavIndicatorY] = useState<number | null>(null);
  useLayoutEffect(() => {
    const measure = () => {
      const root = navInnerRef.current;
      if (!root) return;
      const el = root.querySelector<HTMLElement>(`[data-nav-key="${page}"]`);
      if (!el) {
        setNavIndicatorY(null);
        return;
      }
      setNavIndicatorY(el.offsetTop + Math.max(0, (el.offsetHeight - 24) / 2));
    };
    measure();
    const raf = requestAnimationFrame(measure);
    let ro: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined" && navInnerRef.current) {
      ro = new ResizeObserver(measure);
      ro.observe(navInnerRef.current);
    }
    return () => {
      cancelAnimationFrame(raf);
      ro?.disconnect();
    };
  }, [page, navCollapsed]);

  /* ?page=<键>：直接打开某个页面（回归/截图用；同学生端的 ?q= 一类钩子） */
  useEffect(() => {
    if (typeof window === "undefined") return;
    const v = new URLSearchParams(window.location.search).get("page");
    if (v) {
      // 5.5.0：旧链接（?page=group / rank / pets ...）落到合并后的新页面
      const k = NAV_ITEMS.some((n) => n.key === v)
        ? (v as PageKey)
        : LEGACY_PAGE[v];
      if (k) setPage(k);
    }
  }, []);

  /* ---------------- 授课班与页内范围 ----------------
   * 6.2：顶栏的两个全局筛选撤了，`klass` 只剩一个含义 —— **当前授课班**
   * （上课时定为所开班级，下课时清空）。数据页各自的查看范围放在页内，
   * 不再共用一个全局状态。`days` 仍在这里统一取，供各页范围条用。 */
  const [klass, setKlass] = useState("");
  const [demo, setDemo] = useState(false);
  const [classes, setClasses] = useState<string[]>([]);
  const [days, setDays] = useState<string[]>([]);
  /** 上课常用班级 / 节次的本机名单（后端班级簿之外的兜底） */
  const [book, setBook] = useState<SessionBook>(() => readSessionBook());
  /** 上课弹窗的班级候选：本机最近用 → 内核班级簿/成绩库，过滤掉已移除的 */
  const klassOptions = useMemo(
    () => mergeNames(book.klasses, classes).filter((k) => !book.hidden.includes(k)),
    [book.klasses, book.hidden, classes],
  );

  /* ---------------- 数据 ---------------- */
  const [overview, setOverview] = useState<TeacherOverview | null>(null);
  const [students, setStudents] = useState<TeacherStudent[]>([]);
  /* ★ 4.3.3 本堂达标线 / 未签到机位（由 /students 一次带回） */
  const [classGoal, setClassGoal] = useState(0);
  /** 教师机当前时间（随 /teacher/assign 一起回来）—— 倒计时靠它算时钟偏移 */
  const [assignNow, setAssignNow] = useState(0);
  const [autoGoal, setAutoGoal] = useState(true);
  const [unsignedSeats, setUnsignedSeats] = useState<number[]>([]);
  const [seatMax, setSeatMax] = useState(0);
  const [calls, setCalls] = useState<TeacherCall[]>([]);
  const [net, setNet] = useState<TeacherNet | null>(null);
  const [banHelp, setBanHelp] = useState(false);
  /* ★ 审计 P1：两个异步顶栏动作加提交互斥，连点不会重复开窗 / 重复写库 */
  const [banBusy, setBanBusy] = useState(false);
  const [teachOpenBusy, setTeachOpenBusy] = useState(false);
  /** 当前下发的题（老师从讲题窗口下发，主界面要能看见、也要能结束） */
  const [assign, setAssign] = useState<TeacherAssign | null>(null);
  const [assignBusy, setAssignBusy] = useState(false);
  /** 本堂是否下发过（课堂主线第 2 步是否已完成；下课重置） */
  const [issued, setIssued] = useState(false);
  useEffect(() => {
    if (assign) setIssued(true);
  }, [assign]);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  /* ★ 7.2.2 数据防呆：开机自检 —— 当前库是不是被换成了新库/空的（对比最近备份）。
     只提示、不自动改：查明原因前由老师点「从这份备份恢复」（二次确认后才动库）。 */
  const [health, setHealth] = useState<DataHealth | null>(null);
  const [healthIgnored, setHealthIgnored] = useState(false);
  const [restoreAsk, setRestoreAsk] = useState(false);
  const [restoreBusy, setRestoreBusy] = useState(false);
  const loadHealth = useCallback(async () => {
    try {
      setHealth(await dataMaintenanceApi.health());
    } catch {
      /* 内核没起来时顶栏已有提示，自检静默 */
    }
  }, []);
  useEffect(() => {
    void loadHealth();
    const t = window.setInterval(() => void loadHealth(), 10 * 60 * 1000);
    return () => window.clearInterval(t);
  }, [loadHealth]);

  /* ---------------- 抽屉（学生详情）---------------- */
  const [drawer, setDrawer] = useState<TeacherStudent | null>(null);
  /* ★ 5.0.0：从学情页下钻直接开「学情」tab，其它入口仍是「档案」。 */
  const [drawerTab, setDrawerTab] = useState<"档案" | "学情">("档案");

  const filter: TeacherFilter = useMemo(
    () => ({ klass: klass || undefined, demo }),
    [klass, demo],
  );
  /* 错题页只从这里拿「热点筛选」和演示开关；班级 / 时间由页内范围条自己管 */
  const wrongFilter: TeacherFilter = useMemo(
    () => ({ demo, hotspot: wrongHotspot || undefined }),
    [demo, wrongHotspot],
  );

  /* 课堂状态：上课中才有扣分记录（下课即导出并清空）。
     ★ 4.2.3 上课要**选班级**：本堂课教师端只处理这个班 ——
       筛选锁定到该班、下发只发给该班学生；下课后一切回到初始状态。 */
  const [inClass, setInClass] = useState(false);
  const [sessionKlass, setSessionKlass] = useState("");
  /** ★ 6.2.2 授课模式：false = 单班授课（锁班）；true = 混班练习（不锁班，全机房任何班都能登记） */
  const [sessionMixed, setSessionMixed] = useState(false);
  /* 上课弹窗：班级 + 节次 + 机号范围（4.3.3） */
  const [sessionOpen, setSessionOpen] = useState(false);
  /** 下课归档不可逆，必须先过 Modal 确认 */
  const [sessionEndOpen, setSessionEndOpen] = useState(false);
  /* 上课弹窗的班级 / 节次 / 机号范围：草稿自动保存，关掉再开不丢 */
  const [sessionForm, setSessionForm, clearSessionDraft] = useDraft(
    "session-start",
    { klass: "", label: "", seats: "", mode: "single" as "single" | "mixed" },
  );
  const [sessionBusy, setSessionBusy] = useState(false);
  const [sessionTouched, setSessionTouched] = useState(false);
  /** 开课前只读检查：名单 / 机号 / 残留数据；弹窗打开且班级合法时自动刷新 */
  const [sessionPreflight, setSessionPreflight] = useState<SessionPreflight | null>(null);
  const [sessionGroupSize, setSessionGroupSize] = useState(11);
  /** 有残留课堂态时先拦一道，确认后才真正上课 */
  const [sessionConflictOpen, setSessionConflictOpen] = useState(false);
  useEffect(() => {
    void (async () => {
      try {
        const r = await teacherApi.deductions();
        setInClass(!!r.session?.started_at);
        setSessionKlass(r.session?.klass || "");
        setSessionMixed(!!r.session?.mixed);
      } catch {
        setInClass(false);
        setSessionKlass("");
        setSessionMixed(false);
      }
    })();
  }, []);

  /* ★ 课中锁班：上课选了班，顶栏班级筛选就跟着锁定（别的班的数据这一堂
     不看）；下课（或内核里session被清）时解除。 */
  useEffect(() => {
    if (inClass && sessionKlass && klass !== sessionKlass) setKlass(sessionKlass);
  }, [inClass, sessionKlass, klass]);

  /* ★ 5.2.1 上课弹窗影响预览：班级 / 机号一改就重算一次（只读）。
     180ms 防抖，避免老师连着打字时把本地内核刷爆；关掉弹窗立刻失效。 */
  useEffect(() => {
    if (!sessionOpen) return;
    const k = normalizeClassText(sessionForm.klass);
    if (!k || !/^[0-9]+$/.test(k) || k.length > CLASS_MAX) {
      setSessionPreflight(null);
      return;
    }
    let alive = true;
    const t = window.setTimeout(() => {
      void Promise.all([
        teacherApi.sessionPreflight(k, sessionForm.seats).catch(() => null),
        teacherApi.layout().catch(() => null),
      ]).then(([p, l]) => {
        if (!alive) return;
        setSessionPreflight(p);
        const size = Number(l?.layout?.groupSize || 0);
        setSessionGroupSize(size >= 1 && size <= 50 ? size : 11);
      });
    }, 180);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [sessionOpen, sessionForm.klass, sessionForm.seats]);

  /* 课堂主线当前步：未上课=1；已上课没下发=2；正在下发=3；本轮收尾=4 */
  const mainlineStep = !inClass ? 1 : !issued ? 2 : assign ? 3 : 4;

  /* 统一走全局可交互 Toast（原来的黑条是 pointer-events-none，不能带撤销/查看动作） */
  const toastApi = useToast();
  const flash = useCallback((msg: string) => {
    toastApi.push({ message: msg, tone: "info" });
  }, [toastApi]);

  /* ★ 7.2.2 数据防呆：从自检给出的那份备份整库恢复（已过 ConfirmDialog 二次确认）。 */
  const doRestoreFromBackup = useCallback(async () => {
    const b = health?.backup;
    if (!b || restoreBusy) return;
    setRestoreBusy(true);
    try {
      const r = await dataMaintenanceApi.restoreBackup(b.name, "RESTORE");
      setRestoreAsk(false);
      setHealthIgnored(true);
      toastApi.push({
        message: `已从 ${new Date(b.ts * 1000).toLocaleString("zh-CN")} 的备份恢复：名单 ${r.roster} 人 · 长期明细 ${r.lessonReports} 条。恢复前的库也另存了一份在备份目录。`,
        tone: "ok",
      });
      await loadHealth();
      await loadRef.current(true);
    } catch (e) {
      toastApi.push({
        message: e instanceof ApiError ? e.message : "从备份恢复失败，原库未动",
        tone: "danger",
      });
    } finally {
      setRestoreBusy(false);
    }
  }, [health, restoreBusy, toastApi, loadHealth]);

  /* ★ 4.3.4 学情页从热力图 / 后进生看板下钻到某个学生：开抽屉的个人学情 tab。
     抽屉要的是 TeacherStudent 形状，这里用班级 + 姓名构造最小可用的占位对象
     （抽屉里基础信息/呼叫操作仍走 /student，学情 tab 走 /diagnosis/student）。 */
  const goProgressTeach = useCallback((k: string, qid?: number) => {
    setProgressKlass(k);
    setProgressQid(qid || 0);
    setPage("teach");
  }, []);

  const openLearnStudent = useCallback(
    (klass: string, student: string) => {
      setDrawerTab("学情");
      setDrawer({
        student,
        klass,
        host: "",
        ip: "",
        lastSeen: 0,
        online: false,
        count: 0,
        rate: 0,
        seconds: 0,
        lastQid: null,
        lastScore: 0,
        lastTotal: 0,
        lastSeconds: 0,
      });
    },
    [],
  );

  /* ---------------- 拉数据 ---------------- */
  /* ★ 防重入：5 秒定时轮询、WS 推送、顶栏「刷新」按钮可能撞在一起。
     没这道闸，一次点击最多叠出 10 个并发请求，而且先跑完的那次会提前把
     「刷新中…」清掉。已经在跑就直接复用那一次的结果。 */
  const inflight = useRef(false);
  /* ★ 5.0.8：事件触发的刷新如果正好撞上轮询在跑，原来会被直接丢掉 ——
     老师刚下发完，界面要等到下一个 5 秒轮询才变，看着像"没生效"。
     现在改成"排队"：正在跑就记一笔，跑完立刻补一次。 */
  const queued = useRef(false);
  const loadRef = useRef<(silent?: boolean) => Promise<void>>(async () => {});
  const load = useCallback(
    async (silent = false) => {
      if (inflight.current) {
        queued.current = true;
        return;
      }
      inflight.current = true;
      if (!silent) setRefreshing(true);
      try {
        /* ★ 5.2.1 P0-4：原来这里 5 秒并发 6 个接口，60 人班每次都很贵。
           内核新增 /dashboard 一次返回同形状数据；子接口失败就地降级，
           不再让 assign 读不到把整屏拖住。 */
        const dash = await teacherApi.dashboard(filter);
        const st = dash.students;
        setOverview(dash.overview);
        setStudents(st.items ?? []);
        setClassGoal(Number(st.goal || 0));
        setAutoGoal(st.autoGoal !== false);
        setUnsignedSeats(Array.isArray(st.unsignedSeats) ? st.unsignedSeats : []);
        setSeatMax(Number(st.seatMax || 0));
        setCalls(dash.calls.items ?? []);
        setNet(dash.net);
        setBanHelp(!!dash.banHelp.on);
        setAssign(dash.assign && dash.assign.ids.length ? dash.assign : null);
        setAssignNow(Number(dash.serverNow || 0));
        setError(null);
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "读不到教师端内核");
      } finally {
        inflight.current = false;
        setLoading(false);
        setRefreshing(false);
        if (queued.current) {
          queued.current = false;
          void loadRef.current(true);       // 补跑被挤掉的那一次
        }
      }
    },
    [filter, klass],
  );
  loadRef.current = load;

  /* ★ 只改了呼叫态的事件（老师点名被确认 / 学生求助）不必重算整屏统计，
     单独拉 /calls 即可 —— 这是 P0-4 降低空闲请求数的第二处。 */
  const loadCallsOnly = useCallback(async () => {
    try {
      const cs = await teacherApi.calls(klass || undefined);
      setCalls(cs.items ?? []);
    } catch {
      /* 下一次整屏刷新会兜回来 */
    }
  }, [klass]);

  /* ★ WS 推送（E07）：学生成绩 / 求助一进来就刷新，不用等 5 秒自动刷新。
     轮询照旧留着 —— WS 断了靠它顶着，两端混跑也靠它。 */
  useLiveEvents((ev) => {
    /* 5.2.1 P0-4：内核事件带 changed 域。只有呼叫变化时走轻量刷新。 */
    const changed = Array.isArray(ev.changed)
      ? (ev.changed as unknown[]).map(String)
      : [];
    if (changed.length === 1 && changed[0] === "calls") {
      void loadCallsOnly();
      return;
    }
    if (ev.type === "teacher_changed") void load(true);
    /* 分组模式 / 竞赛 / 达标线的开关类事件：增量已带数据，这里只触发一次轻量刷新，
       保持多窗口（概览 / 分组页）状态一致；具体开关态由各页面自身 WS 订阅落本地。 */
    else if (
      ev.type === "group_mode" || ev.type === "race" || ev.type === "goal"
      /* ★ 5.0.8：下发一变，「本堂达标线」和「只看未达标 N 人」都要立刻重算。
         原来只能等 5 秒轮询，老师会以为没生效。 */
      || ev.type === "assign"
    ) {
      void load(true);
    }
  });

  /* ★ 5.0.8：切页就刷一次。
     典型场景：在「讲题」页下发 → 切回「分组/学生」页，达标线和未达标人数
     必须已经是新的；不然要干等下一次轮询（最多 5 秒），看着像没生效。 */
  useEffect(() => {
    void load(true);
  }, [page, load]);

  /* 首屏 + 自动刷新（3.x 也是 5 秒一刷） */
  usePolling(() => load(true), POLL.session, { onMount: () => load() });

  /* 班级 / 日期清单 */
  useEffect(() => {
    (async () => {
      try {
        const [c, d] = await Promise.all([
          teacherApi.classes(),
          teacherApi.days(klass || undefined),
        ]);
        setClasses(c.items ?? []);
        setDays(d.items ?? []);
      } catch {
        /* 拿不到清单不影响主界面 */
      }
    })();
  }, [klass]);

  /* ---------------- 动作 ---------------- */
  /* 上课 / 下课。
     · 上课：先弹窗选班级（+可选节次）→ 开始本堂记录，教师端锁定到这个班；
     · 下课：导出扣分 JSON、归档成绩，内核还会清掉下发/竞赛/分组 ——
       前端这边把筛选也复原成"全部"，回到等下一次上课的初始状态。 */
  const doSession = async () => {
    if (!inClass) {
      /* 草稿优先：填过的班级/节次/机号不被默认值覆盖，第一次才带出上堂机号 */
      setSessionForm((f) => ({
        klass: f.klass || klass || "",
        label: f.label || "",
        seats: f.seats || book.seats[0] || "",
        mode: f.mode || "single",
      }));
      setSessionTouched(false);
      setSessionOpen(true);
      return;
    }
    // ★ 2026-11-12 交互规范：归档并清空课堂态不可逆，先 Modal 拦截，
    //   确认按钮写具体动作，不再点一下就执行。
    setSessionEndOpen(true);
  };

  const confirmSessionEnd = async () => {
    try {
      const r = await teacherApi.session("end");
      setInClass(false);
      setSessionKlass("");
      setSessionMixed(false);
      setKlass("");
      setIssued(false);
      toastApi.push({ message: r.message || "本堂课已归档并结束", tone: "ok" });
      void load();
    } catch (e) {
      toastApi.push({
        message: e instanceof ApiError ? e.message : "下课没成功，检查内核是否在运行",
        tone: "danger",
      });
    }
  };

  /** 真正上课：冲突已确认（或本来就没有）才会走到这里。 */
  const startSessionNow = async (k: string, label: string, seats: string, force = false, mixed = false) => {
    setSessionBusy(true);
    try {
      const r = await teacherApi.session("start", {
        klass: k, label, seats, force, mode: mixed ? "mixed" : "single",
      });
      /* 4.3.2：这次用的班级 / 节次进本机名单，下一堂课一键就能选。
         内核的 session_start 也会把班级写进 flags 班级簿，双保险。
         4.3.3 机号范围同样记住（存内核 flags + 本机名单）。 */
      if (k) setBook((b) => pushSessionValue(b, "klasses", k, 20));
      if (label) setBook((b) => pushSessionValue(b, "labels", label, 12));
      if (seats) setBook((b) => pushSessionValue(b, "seats", seats, 6));
      setInClass(true);
      setSessionKlass(mixed ? "" : k);
      setSessionMixed(mixed);
      setIssued(false);
      setKlass(mixed ? "" : k);
      setSessionOpen(false);
      setSessionConflictOpen(false);
      clearSessionDraft();     // 提交成功才清草稿；中途关掉下次接着填
      flash(r.message);
      void load();
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "上课没成功，检查内核是否在运行");
    } finally {
      setSessionBusy(false);
    }
  };

  /* 弹窗里的「开始上课」：先归一化 + 现查一次冲突，确认后才提交。 */
  const submitSessionStart = async () => {
    const mixed = sessionForm.mode === "mixed";
    const label = sessionForm.label.trim();
    if (mixed) {
      // 混班练习：不锁班级、不校验名单/座位，节次可留空
      await startSessionNow("", label, "", false, true);
      return;
    }
    const k = normalizeClassText(sessionForm.klass);
    const seats = normalizeSeatText(sessionForm.seats).trim();
    setSessionTouched(true);
    if (k !== sessionForm.klass) setSessionForm((f) => ({ ...f, klass: k }));
    if (classError(k)) return;

    setSessionBusy(true);
    let latest = sessionPreflight;
    try {
      latest = await teacherApi.sessionPreflight(k, seats);
      setSessionPreflight(latest);
    } catch {
      /* 读不到检查接口不拦上课，只按已缓存的结果（可能为空）判断 */
    } finally {
      setSessionBusy(false);
    }
    const conflicts = sessionConflicts(latest, k, klass);
    if (conflicts.length) {
      setSessionConflictOpen(true);
      return;
    }
    await startSessionNow(k, label, seats, false, false);
  };

  /* 弹窗里的实时影响预览：机号口径和后端 parse_seats 同源，不靠猜。 */
  const seatPreview = useMemo(() => parseSeatText(sessionForm.seats), [sessionForm.seats]);
  const previewClass = normalizeClassText(sessionForm.klass);
  const previewClassError = sessionTouched ? classError(sessionForm.klass) : "";
  const previewConflicts = useMemo(
    () => sessionConflicts(sessionPreflight, previewClass, klass),
    [sessionPreflight, previewClass, klass],
  );

  /** 4.3.3 改本堂达标线；改完立刻静默刷新，学生卡角标跟着变。 */
  const changeGoal = useCallback(
    async (n: number | "auto") => {
      try {
        const r = await teacherApi.setGoal(n);
        setClassGoal(Number(r.goal || 0));
        setAutoGoal(!!r.auto);
        void load(true);
        toastApi.push({
          message: n === "auto" ? "达标线已改为自动跟随下发题数" : `达标线已改为 ${n} 题`,
          tone: "ok",
        });
      } catch (e) {
        flash(e instanceof ApiError ? e.message : "达标线没改成功，检查内核是否在运行");
      }
    },
    [load, flash],
  );

  /** 把输错的班级从候选中移除（本机隐藏 + 内核班级簿一起删） */
  const removeKlass = (k: string) => {
    setBook((b) => writeSessionBook({
      ...b,
      klasses: b.klasses.filter((x) => x !== k),
      hidden: [...b.hidden.filter((x) => x !== k), k].slice(-60),
    }));
    void teacherApi.klassBook("forget", k).catch(() => { /* 离线不影响本机 */ });
    /* 可逆操作：给撤销提示而不是确认框 */
    toastApi.undo(`已从常用班级移除 ${k}`, () => {
      setBook((b) => writeSessionBook({
        ...b,
        klasses: [...b.klasses.filter((x) => x !== k), k],
        hidden: b.hidden.filter((x) => x !== k),
      }));
      void teacherApi.klassBook("add", k).catch(() => {});
    });
  };

  /* 2026-11-12：删掉带 window.prompt 的 doArchive 死代码（全项目无调用）。
     真实的一键归档入口已移到 设置 → 导入记录 → 归档区，走站内 Modal 确认。 */

  /** 结束下发：学生端下一轮轮询就恢复普通题目列表（不用刷新页面）。
   *  ★ 4.2.1 补：以前只有排名页/讲题窗口有入口，而且排名页只在进页面时读一次状态 ——
   *    老师从讲题窗口下发后回到主界面，既看不到"下发中"，也没地方结束。 */
  /** 「+1 分钟」：服务端改 deadline 并广播，前端只负责重拉 */
  const extendTimer = async () => {
    try {
      await teacherApi.assignExtend(60);
      toastApi.push({ message: "已给全班加 1 分钟", tone: "ok" });
      void load(true);
    } catch (e) {
      toastApi.push({
        message: e instanceof ApiError ? e.message : "加时失败",
        tone: "warn",
      });
    }
  };

  const doUnassign = async () => {
    setAssignBusy(true);
    try {
      await teacherApi.clearAssign();
      setAssign(null);
      flash("已结束下发，学生端题目栏恢复成普通列表（5 秒内生效）");
      void load(true);
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "结束下发失败，检查内核是否在运行");
    } finally {
      setAssignBusy(false);
    }
  };

  const toggleBan = async () => {
    if (banBusy) return;
    const next = !banHelp;
    setBanBusy(true);
    try {
      const r = await teacherApi.setBanHelp(next);
      setBanHelp(!!r.on);
      flash(r.on ? "已开启：学生端的「求指教」按钮已禁用" : "已关闭：学生端可以求指教了");
      void load(true);
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "设置失败");
    } finally {
      setBanBusy(false);
    }
  };

  /** 把讲题页弹成独立窗口（B01，4.2.2 前的主形态）。
   *  双屏投影场景：老师把演示窗口拖到投影扩展屏，主窗口留在自己显示器继续看数据。
   *  弹出的窗口与讲题页**同一个数据源**（都读教师内核 assign 表），状态永远一致。 */
  const openTeach = async () => {
    if (teachOpenBusy) return;
    if (!isShell()) {
      flash("独立窗口只能在桌面版里使用");
      return;
    }
    setTeachOpenBusy(true);
    try {
      await invoke("teach_open");
      flash("讲题已弹出为独立窗口：可拖到投影屏，这边随时切回来");
    } catch (e) {
      flash(e instanceof Error ? e.message : "独立窗口启动失败");
    } finally {
      setTeachOpenBusy(false);
    }
  };

  /* 求助未处理的人数（铃铛徽标） */
  const helpCount = useMemo(
    () =>
      calls.filter((c) => c.src === "student" && c.kind === "help" && c.state === "open")
        .length,
    [calls],
  );

  /* 正在被呼叫的学生（点名/指导未结束） */
  const callingCount = useMemo(
    () =>
      calls.filter(
        (c) => c.src === "teacher" && (c.state === "pending" || c.state === "seen"),
      ).length,
    [calls],
  );

  return (
    <div className="flex h-full w-full bg-bg text-ink">
      {/* ------------------------------ 侧栏（C01）------------------------------ */}
      <aside
        className={cn(
          "flex shrink-0 flex-col overflow-hidden bg-nav text-nav-ink transition-[width] duration-300 ease-[cubic-bezier(.22,1,.36,1)] motion-reduce:transition-none",
          navCollapsed ? "w-[56px]" : "w-[200px]",
        )}
      >
        <div className={cn("flex items-center gap-2 pt-4 pb-3", navCollapsed ? "justify-center px-2" : "px-4")}>
          {!navCollapsed ? (
            <div className="min-w-0 flex-1">
              <div className="truncate text-[15px] font-semibold text-white">
                信考讲练
              </div>
              <div className="mt-0.5 overflow-hidden text-[12px] text-nav-ink/70">
                {appLabel("教师端")}
              </div>
            </div>
          ) : null}
          <button type="button"
            onClick={() => setNavCollapsed((v) => !v)}
            title={navCollapsed ? "展开侧栏" : "收起侧栏（只剩图标）"}
            aria-expanded={!navCollapsed}
            aria-controls="teacher-nav"
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] text-[12px] text-nav-ink/70 transition-colors hover:bg-nav-hover hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/25"
          >
            <SidebarToggleIcon collapsed={navCollapsed} className="h-4 w-4" />
          </button>
        </div>

        <nav id="teacher-nav" className="mt-1 flex-1 overflow-y-auto px-2">
          <div ref={navInnerRef} className="relative">
            {navIndicatorY != null ? (
              <span
                aria-hidden
                className="pointer-events-none absolute left-0 top-0 z-10 h-6 w-[3px] rounded-r-[3px] bg-brand shadow-[0_0_10px_rgba(59,130,246,.6)] transition-transform duration-300 ease-[cubic-bezier(.22,1,.36,1)] motion-reduce:transition-none"
                style={{ transform: `translateY(${navIndicatorY}px)` }}
              />
            ) : null}
          {/* 概览：置顶，不归组 */}
          <div className="space-y-0.5">
            {NAV_TOP.map((k) => (
              <NavButton
                key={k}
                pageKey={k}
                label={navLabel(k)}
                active={k === page}
                collapsed={navCollapsed}
                onSelect={setPage}
              />
            ))}
          </div>

          {/* 两个语义分组：上课（进行时）/ 数据（沉淀查看） */}
          {NAV_GROUPS.map((g) => (
            <div key={g.title} className="mt-3">
              <div className="relative mb-1.5 h-4">
                <div
                  className={cn(
                    "absolute inset-x-2 top-1/2 border-t border-white/[0.08] transition-opacity duration-200",
                    navCollapsed ? "opacity-100" : "opacity-0",
                  )}
                />
                <div
                  className={cn(
                    "px-3 text-[10px] font-semibold tracking-[0.14em] text-white/35 transition-opacity duration-200",
                    navCollapsed ? "opacity-0" : "opacity-100",
                  )}
                >
                  {g.title}
                </div>
              </div>
              <div className="space-y-0.5">
                {g.keys.map((k) => (
                  <NavButton
                    key={k}
                    pageKey={k}
                    label={navLabel(k)}
                    active={k === page}
                    collapsed={navCollapsed}
                    onSelect={setPage}
                  />
                ))}
              </div>
            </div>
          ))}

          {/* 设置：置底，与网络状态同区 */}
          <div className="mt-3 space-y-0.5 border-t border-white/[0.08] pt-2">
            {NAV_BOTTOM.map((k) => (
              <NavButton
                key={k}
                pageKey={k}
                label={navLabel(k)}
                active={k === page}
                collapsed={navCollapsed}
                onSelect={setPage}
              />
            ))}
          </div>
          </div>
        </nav>

        {/* ★ 4.2.2 讲题入口收进上面的 NAV（「讲题」页）。
           侧栏这个独立按钮退役 —— 它开第二个窗口，而第二个窗口读的下发
           状态曾是另一条数据链路（学生视角），两边经常对不上。 */}

        {/* 主题切换：放在监听状态上方，侧栏收起时只剩图标 */}
        <div className="mt-auto px-2 pb-1">
          <button
            type="button"
            onClick={() => setTheme((v) => (v === "dark" ? "light" : "dark"))}
            title={theme === "dark" ? "切换到浅色主题" : "切换到深色主题"}
            aria-label={theme === "dark" ? "切换到浅色主题" : "切换到深色主题"}
            className={cn(
              "flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-[11.5px] text-nav-ink/70 transition-colors hover:bg-nav-hover hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/25",
              navCollapsed && "justify-center px-0",
            )}
          >
            <ThemeIcon dark={theme === "dark"} className="h-3.5 w-3.5 shrink-0" />
            {!navCollapsed ? (
              <>
                <span>{theme === "dark" ? "浅色主题" : "深色主题"}</span>
                <span className="ml-auto rounded-[4px] border border-white/15 px-1 text-[9px] text-white/45">
                  {theme === "dark" ? "LIGHT" : "DARK"}
                </span>
              </>
            ) : null}
          </button>
        </div>

        {/* 网络状态（C18）：收起时只留状态点，避免 56px 下文字被截成两行 */}
        <div className={cn("py-3 text-[12px] text-nav-ink/70", navCollapsed ? "px-0 text-center" : "px-4")}>
          <div
            className={cn("flex items-center gap-1.5", navCollapsed && "justify-center")}
            title={net?.running ? `监听中 · ${net.port}` : "未启动"}
          >
            <span
              className={cn(
                "h-1.5 w-1.5 shrink-0 rounded-full",
                net?.running ? "bg-ok" : "bg-danger",
              )}
            />
            {!navCollapsed ? (net?.running ? `监听中 · ${net.port}` : "未启动") : null}
          </div>
          {!navCollapsed ? (
            <>
              <div className="mt-1 truncate" title={net?.ips.join("、") || ""}>
                本机 {net?.ips?.[0] ?? "—"}
              </div>
              {net?.error ? (
                <div className="mt-1 text-danger" title={net.error}>
                  {net.error}
                </div>
              ) : null}
            </>
          ) : null}
        </div>
      </aside>

      {/* ------------------------------ 主区 ------------------------------ */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-card px-4">
          <div className="min-w-0">
            <div className="truncate text-[15px] font-semibold">{navLabel(page)}</div>
            <div className="truncate text-[12px] text-ink-faint">
              {net?.running
                ? `${net.port} 端口已监听 · ${inClass ? (sessionMixed ? "混班练习中（不锁班级）" : `本堂 · ${klassLabel(sessionKlass || klass)}`) : "未开始上课"}`
                : "教师端服务未启动，收不到学生端上报"}
            </div>
          </div>

          {/* ★ 2026-11-12 加固：收卷 / 在线对账。
              在线人数来自 seen 心跳、收卷数来自 reports 表，这是两条独立通道；
              两者长期背离（在线一片绿、收卷一直 0）就是本次机房故障的信号。 */}
          {inClass ? (
            <span
              title="在线来自学生端心跳，收卷来自成绩表。若在线很多但收卷长时间不涨，请检查学生端上报、教师机端口与时间同步。"
              className={cn(
                "ml-2 flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-1 text-[12px] font-medium",
                (net?.session_reports ?? 0) === 0 && students.some((s) => s.online)
                  ? "border-warn/40 bg-warn-soft text-warn"
                  : "border-line bg-card text-ink-sub",
              )}
            >
              收卷 {net?.session_reports ?? 0} · 在线 {students.filter((s) => s.online).length}
            </span>
          ) : null}

          {/* ★ 6.2：顶栏的「全部班级 / 全部日期」两个下拉撤了，各数据页在页头自己带
              范围条，互不影响。
              ★ 6.2.2：五页统一成 5.9.0 进度页那一套 —— 「全部班级 | 本班」两段 +
              班级卡片网格；课中默认本堂班 + 本堂时间，但不再锁死，可随时切班/切时间。 */}

          <div className="ml-auto flex items-center gap-2">
            {/* ★ 7.0：题库随安装包自带，顶栏不再有「内容就绪」角标 */}
            {helpCount > 0 ? (
              <Badge tone="danger" title="有学生在求指教">
                {helpCount} 人求助
              </Badge>
            ) : null}
            {callingCount > 0 ? (
              <Badge tone="warn" title="有呼叫还没结束">
                {callingCount} 人被呼叫
              </Badge>
            ) : null}

            {/* 下发状态（全局）：学生在做题时老师在任何页面都能看到，也能随手结束。
                以前只有排名页/讲题窗口有"结束下发"，从讲题窗口下发后回到这里就没入口了。 */}
            {assign ? (
              <span
                className="flex shrink-0 items-center gap-1.5 rounded-full border border-brand/25 bg-brand-soft px-2 py-[3px] text-[12px] text-brand-dark"
                title={`正在下发 ${assign.ids.length} 道题${
                  assign.klass ? `（${klassLabel(assign.klass)}）` : "（全部班级）"
                }：学生端题目栏只显示这几道；学生各自做完各自恢复普通列表，\n全班收尾（或换下一批题前）点「结束下发」。`}
              >
                <span className="relative flex h-1.5 w-1.5">
                  <span className="absolute inset-0 animate-ping rounded-full bg-brand/60" />
                  <span className="relative h-1.5 w-1.5 rounded-full bg-brand" />
                </span>
                下发中 {assign.ids.length} 题
                {/* ★ 5.1.1 计时：胶囊本身就是倒计时；到点只变红提示，不锁学生 */}
                {assign.duration_sec && assign.deadline_ts ? (
                  <Countdown
                    deadline={assign.deadline_ts}
                    serverNow={assignNow || Date.now() / 1000}
                    total={assign.duration_sec}
                  />
                ) : null}
                {assign.duration_sec && assign.deadline_ts ? (
                  <button
                    type="button"
                    disabled={assignBusy}
                    title="给全班多加 1 分钟（到点后也能加，学生端立刻跟着变）"
                    onClick={() => void extendTimer()}
                    className={cn(
                      "ml-0.5 rounded-full border border-brand/30 bg-card px-1.5 py-[1px] text-[12px] font-medium text-brand-dark transition-colors dur-fast",
                      assignBusy ? "cursor-not-allowed opacity-60" : "hover:bg-brand-soft",
                    )}
                  >
                    {assignBusy ? "加时中…" : "+1 分钟"}
                  </button>
                ) : null}
                {/* 可逆的轻量操作用就近 Popconfirm，按钮写具体动作 */}
                <Popconfirm
                  title="确认结束下发？"
                  description="没做完的学生也会回到普通题目列表（5 秒内生效）。"
                  okText="结束下发"
                  cancelText="继续下发"
                  onConfirm={() => void doUnassign()}
                >
                  <button
                    type="button"
                    disabled={assignBusy}
                    title="结束下发：没做完的学生也回到普通题目列表（5 秒内生效）"
                    className={cn(
                      "ml-0.5 rounded-full border border-brand/30 bg-card px-1.5 py-[1px] text-[12px] font-medium text-brand-dark transition-colors dur-fast",
                      assignBusy ? "opacity-60" : "hover:bg-brand-soft",
                    )}
                  >
                    {assignBusy ? "结束中…" : "结束下发"}
                  </button>
                </Popconfirm>
              </span>
            ) : null}

            {/* ★ 保留手动刷新（老师从托盘唤起窗口后想要一次「立刻最新」）。
                只调 load() 重新拉数据，绝不整页重载：重载会丢掉壳注入的入口配置，
                早期版本正是因此被 2.5 秒兜底判成学生端。 */}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void load()}
              disabled={refreshing}
              title="重新读取全部数据"
            >
              {refreshing ? "刷新中…" : "刷新"}
            </Button>
            {/* ★ 4.2.2 只有讲题页显示：双屏投影场景把讲题弹成独立窗口。 */}
            {page === "teach" ? (
              <Button
                size="sm"
                variant="outline"
                loading={teachOpenBusy}
                disabled={teachOpenBusy}
                onClick={() => void openTeach()}
                title={
                  "把讲题弹成独立窗口（可拖到投影扩展屏，主窗口留在本屏继续看数据）。\n" +
                  "弹出窗口与这里的讲题页同一个数据源，下发状态永远一致。"
                }
              >
                弹出独立窗口
              </Button>
            ) : null}
            <Button
              size="sm"
              variant={inClass ? "secondary" : "primary"}
              onClick={() => void doSession()}
              title={
                inClass
                  ? "下课：本堂扣分 + 成绩归档按 时间_班级_节次_序号 存进安装目录「课堂记录」，并重置下发/小组竞赛/分组/积分"
                  : "上课：填班级（可直接输入，用过的会记住）开始这一堂课 —— 教师端锁定到该班，下发只发给本班学生"
              }
            >
              {inClass ? "下课" : "上课"}
            </Button>
            <Button
              size="sm"
              variant={banHelp ? "danger" : "outline"}
              loading={banBusy}
              disabled={banBusy}
              onClick={() => void toggleBan()}
              title={
                banBusy
                  ? "正在保存设置…"
                  : banHelp
                    ? "已开启：学生端的「求指教」按钮是禁用的。点这里解除。"
                    : "开启后学生端的「求指教」按钮会被禁用（状态入库，重启保持）"
              }
            >
              {banBusy ? "保存中…" : banHelp ? "已禁止请教" : "禁止请教"}
            </Button>
          </div>
        </header>

        {/* ★ 7.2.2 数据防呆：启动自检告警 —— 当前库比备份「空一大截」时亮红条。
            只在老师确认后才会从备份恢复（下面 ConfirmDialog 二次确认），程序不自动动库。 */}
        {health?.warn && health.backup && !healthIgnored ? (
          <div
            role="alert"
            className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-danger/30 bg-danger-soft px-4 py-2 text-[13px] text-danger"
          >
            <b className="shrink-0">⚠ 数据异常：当前库比备份空很多</b>
            <span className="min-w-0 flex-1 text-ink">
              现在是 名单 {health.current.roster} 人 · 长期明细 {health.current.lessonReports} 条；
              {new Date(health.backup.ts * 1000).toLocaleString("zh-CN")} 的备份里有
              名单 {health.backup.roster} 人 · 长期明细 {health.backup.lessonReports} 条。
              可能是库被换成了新库 —— 别急着上课，先看下面的「从这份备份恢复」。
            </span>
            <Button
              size="sm"
              variant="danger"
              loading={restoreBusy}
              disabled={restoreBusy || inClass}
              title={inClass ? "正在上课时不能整库恢复，请先下课（或等本堂结束）" : `把 ${health.backup.name} 整库灌回当前库（先自动保存当前库一份）`}
              onClick={() => setRestoreAsk(true)}
            >
              从这份备份恢复
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setHealthIgnored(true)}>
              这次先不管
            </Button>
          </div>
        ) : null}

        {/* 课堂主线：与学生端步骤条同构，但讲的是**一堂课的周期**。
            只占 38px，学生页一屏 56 张卡的布局不受影响。
            ★ 2026-12-11：设置页不看课堂进度，隐藏这一行（省 38px）。 */}
        {page !== "settings" ? (
        <div
          title="一堂课的操作主线：上课选班 → 讲题下发 → 看进度讲评 → 下课归档"
          className="flex h-[38px] shrink-0 items-center gap-2 border-b border-line bg-card px-4"
        >
          <span className="shrink-0 text-[11px] font-medium text-ink-faint">课堂主线</span>
          {MAINLINE.map((x, i) => {
            const st =
              mainlineStep > x.n ? "done" : mainlineStep === x.n ? "current" : "todo";
            return (
              <div key={x.n} className="flex shrink-0 items-center gap-1.5">
                <span
                  className={cn(
                    "tnum grid h-[18px] w-[18px] place-items-center rounded-full text-[11px] font-semibold",
                    st === "done" && "bg-ok text-white",
                    st === "current" && "bg-brand text-white",
                    st === "todo" && "bg-line text-ink-faint",
                  )}
                >
                  {st === "done" ? "✓" : x.n}
                </span>
                <span
                  className={cn(
                    "text-[12px]",
                    st === "todo" ? "text-ink-faint" : "font-medium text-ink",
                  )}
                >
                  {x.t}
                </span>
                {i < MAINLINE.length - 1 ? (
                  <span className="mx-1 h-px w-5 bg-line-strong" />
                ) : null}
              </div>
            );
          })}
          <span className="ml-auto truncate text-[12px] text-ink-sub">
            {MAINLINE_HINT[mainlineStep]}
          </span>
        </div>
        ) : null}

        {/* ★ 4.2.2 讲题页全幅铺开（无内边距、不出滚动条 —— 练习界面自己管理
           滚动）；其它页保持原来的 p-4 内容边距。 */}
        <main
          className={cn(
            "thin-scroll min-h-0 flex-1",
            page === "teach" ? "overflow-hidden p-0" : "overflow-y-auto p-4",
          )}
        >
          {/* ★ 2026-11-13：单个页面渲染异常只换掉主区，侧栏/顶栏/上课状态
             都还在，老师能切到别的页继续上课；切页时 key 变化自动重试。 */}
          <ErrorBoundary compact label="当前页面" key={page}>
          {error ? (
            <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] text-danger">
              {error}
            </div>
          ) : null}

          {page === "overview" ? (
            <OverviewPage
              data={overview}
              loading={loading}
              students={students}
              calls={calls}
              klass={klass}
              inClass={inClass}
              sessionKlass={sessionKlass}
              goal={classGoal}
              autoGoal={autoGoal}
              onOpenStudent={(s) => { setDrawerTab("档案"); setDrawer(s); }}
              onGoWrong={() => setPage("wrong")}
              onGoStudents={() => setPage("students")}
              onGoTeach={(qid) => goProgressTeach(sessionKlass || klass, qid)}
            />
          ) : null}

          {page === "students" ? (
            <StudentsPage
              students={students}
              calls={calls}
              loading={loading}
              onOpenStudent={(s) => { setDrawerTab("档案"); setDrawer(s); }}
              goal={classGoal}
              autoGoal={autoGoal}
              unsignedSeats={unsignedSeats}
              seatMax={seatMax}
              onGoalChange={changeGoal}
              onRefresh={() => void load(true)}
              klass={klass}
              onOpenReward={() => setRewardPreset([])}
            />
          ) : null}

          {page === "wrong" ? (
            <WrongPage
              filter={wrongFilter}
              onClearFocus={() => setWrongHotspot("")}
              classes={klassOptions}
              days={days}
              inClass={inClass}
              sessionKlass={sessionKlass}
            />
          ) : null}
          {/* 6.2：原「学情」合并页拆回四个一级入口 —— 授课组带宠物，
              数据组带进度 / 学情 / 排名。每页自己带范围条，互不影响。 */}
          {page === "progress" ? (
            <ProgressPage
              onGoTeach={() => goProgressTeach(sessionKlass || klass)}
              inClass={inClass}
              sessionKlass={sessionKlass}
            />
          ) : null}

          {page === "learn" ? (
            <LearnPage
              onOpenStudent={openLearnStudent}
              onOpenWrong={(label) => {
                setWrongHotspot(label);
                setPage("wrong");
              }}
              inClass={inClass}
              sessionKlass={sessionKlass}
              classes={klassOptions}
              days={days}
            />
          ) : null}

          {page === "rank" ? (
            <RankPage
              classes={klassOptions}
              days={days}
              inClass={inClass}
              sessionKlass={sessionKlass}
            />
          ) : null}

          {page === "pets" ? (
            <PetPage
              klass={inClass ? sessionKlass : ""}
              filter={filter}
              inClass={inClass}
              classes={klassOptions}
            />
          ) : null}

          {page === "settings" ? <SettingsPage net={net} onGoPage={setPage} /> : null}

          {/* 讲题页：复用学生端整套练习界面（mode="teach" 关掉学生专属的东西，
              请求走 teachApi 落讲题数据目录）。顶栏在头顶 —— 下发胶囊随时可见。 */}
          {page === "teach" ? (
            <StudentMain
              mode="teach"
              inClass={inClass}
              progressKlass={progressKlass || filter.klass || sessionKlass || ""}
              progressQid={progressQid}
            />
          ) : null}
          </ErrorBoundary>
        </main>
      </div>

      {/* 学生详情抽屉（C08/C09）*/}
      {drawer ? (
        <StudentDrawer
          initialTab={drawerTab}
          student={drawer}
          call={calls.find(
            (c) =>
              c.student === drawer.student &&
              (c.klass === drawer.klass || !drawer.klass),
          )}
          onClose={() => setDrawer(null)}
          onChanged={() => void load()}
          flash={flash}
        />
      ) : null}

      {/* ★ 5.5.3：教师端唯一的发放入口 —— 奖励 / 积分 / 碎片 / 蛋 / 宠物 全在这里 */}
      {rewardPreset !== null ? (
        <RewardDrawer
          students={students || []}
          loading={loading}
          klass={sessionKlass || klass}
          initialStudents={rewardPreset}
          onClose={() => setRewardPreset(null)}
        />
      ) : null}

      {/* ★ 4.2.3 上课弹窗：选班级（+可选节次）→ 开始这一堂课 */}
      {sessionOpen ? (
        <Modal
          title="开始上课"
          subtitle="先选授课模式：单班授课要填班级（只能数字，学生端填同一个数字）；混班练习不锁班级。"
          onClose={() => setSessionOpen(false)}
          width={440}
          footer={
            <>
              <Button variant="ghost" onClick={() => setSessionOpen(false)}>
                取消
              </Button>
              <Button
                variant="primary"
                className="ml-auto"
                loading={sessionBusy}
                onClick={() => void submitSessionStart()}
              >
                开始上课
              </Button>
            </>
          }
        >
          {/* ★ 5.8.3 审查修复：内容不再自包 px-5 py-4（Modal body 已有该内边距，
              以前叠加成左右各 40px、上下重复）；footer 改用 Modal 的 footer 槽，
              按钮固定在底部，长内容滚动时不会跟着滚走。 */}
          <div className="flex flex-col gap-3.5">
            {/* ★ 6.2.2 授课模式：先选单班授课还是混班练习，选定后才能开始上课、下发任务 */}
            <div className="flex flex-col gap-1.5">
              <span className="text-[12px] text-ink-faint">授课模式（先选一种）</span>
              <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="授课模式">
                {([
                  ["single", "单班授课", "锁定一个班：学生登记只能是这个班，按本班名单 / 座位校验"],
                  ["mixed", "混班练习", "不锁班级：全机房任何班的学生都能登记，成绩按各自班级 + 姓名记录"],
                ] as const).map(([key, title, desc]) => (
                  <button
                    key={key}
                    type="button"
                    role="radio"
                    aria-checked={sessionForm.mode === key}
                    onClick={() => setSessionForm((f) => ({ ...f, mode: key }))}
                    className={cn(
                      "rounded-[8px] border px-3 py-2 text-left transition-colors",
                      sessionForm.mode === key
                        ? "border-brand bg-brand-soft"
                        : "border-line hover:border-brand/50 hover:bg-card-alt",
                    )}
                  >
                    <div className={cn(
                      "text-[13px] font-semibold",
                      sessionForm.mode === key ? "text-brand-dark" : "text-ink",
                    )}>
                      {title}
                    </div>
                    <div className="mt-0.5 text-[11px] leading-relaxed text-ink-faint">{desc}</div>
                  </button>
                ))}
              </div>
            </div>

            {sessionForm.mode === "single" ? (
            <div className="flex flex-col gap-1.5">
              <span className="text-[12px] text-ink-faint">
                班级 <span className="text-danger">*</span>
                （只能填数字，学生端填同一个数字）
              </span>
              <TextInput
                id="session-klass"
                value={sessionForm.klass}
                onChange={(v) => setSessionForm((f) => ({ ...f, klass: normalizeClassText(v) }))}
                placeholder="例如：3"
                autoFocus
                required
                inputMode="numeric"
                maxLength={CLASS_MAX}
                ariaLabel="上课班级（必填，只能填数字，最多 6 位）"
                invalid={!!previewClassError}
                ariaDescribedBy={previewClassError ? "session-klass-error" : "session-klass-hint"}
                onBlur={() => {
                  /* ★ 5.9.0 审核修复：只在"已经填过东西"时才标记 touched。
                     以前无条件置 true，弹窗 autoFocus 抢焦点的瞬间会触发一次 blur，
                     于是一打开就红框 + "上课前必须填班级"，看起来像填错了。 */
                  if (sessionForm.klass.trim()) setSessionTouched(true);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !sessionBusy) void submitSessionStart();
                }}
              />
              {klassOptions.length ? (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {klassOptions.slice(0, 14).map((k) => (
                    <span
                      key={k}
                      className="group inline-flex items-center gap-1 rounded-full border border-line bg-card-alt px-2 py-0.5 text-[11px] text-ink-sub"
                    >
                      <button
                        type="button"
                        title={`选用 ${k}`}
                        className="glow-off hover:text-brand"
                        onClick={() => setSessionForm((f) => ({ ...f, klass: k }))}
                      >
                        {k}
                      </button>
                      <button
                        type="button"
                        title={`从常用班级移除 ${k}`}
                        className="glow-off opacity-0 transition-opacity group-hover:opacity-60 hover:opacity-100"
                        onClick={() => removeKlass(k)}
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}
              <span id="session-klass-hint" className="text-[11px] leading-relaxed text-ink-faint">
                用过的班级会自动记住，下次点一下即可。学生端只能敲数字，最多 {CLASS_MAX} 位；
                全角数字会自动转半角 —— 否则学生登记时对不上，会被拒绝。
              </span>
              {previewClassError ? (
                <span id="session-klass-error" role="alert" className="text-[11px] text-danger">
                  {previewClassError}
                </span>
              ) : null}
            </div>
            ) : null}
            <div className="flex flex-col gap-1.5">
              <span className="text-[12px] text-ink-faint">节次（可留空，如"第 3 节"）</span>
              <TextInput
                id="session-label"
                value={sessionForm.label}
                onChange={(v) => setSessionForm((f) => ({ ...f, label: v }))}
                placeholder="例如：周三第 3 节"
                ariaLabel="节次（可选）"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !sessionBusy) void submitSessionStart();
                }}
              />
              {book.labels.length ? (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {book.labels.slice(0, 8).map((l) => (
                    <button
                      key={l}
                      type="button"
                      title={`选用 ${l}`}
                      className="glow-off rounded-full border border-line bg-card-alt px-2 py-0.5 text-[11px] text-ink-sub hover:text-brand"
                      onClick={() => setSessionForm((f) => ({ ...f, label: l }))}
                    >
                      {l}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            {/* 4.3.3 机号范围：未签到机位的唯一分母（只有单班授课才需要） */}
            {sessionForm.mode === "single" ? (
            <div className="flex flex-col gap-1.5">
              <span className="text-[12px] text-ink-faint">
                机号范围（可选，例如 <span className="tnum">1-56</span>）
              </span>
              <TextInput
                id="session-seats"
                value={sessionForm.seats}
                onChange={(v) => setSessionForm((f) => ({ ...f, seats: normalizeSeatText(v) }))}
                placeholder="留空 = 不检查未签到；也支持 01,03,05-12"
                ariaLabel="机号范围（可选）"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !sessionBusy) void submitSessionStart();
                }}
              />
              {book.seats.length ? (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {book.seats.slice(0, 6).map((s) => (
                    <button
                      key={s}
                      type="button"
                      title={`选用 ${s}`}
                      className="glow-off rounded-full border border-line bg-card-alt px-2 py-0.5 text-[11px] text-ink-sub hover:text-brand"
                      onClick={() => setSessionForm((f) => ({ ...f, seats: s }))}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              ) : null}
              <span className="text-[11px] leading-relaxed text-ink-faint">
                填了以后，教师端能标出「学生端没开 / 没登记 / 断网」的机位（灰字「未签到」），
                不计入未达标人数；留空 = 不检查未签到，并清掉上一堂的机号范围。
              </span>
              {seatPreview.invalid.length ? (
                <span className="text-[11px] leading-relaxed text-danger">
                  无法识别：{seatPreview.invalid.join("、")}（请用 1-56 / 01,03,05-12 这种写法）
                </span>
              ) : null}
              {seatPreview.clamped.length ? (
                <span className="text-[11px] leading-relaxed text-warn">
                  {seatPreview.clamped.join("、")} 超出 1–99，已按 99 截断
                </span>
              ) : null}
            </div>
            ) : null}

            {/* 5.2.1 影响预览：班级 / 节次 / 机号 / 名单 / 残留数据一次看清 */}
            <div className="rounded-[8px] border border-line bg-bg px-3 py-2.5 text-[11.5px] leading-5 text-ink-sub">
              <div className="mb-0.5 font-medium text-ink">
                {sessionForm.mode === "mixed" ? "混班练习预览" : "本堂影响预览"}
              </div>
              {sessionForm.mode === "mixed" ? (
                <>
                  <div>锁定班级：<b>不锁</b>（全机房各班学生都能登记，成绩按各自班级 + 姓名记录）</div>
                  <div>名单校验：按学生自报的班级查该班名单；该班没有名单直接放行</div>
                  <div>机位：不校验座位（各班座位表不同，混班按座位改名会串人）</div>
                  <div>下发：题目面向全体，成绩归档合成一份（每条带班级），错题清单按班各出一份</div>
                  <div>节次：{sessionForm.label.trim() || "留空（只在归档文件名体现）"}</div>
                </>
              ) : (
                <>
              <div>
                锁定：<b className="tnum">{previewClass || "—"}</b> 班 ·
                节次：{sessionForm.label.trim() || "留空（只在归档文件名体现）"}
              </div>
              <div>
                机位：{seatPreview.empty
                  ? "未配置（网格仍按 54 个固定槽位）"
                  : `${seatPreview.count} 个 / 最大 ${seatPreview.max} 号`}
                {!seatPreview.empty && seatPreview.max > 0
                  ? ` · 按每组 ${sessionGroupSize} 机位约 ${Math.ceil(seatPreview.max / sessionGroupSize)} 组 · 网格下限 54 槽`
                  : ""}
              </div>
              {sessionPreflight ? (
                <div>
                  名单：{sessionPreflight.roster.count
                    ? `${sessionPreflight.roster.count} 人（已排座 ${sessionPreflight.roster.withSeat} 人）`
                    : "本班还没有名单"} · 严格校验{sessionPreflight.roster.strict ? "开" : "关"}
                  {!sessionPreflight.roster.count
                    ? "（无名单时学生登记自动放行，只记录班级）"
                    : sessionPreflight.roster.withSeat < sessionPreflight.roster.count
                      ? "（未排座的人在严格模式下坐错机器会被拦）"
                      : ""}
                </div>
              ) : (
                <div className="text-ink-faint">名单 / 残留数据检查中…</div>
              )}
              {previewConflicts.length ? (
                <div className="mt-1 rounded-[6px] bg-warn-soft px-2 py-1 text-warn">
                  开始前注意：{previewConflicts.join("；")}。
                </div>
              ) : null}
                </>
              )}
            </div>

            <p className="rounded-[8px] bg-bg px-3 py-2 text-[12px] leading-relaxed text-ink-faint">
              {sessionForm.mode === "mixed"
                ? "混班练习：全机房各班学生都能登记，题目全体可见；教师端默认看本堂，范围条仍可切到某个班或看历史。"
                : "单班授课：锁定这个班，按本班名单 / 座位校验；教师端默认看本堂，范围条仍可切到别的班或看历史。"}
              下课时<b>成绩归档与课堂扣分</b>按 时间_班级_节次_序号 存进「课堂记录」，
              <b>错题清单 .txt</b> 按班各出一份（混班也是这样，纯文本、不带姓名，无错题则不生成）。
              下发 / 小组竞赛 / 分组 / 积分全部重置。
            </p>
          </div>
        </Modal>
      ) : null}

      {/* ★ 7.2.2 数据防呆：从备份整库恢复前的二次确认（不可逆：会替换当前库） */}
      {restoreAsk && health?.backup ? (
        <ConfirmDialog
          title="从备份恢复整个数据库？"
          body={
            `将用 ${new Date(health.backup.ts * 1000).toLocaleString("zh-CN")} 的备份（${health.backup.name}）`
            + `整库替换当前数据库：\n`
            + `· 备份里：名单 ${health.backup.roster} 人 · 长期明细 ${health.backup.lessonReports} 条\n`
            + `· 当前库：名单 ${health.current.roster} 人 · 长期明细 ${health.current.lessonReports} 条\n\n`
            + "恢复前会先把当前库另存一份备份（可退回）。"
            + "备份之后新增的成绩/名单修改会被备份里的版本覆盖 —— 请确认这份备份就是你要的那份。"
          }
          okText="从这份备份恢复"
          cancelText="先不恢复"
          danger
          onCancel={() => setRestoreAsk(false)}
          onOk={() => {
            setRestoreAsk(false);
            void doRestoreFromBackup();
          }}
        />
      ) : null}

      {/* 下课归档不可逆：按交互规范必须 Modal 拦截，按钮写具体动作 */}
      {sessionEndOpen ? (
        <ConfirmDialog
          title="归档并结束本堂课？"
          body={
            "下课后会把本堂成绩 / 在座名单 / 扣分归档成三份文件，并清空当前课堂数据、结束下发、重置积分与分组。\n\n" +
            "归档文件仍可在「课堂记录」里查到，但当前成绩不再出现在统计页。"
          }
          okText="归档并结束本堂课"
          cancelText="继续上课"
          danger
          onCancel={() => setSessionEndOpen(false)}
          onOk={() => {
            setSessionEndOpen(false);
            void confirmSessionEnd();
          }}
        />
      ) : null}

      {/* 开课前冲突：开始上课会重置课堂态，先告诉老师具体会丢什么 */}
      {sessionConflictOpen ? (
        <ConfirmDialog
          title="开始前确认：会重置这些课堂数据"
          body={
            "检测到上一堂的课堂数据还在：\n· "
            + previewConflicts.join("\n· ")
            + "\n\n继续会重置下发 / 竞赛 / 分组 / 积分，残留成绩不会被归档。"
            + "如果只是换一堂课，建议先点「下课」归档。"
          }
          okText="仍要开始上课"
          cancelText="返回检查"
          danger
          onCancel={() => setSessionConflictOpen(false)}
          onOk={() => {
            setSessionConflictOpen(false);
            void startSessionNow(
              normalizeClassText(sessionForm.klass),
              sessionForm.label.trim(),
              normalizeSeatText(sessionForm.seats).trim(),
              true,
            );
          }}
        />
      ) : null}
    </div>
  );
}

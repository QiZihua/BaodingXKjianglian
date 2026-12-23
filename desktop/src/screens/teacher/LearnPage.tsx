/* 学情追踪诊断 · 教师端「学情」页（5.2.1 重设计）
 *
 * 这版按设计稿把一条“能力热点图”拆成四层，解决两个问题：
 *   1. 能力热点最多 151 个，不能全铺成列。主视图固定 6 个能力域；
 *      热点降为「薄弱热点排行」，默认 12 条，矩阵只放老师勾选的 ≤8 个。
 *   2. “这个班什么水平 / 哪里最差 / 谁要管”同屏。诊断带后面直接跟本班帮扶名单，
 *      再往下才是域、热点、矩阵。
 *
 * 数据仍全部来自 /api/teacher/diagnosis/*；前端只做筛选与呈现。
 * ★ 切换班级必须按请求序号丢弃旧响应：否则 A 班请求晚到时会把数据写进 B 班，
 *   最长要等 15 秒轮询才恢复。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Checkbox, TextInput } from "@/components/ui/kit";
import ScopeBar, { ClassGrid, type ScopeView } from "@/components/ScopeBar";
import { useToast } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { POLL, usePolling } from "@/lib/poll";
import { klassLabel } from "@/lib/format";
import { ApiError } from "@/lib/api";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import type {
  DiagnosisKpoints,
  DiagnosisLaggards,
  DiagnosisOverview,
  IdentityPending,
  KpointItem,
} from "@/lib/apiTeacher";
import Empty from "@/components/ui/Empty";
import KpointMapDialog from "@/components/KpointMapDialog";
import HintOfLabelDialog from "@/components/HintOfLabelDialog";
import IdentityMergeDialog from "@/components/IdentityMergeDialog";

const HOTSPOT_LIMIT = 12;
const MATRIX_LIMIT = 8;

/* 学情判定阈值（集中一处；与后端 diagnosis.RED/AMBER、LOW_RATE 同一口径）。
 * 以前 5 / 0.7 / 0.8 / 0.9 / 0.85 散落在各 useMemo 里，改一个漏一个。 */
const TH = {
  /** 最小覆盖人数：练过不足这么多人的模块/域只做提示，不参与短板结论 */
  MIN_COVERAGE: 5,
  /** 学生单模块/单域掌握度低于它 → 计入「低于 70% 人数」 */
  LOW_RATE: 0.7,
  /** 模块掌握度低于它 → 弱热点 */
  WEAK_RATE: 0.8,
  /** 能力域掌握度低于它 → 结论条才点名「最该先讲」 */
  DOMAIN_PRIORITY_RATE: 0.9,
  /** 能力域低于它才配「薄弱」字样/红色高亮，避免「临界关注 · Excel 96%」自相矛盾 */
  DOMAIN_WEAK_RATE: 0.85,
} as const;

const VIZ = {
  red: "var(--viz-red)",
  redSoft: "var(--viz-red-soft)",
  amber: "var(--viz-amber)",
  amberSoft: "var(--viz-amber-soft)",
  greenSoft: "var(--viz-green-soft)",
  green: "var(--viz-green)",
  none: "var(--viz-none)",
  faint: "var(--viz-faint)",
  redInk: "var(--viz-red-ink)",
  amberInk: "var(--viz-amber-ink)",
  greenInk: "var(--viz-green-ink)",
} as const;

type DomainRow = {
  name: string;
  hotspotCount: number;
  coverage: number;
  rate: number | null;
  below70: number;
  status: "untrained" | "insufficient" | "priority" | "watch" | "stable";
};

type HotspotRow = {
  label: string;
  domain: string;
  coverage: number;
  rate: number;
  below70: number;
  priority: number;
  topError: string;
};

type SupportRow = DiagnosisLaggards["red"][number] & {
  weak: { domain: string; rate: number } | null;
};

function pct(v: number | null | undefined, digits = 0): string {
  if (v == null || Number.isNaN(v)) return "—";
  return `${(v * 100).toFixed(digits)}%`;
}

function fmtClock(ts: number | null): string {
  if (!ts) return "—";
  const d = new Date(ts);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function cellStyle(rate: number | null | undefined): { background: string; color: string } {
  if (rate == null) return { background: VIZ.none, color: VIZ.faint };
  if (rate < 0.5) {
    return rate < 0.4
      ? { background: VIZ.red, color: "#fff" }
      : { background: VIZ.redSoft, color: VIZ.redInk };
  }
  if (rate < 0.8) {
    return rate < 0.65
      ? { background: VIZ.amber, color: "#fff" }
      : { background: VIZ.amberSoft, color: VIZ.amberInk };
  }
  return rate >= 0.9
    ? { background: VIZ.green, color: "#fff" }
    : { background: VIZ.greenSoft, color: VIZ.greenInk };
}

const DOMAIN_SHORT: Record<string, string> = {
  "Word 文字处理": "Word",
  "Excel 电子表格": "Excel",
  "PPT 演示文稿": "PPT",
  "Windows 操作": "Windows",
  "因特网应用": "因特网",
  "选择判断": "选择判断",
};

function shortDomain(d: string): string {
  return DOMAIN_SHORT[d] || d;
}

/** 考点 label 偶尔是 `文件 WINKT\EXAM6-2\...` 这类路径；
 *  表格里必须说人话，不能把一整条路径当“主要错误”。 */
function readableError(s: string): string {
  const t = (s || "").trim();
  if (!t || t === "—") return "—";
  if (/[\\/]/.test(t)) return "文件路径/操作";
  return t.length > 16 ? `${t.slice(0, 15)}…` : t;
}

/** 模块/热点名的展示兜底（6.3.1）：后端已把动作句/路径型考点归并到大类，
 *  这里只兜住老库 module_hint 快照里残留的长句——路径型折叠成「文件操作」类，
 *  超长原文截断；原始名保留在 title 里，不影响点击/查询用的 key。 */
function displayModuleName(s: string): string {
  const t = (s || "").trim();
  if (!t) return "—";
  if (/[\\/]/.test(t) || /^(文件|文件夹)\s/.test(t)) return "文件与文件夹操作";
  return t.length > 18 ? `${t.slice(0, 17)}…` : t;
}

const LEVEL_TEXT: Record<string, string> = { red: "红", amber: "黄", green: "绿" };
const LEVEL_COLOR: Record<string, string> = {
  red: VIZ.red,
  amber: VIZ.amber,
  green: VIZ.green,
  muted: VIZ.faint,
};

function levelRank(level: string | undefined): number {
  return level === "red" ? 0 : level === "amber" ? 1 : 2;
}

function weakestDomainOf(
  m: Record<string, number> | undefined,
): { domain: string; rate: number } | null {
  if (!m) return null;
  let best: { domain: string; rate: number } | null = null;
  for (const [domain, rate] of Object.entries(m)) {
    if (rate == null) continue;
    if (!best || rate < best.rate) best = { domain, rate };
  }
  return best;
}

function domainStatusClass(status: DomainRow["status"]): string {
  if (status === "priority") return "border-warn/30 bg-warn-soft text-warn";
  if (status === "watch") return "border-warn/25 bg-warn-soft text-warn";
  if (status === "stable") return "border-ok/30 bg-ok-soft text-ok";
  return "border-line-strong bg-card-alt text-ink-faint";
}

function domainStatusText(status: DomainRow["status"]): string {
  return status === "untrained"
    ? "未练"
    : status === "insufficient"
      ? "样本不足"
      : status === "priority"
        ? "优先讲"
        : status === "watch"
          ? "关注"
          : "稳";
}

function domainStatusColor(status: DomainRow["status"]): string {
  if (status === "priority") return VIZ.red;
  if (status === "watch") return VIZ.amber;
  if (status === "stable") return VIZ.green;
  return VIZ.faint;
}

function domainBadgeClass(domain: string): string {
  const d = shortDomain(domain);
  if (d === "Excel") return "border-ok/25 bg-ok-soft text-ok";
  if (d === "Word") return "border-brand/25 bg-brand-soft text-brand-dark";
  if (d === "PPT") return "border-warn/25 bg-warn-soft text-warn";
  if (d === "因特网") return "border-purple-200 bg-purple-50 text-purple-700";
  return "border-line bg-card-alt text-ink-sub";
}

export default function LearnPage({
  onOpenStudent,
  onOpenWrong,
  inClass = false,
  sessionKlass = "",
  classes,
}: {
  onOpenStudent: (klass: string, student: string) => void;
  /** 热点行「看错题」：打开本班错题页，并带上该热点过滤 */
  onOpenWrong: (label: string) => void;
  inClass?: boolean;
  sessionKlass?: string;
  classes: string[];
  days: string[];
}) {
  /* ★ 6.2.2：照抄 5.9.0 进度页 —— 「全部班级 | 本班」两段。
     「全部班级」= 班级卡片网格（点卡片进那个班），「本班」= 当前班的学情分析。
     学情只按班级看（诊断接口没有日期维度），所以不显示时间段。
     课中默认本班（单班授课取授课班），不再锁死，可切任意班；混班时停卡片网格。 */
  const [view, setView] = useState<ScopeView>(inClass ? "class" : "all");
  const [klass, setKlass] = useState(inClass ? sessionKlass : "");
  useEffect(() => {
    if (inClass) {
      setView("class");
      if (sessionKlass) setKlass(sessionKlass);
    } else {
      setView("all");
    }
  }, [inClass, sessionKlass]);
  const pickClass = (k: string) => {
    setKlass(k);
    setView("class");
  };
  const toast = useToast();
  const [pickList, setPickList] = useState<string[]>([]);

  const [overview, setOverview] = useState<DiagnosisOverview | null>(null);
  const [laggards, setLaggards] = useState<DiagnosisLaggards | null>(null);
  const [identity, setIdentity] = useState<IdentityPending>([]);
  const [identityUnknown, setIdentityUnknown] = useState(false);
  const [kpoints, setKpoints] = useState<KpointItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<number | null>(null);

  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<"priority" | "mastery" | "impact">("priority");
  const [minCoverage, setMinCoverage] = useState(true);
  const [onlyWeak, setOnlyWeak] = useState(true);
  const [selected, setSelected] = useState<string[]>([]);
  const selectedInit = useRef(false);
  /* 学情时间窗口："" 全部历史 / 7d 近 7 天 / 30d 近 30 天；默认全部，保持原口径 */
  const [range, setRange] = useState<"" | "7d" | "30d">("");

  const [mapOpen, setMapOpen] = useState(false);
  const [idOpen, setIdOpen] = useState(false);
  const rankingRef = useRef<HTMLDivElement | null>(null);

  const requestSeq = useRef(0);
  const loadAll = useCallback(
    async (silent = false) => {
      if (!klass) {
        setLoading(false);
        return;
      }
      const seq = ++requestSeq.current;
      if (!silent) setLoading(true);
      try {
        const [ov, lg, idp, kp] = await Promise.all([
          teacherApi.diagnosisOverview(klass, range),
          teacherApi.diagnosisLaggards(klass, range),
          teacherApi.diagnosisIdentity().catch(() => null),
          teacherApi.diagnosisKpoints(klass, range).catch(
            () => ({ items: [], modules: [] }) as DiagnosisKpoints,
          ),
        ]);
        if (seq !== requestSeq.current) return;
        setOverview(ov);
        setLaggards(lg);
        if (idp === null) {
          setIdentity([]);
          setIdentityUnknown(true);
        } else {
          setIdentity(Array.isArray(idp) ? idp : []);
          setIdentityUnknown(false);
        }
        setKpoints(kp.items ?? []);
        setErr(null);
        setLastUpdated(Date.now());
      } catch (e) {
        if (seq !== requestSeq.current) return;
        setErr(e instanceof ApiError ? e.message : "读不到学情数据");
      } finally {
        if (seq === requestSeq.current) setLoading(false);
      }
    },
    [klass, range],
  );

  // ★ 2026-12-11：没选班级时，空态里直接给出可选班级（而不是让用户去顶栏找）
  useEffect(() => {
    if (klass) return;
    let alive = true;
    void teacherApi.classes()
      .then((r) => {
        if (!alive) return;
        const list = Array.isArray(r?.items) ? r.items : [];
        setPickList(list.map(String).filter(Boolean));
      })
      .catch(() => { /* 拉不到就显示"还没有班级数据"的提示 */ });
    return () => { alive = false; };
  }, [klass]);

  useEffect(() => {
    requestSeq.current += 1;
    setOverview(null);
    setLaggards(null);
    setIdentity([]);
    setIdentityUnknown(false);
    setKpoints([]);
    setErr(null);
    setLastUpdated(null);
    setSelected([]);
    selectedInit.current = false;
    setQuery("");
    /* 切班瞬间先把 loading 拉起来：否则 overview 已清空、loading 还是 false，
       会闪一下「读不到学情数据」再变骨架屏。随后立刻取数，不等下一次轮询。 */
    setLoading(!!klass);
    if (klass) void loadAll();
  }, [klass, loadAll]);

  usePolling(() => loadAll(true), POLL.page, { onMount: () => loadAll() });

  const students = overview?.students ?? [];
  const domains = overview?.domains ?? [];
  const domainMatrix = overview?.domain_matrix ?? {};
  const modulesOfDomain = overview?.modules_of_domain ?? {};
  const modDomain = overview?.mod_domain ?? {};
  const classMatrix = overview?.class_matrix ?? {};

  const pendingKlass = useMemo(
    () => (Array.isArray(identity)
      ? identity.find((g) => g?.klass === klass)?.names ?? []
      : []),
    [identity, klass],
  );
  const pendingCount = pendingKlass.length;

  const studentByName = useMemo(
    () => new Map(students.map((s) => [s.student, s])),
    [students],
  );

  const levelByName = useMemo(() => {
    const m = new Map<string, string>();
    for (const p of [...(laggards?.red ?? []), ...(laggards?.amber ?? []), ...(laggards?.green ?? [])]) {
      m.set(p.student, p.level);
    }
    return m;
  }, [laggards]);

  const classOverall = useMemo(() => {
    const vals = students.map((s) => s.overall).filter((v): v is number => v != null);
    return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  }, [students]);

  const domainRows = useMemo<DomainRow[]>(() => {
    const base = domains.map((name) => {
      const vals = students
        .map((s) => s.domains?.[name])
        .filter((v): v is number => v != null);
      const rate = domainMatrix[name] ?? (vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null);
      return {
        name,
        hotspotCount: (modulesOfDomain[name] ?? []).length,
        coverage: vals.length,
        rate,
        below70: vals.filter((v) => v < TH.LOW_RATE).length,
      };
    });
    const ranked = base
      .filter((r) => r.coverage >= TH.MIN_COVERAGE && r.rate != null)
      .sort((a, b) => (a.rate ?? 1) - (b.rate ?? 1));
    return base.map((r) => {
      let status: DomainRow["status"] = "stable";
      if (r.coverage === 0) status = "untrained";
      else if (r.coverage < TH.MIN_COVERAGE) status = "insufficient";
      else {
        const rank = ranked.findIndex((x) => x.name === r.name);
        if (rank === 0 && (r.rate ?? 1) < TH.DOMAIN_PRIORITY_RATE) status = "priority";
        else if (rank === 1 && (r.rate ?? 1) < TH.DOMAIN_PRIORITY_RATE) status = "watch";
      }
      return { ...r, status };
    });
  }, [domains, students, domainMatrix, modulesOfDomain]);

  const rankedDomains = useMemo(
    () => domainRows
      .filter((r) => r.coverage >= TH.MIN_COVERAGE && r.rate != null)
      .sort((a, b) => (a.rate ?? 1) - (b.rate ?? 1)),
    [domainRows],
  );
  /* 只有低于 90% 的域才值得在结论句里点成“最该先讲”；
     像 26 班 Excel 98.6% 这种全绿班级，不能硬挑一个“短板”。 */
  const headlineDomain = rankedDomains.find((r) => (r.rate ?? 1) < TH.DOMAIN_PRIORITY_RATE) ?? null;
  const lowInWorst = headlineDomain
    ? students.filter((s) => {
        const v = s.domains?.[headlineDomain.name];
        return v != null && v < TH.LOW_RATE;
      }).length
    : 0;

  const redCount = laggards?.summary.red ?? 0;
  const amberCount = laggards?.summary.amber ?? 0;
  const greenCount = laggards?.summary.green ?? 0;

  const supportAll = useMemo<SupportRow[]>(() => {
    const red = laggards?.red ?? [];
    const amber = laggards?.amber ?? [];
    /* 有红层：红层按严重度在前，黄层随后；无红层：按综合掌握度升序，
       与名单上方“按掌握度升序”的文案一致。 */
    const list = red.length
      ? [...red, ...amber]
      : [...amber].sort((a, b) => (a.overall ?? 1) - (b.overall ?? 1));
    return list.map((p) => ({
      ...p,
      weak: weakestDomainOf(studentByName.get(p.student)?.domains),
    }));
  }, [laggards, studentByName]);
  const supportRows = supportAll.slice(0, 6);

  const topErrorByModule = useMemo(() => {
    const byModule = new Map<string, Map<string, number>>();
    for (const item of kpoints) {
      const mod = (item.module || item.label || "").trim();
      const label = (item.label || "").trim();
      if (!mod || !label) continue;
      const m = byModule.get(mod) ?? new Map<string, number>();
      m.set(label, (m.get(label) ?? 0) + (item.count || 0));
      byModule.set(mod, m);
    }
    const out = new Map<string, string>();
    for (const [mod, labels] of byModule) {
      const best = [...labels.entries()].sort((a, b) => b[1] - a[1])[0];
      if (best) out.set(mod, best[0]);
    }
    return out;
  }, [kpoints]);

  const rawHotspots = useMemo<HotspotRow[]>(() => {
    const modules = overview?.modules ?? [];
    return modules.map((label) => {
      const vals = students
        .map((s) => s.mastery?.[label])
        .filter((v): v is number => v != null);
      const rate = classMatrix[label] ?? (vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0);
      const below70 = vals.filter((v) => v < TH.LOW_RATE).length;
      return {
        label,
        domain: modDomain[label] || "其它",
        coverage: vals.length,
        rate,
        below70,
        priority: (1 - rate) * vals.length * Math.max(below70, 1),
        topError: readableError(topErrorByModule.get(label) || "—"),
      };
    });
  }, [overview, students, classMatrix, modDomain, topErrorByModule]);

  const weakHotspots = useMemo(
    () => rawHotspots.filter((r) => r.coverage >= TH.MIN_COVERAGE && r.rate < TH.WEAK_RATE),
    [rawHotspots],
  );

  const filteredHotspots = useMemo(() => {
    const kw = query.trim().toLowerCase();
    const rows = rawHotspots.filter((r) =>
      (!minCoverage || r.coverage >= TH.MIN_COVERAGE) &&
      (!onlyWeak || r.rate < TH.WEAK_RATE) &&
      (!kw || r.label.toLowerCase().includes(kw) || r.domain.toLowerCase().includes(kw) || r.topError.toLowerCase().includes(kw)),
    );
    rows.sort((a, b) =>
      sortKey === "mastery"
        ? a.rate - b.rate
        : sortKey === "impact"
          ? b.coverage - a.coverage || b.below70 - a.below70
          : b.priority - a.priority,
    );
    return rows;
  }, [rawHotspots, minCoverage, onlyWeak, query, sortKey]);

  const priorityHotspots = useMemo(
    () => [...weakHotspots].sort((a, b) => b.priority - a.priority).slice(0, 3),
    [weakHotspots],
  );

  const selectedHotspots = useMemo(
    () => selected
      .map((label) => rawHotspots.find((r) => r.label === label))
      .filter((r): r is HotspotRow => !!r),
    [selected, rawHotspots],
  );

  const matrixStudents = useMemo(
    () => [...students].sort((a, b) => {
      const la = levelRank(levelByName.get(a.student) ?? a.level);
      const lb = levelRank(levelByName.get(b.student) ?? b.level);
      return la - lb || (a.overall ?? 1) - (b.overall ?? 1) || a.student.localeCompare(b.student, "zh");
    }),
    [students, levelByName],
  );

  useEffect(() => {
    if (!overview || selectedInit.current) return;
    selectedInit.current = true;
    const initial = [...weakHotspots]
      .sort((a, b) => b.priority - a.priority)
      .slice(0, 4)
      .map((r) => r.label);
    setSelected(initial);
  }, [overview, weakHotspots]);

  const toggleSelected = (label: string) => {
    setSelected((prev) => {
      if (prev.includes(label)) return prev.filter((x) => x !== label);
      if (prev.length >= MATRIX_LIMIT) {
        toast.push({ message: `对比矩阵最多 ${MATRIX_LIMIT} 个热点，请先移除一个。`, tone: "warn" });
        return prev;
      }
      return [...prev, label];
    });
  };

  const exportSupport = () => {
    if (!supportAll.length) {
      toast.push({ message: "本班暂无红层或临界学生，无需导出。", tone: "info" });
      return;
    }
    const head = ["班级", "姓名", "分层", "主要依据", "依据掌握度", "顽固点数", "近30天低分题数"];
    const lines = supportAll.map((p) => {
      const useWeak = !!(p.weak && p.weak.rate < TH.DOMAIN_WEAK_RATE);
      return [
        klassLabel(klass),
        p.student,
        LEVEL_TEXT[p.level] ?? p.level,
        useWeak ? p.weak!.domain : "综合",
        useWeak ? pct(p.weak!.rate) : pct(p.overall),
        String(p.stubborn_count ?? 0),
        String(p.recent_below ?? 0),
      ].map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",");
    });
    const blob = new Blob(["\ufeff" + [head.join(","), ...lines].join("\r\n")], {
      type: "text/csv;charset=utf-8",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `学情帮扶名单_${klassLabel(klass)}_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast.push({ message: `已导出 ${supportAll.length} 人帮扶名单。`, tone: "ok" });
  };

  const bar = (
    <ScopeBar
      view={view}
      klass={klass}
      classes={classes}
      onView={setView}
      onPick={pickClass}
      inClass={inClass}
      sessionKlass={sessionKlass}
    />
  );

  /* 「全部班级」= 班级卡片网格（照 5.9.0 进度页）；点卡片进那个班的学情 */
  if (view === "all" || !klass) {
    return (
      <div className="flex h-full flex-col">
        <div className="mb-3 flex flex-col gap-2">{bar}</div>
        {pickList.length === 0 && classes.length === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 text-center">
            <div className="max-w-[420px] text-[12px] leading-relaxed text-ink-faint">
              还没有班级数据。先让学生机连上来，或到「学生 → 名单」建一个班。
            </div>
          </div>
        ) : (
          <ClassGrid classes={classes} active={klass} onPick={pickClass} />
        )}
      </div>
    );
  }

  if (loading && !overview) {
    /* 骨架屏也保留范围条：不然点完班看到一片白，换班按钮也没了，像点坏了 */
    return (
      <div className="flex h-full flex-col">
        <div className="mb-3">{bar}</div>
        <LearnSkeleton />
      </div>
    );
  }

  if (!overview) {
    return (
      <div className="rounded-[12px] border border-danger/25 bg-danger-soft px-4 py-5 text-[13px] text-danger">
        <div>{err ?? "读不到学情数据"}</div>
        <Button size="sm" variant="outline" className="mt-3" loading={loading} disabled={loading} onClick={() => void loadAll()}>
          重试
        </Button>
      </div>
    );
  }

  const empty = (overview.summary?.total ?? 0) === 0;
  const lessonCount = overview.summary?.lesson_count ?? 0;
  const totalStudents = students.length;

  return (
    <>
      <div className="mb-3 flex flex-col gap-2">
        {bar}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <div className="flex gap-0.5 rounded-[8px] border border-line bg-card p-0.5" title="学情统计的时间范围">
            {([["", "全部"], ["7d", "近 7 天"], ["30d", "近 30 天"]] as const).map(([v, label]) => (
              <button
                key={v}
                type="button"
                aria-pressed={range === v}
                onClick={() => setRange(v)}
                className={cn(
                  "rounded-[8px] px-2 py-1 text-[11px] transition-colors",
                  range === v ? "bg-brand font-semibold text-white" : "text-ink-sub hover:text-ink",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="ml-auto flex flex-wrap items-center gap-2">
          <Badge tone="ok">{lessonCount} 堂课 · {totalStudents} 人</Badge>
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadAll()}
            title={loading ? "正在刷新…" : "点击刷新学情"}
            className="rounded-full border border-line bg-card px-2.5 py-1 text-[11px] text-ink-sub transition-colors hover:bg-card-alt hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 disabled:cursor-not-allowed disabled:opacity-55"
          >
            {loading ? "刷新中…" : `更新于 ${fmtClock(lastUpdated)}`}
          </button>
          {pendingCount > 0 ? (
            <button
              type="button"
              onClick={() => setIdOpen(true)}
              title="有姓名还没核验 / 合并，确认后跨课堂数据才归到同一人"
              className="inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-warn/25 bg-warn-soft px-2.5 py-1 text-[11px] font-medium text-warn transition-colors hover:bg-warn/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warn/30"
            >
              {pendingCount} 个姓名待核验
            </button>
          ) : identityUnknown ? (
            <Badge tone="muted">身份状态未知</Badge>
          ) : (
            <Badge tone="ok">姓名已核验</Badge>
          )}
        </div>
        </div>
      </div>

      {err ? (
        <div className="mb-3 flex items-center gap-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[12px] text-danger">
          <span className="min-w-0 flex-1">{err}</span>
          <button type="button" className="shrink-0 underline disabled:cursor-not-allowed disabled:opacity-55" disabled={loading} onClick={() => void loadAll()}>
            {loading ? "刷新中…" : "重试"}
          </button>
        </div>
      ) : null}

      {empty ? (
        <div className="rounded-[12px] border border-line bg-card">
          <Empty
            title="这个班还没有成绩"
            hint="学生做完题点「评分上报」后，这里会给出能力域、薄弱热点和帮扶名单"
            action={<Button size="sm" variant="outline" loading={loading} disabled={loading} onClick={() => void loadAll()}>刷新</Button>}
          />
        </div>
      ) : (
        <>
          <div className="mb-3 grid grid-cols-2 gap-3 rounded-[12px] border border-line bg-card-alt px-4 py-3 min-[1100px]:grid-cols-[minmax(0,1fr)_repeat(4,auto)] min-[1100px]:items-center">
            <div className="col-span-2 min-w-0 min-[1100px]:col-span-1">
              <div className="text-[13px] leading-6">
                这个班 <b className="tnum">{pct(classOverall, 1)}</b>
                {headlineDomain ? (
                  <>
                    {"，"}
                    <b className={cn(
                      "font-semibold",
                      (headlineDomain.rate ?? 1) < 0.5 ? "text-danger" : (headlineDomain.rate ?? 1) < 0.8 ? "text-warn" : "text-ok",
                    )}>
                      {shortDomain(headlineDomain.name)} 是最该先讲的一块（{pct(headlineDomain.rate, 1)}）
                    </b>
                  </>
                ) : rankedDomains.length ? (
                  "，各能力域相对均衡"
                ) : (
                  "，暂无足够的能力域数据"
                )}
              </div>
              <div className="mt-0.5 text-[12px] text-ink-sub">
                {totalStudents} 人 · {lessonCount} 堂课 · {domains.length} 个能力域 · {priorityHotspots.length} 个热点优先处理
                {headlineDomain && lowInWorst > 0 ? `；${lowInWorst} 人 ${shortDomain(headlineDomain.name)} 低于 70%` : ""}
                {pendingCount > 0 ? `；${pendingCount} 个姓名待核验，同一人可能被拆分统计` : ""}
                ；综合＝学生 overall 均值
              </div>
            </div>
            <Stat n={greenCount} label="扎实" tone="ok" />
            <Stat n={amberCount} label="临界关注" tone="warn" />
            <Stat n={redCount} label="红层待帮扶" tone={redCount > 0 ? "danger" : "muted"} />
            <Stat n={Math.min(3, priorityHotspots.length)} label="优先热点" tone="danger" />
          </div>

          <SupportBand
            klass={klass}
            rows={supportRows}
            total={supportAll.length}
            redCount={redCount}
            amberCount={amberCount}
            onExport={exportSupport}
            onOpenStudent={onOpenStudent}
          />

          <div className="grid grid-cols-1 gap-3 min-[1501px]:grid-cols-[minmax(0,1fr)_300px] min-[1501px]:items-start">
            <div className="min-w-0">
              <DomainHealth rows={domainRows} />
              <HotspotTable
                rows={filteredHotspots.slice(0, HOTSPOT_LIMIT)}
                total={filteredHotspots.length}
                query={query}
                setQuery={setQuery}
                sortKey={sortKey}
                setSortKey={setSortKey}
                minCoverage={minCoverage}
                setMinCoverage={setMinCoverage}
                onlyWeak={onlyWeak}
                setOnlyWeak={setOnlyWeak}
                selected={selected}
                toggleSelected={toggleSelected}
                onOpenWrong={onOpenWrong}
                onOpenMap={() => setMapOpen(true)}
                onRelax={() => {
                  setOnlyWeak(false);
                  setMinCoverage(false);
                  if (selected.length === 0) {
                    setSelected(
                      [...rawHotspots]
                        .sort((a, b) => b.priority - a.priority)
                        .slice(0, 4)
                        .map((r) => r.label),
                    );
                  }
                }}
                cardRef={rankingRef}
              />
            </div>

            <div className="min-w-0 rounded-[12px] border border-line bg-card">
              <div className="border-b border-line px-3 py-2.5">
                <div className="flex items-center gap-2">
                  <span className="text-[12px] font-semibold">先处理这 3 个</span>
                  <span className="text-[11px] text-ink-faint">按影响人数</span>
                </div>
                {priorityHotspots.length === 0 ? (
                  <div className="mt-2 text-[11px] leading-5 text-ink-faint">本班暂无低于 {Math.round(TH.WEAK_RATE * 100)}% 的热点，先保持当前节奏。</div>
                ) : (
                  priorityHotspots.map((h, i) => (
                    <button
                      key={h.label}
                      type="button"
                      onClick={() => onOpenWrong(h.label)}
                      className="flex w-full items-start gap-2 border-b border-dashed border-line py-2 text-left last:border-b-0 hover:bg-card-alt"
                    >
                      <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-danger-soft text-[11px] font-semibold text-danger">
                        {i + 1}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[12px] font-semibold">{displayModuleName(h.label)}</span>
                        <span className="mt-0.5 block truncate text-[11px] text-ink-sub">
                          {h.coverage} 人练过 · {h.below70} 人低于 70%
                        </span>
                      </span>
                      <span className="shrink-0 pt-0.5 text-[11px] text-brand-dark">看错题 →</span>
                    </button>
                  ))
                )}
              </div>

              <BubbleChart rows={domainRows} totalStudents={totalStudents} />

              <div className="border-t border-line px-3 py-2 text-[11px] leading-5 text-ink-faint">
                综合＝学生 overall 均值；域掌握度＝该域全部计分点的加权均值；样本不足的域不判班级短板。
              </div>
            </div>
          </div>

          <MatrixCard
            selected={selectedHotspots}
            students={matrixStudents}
            levelByName={levelByName}
            onRemove={toggleSelected}
            onOpenStudent={onOpenStudent}
            klass={klass}
            onScrollToRanking={() => rankingRef.current?.scrollIntoView({ behavior: "smooth", block: "center" })}
          />
        </>
      )}

      {mapOpen ? (
        <KpointMapDialog
          klass={klass}
          onClose={() => setMapOpen(false)}
          onChanged={() => void loadAll(true)}
        />
      ) : null}
      {idOpen ? (
        <IdentityMergeDialog
          klass={klass}
          onClose={() => setIdOpen(false)}
          onChanged={() => void loadAll(true)}
        />
      ) : null}
    </>
  );
}

function Stat({
  n,
  label,
  tone,
}: {
  n: number;
  label: string;
  tone: "ok" | "warn" | "danger" | "muted";
}) {
  const color = tone === "danger" ? "text-danger" : tone === "warn" ? "text-warn" : tone === "ok" ? "text-ok" : "text-ink-sub";
  return (
    <div className="min-w-[74px] border-line pl-3 text-center min-[1100px]:border-l">
      <div className={cn("tnum text-[20px] font-semibold leading-tight", color)}>{n}</div>
      <div className="text-[11px] text-ink-faint">{label}</div>
    </div>
  );
}

function SupportBand({
  klass,
  rows,
  total,
  redCount,
  amberCount,
  onExport,
  onOpenStudent,
}: {
  klass: string;
  rows: SupportRow[];
  total: number;
  redCount: number;
  amberCount: number;
  onExport: () => void;
  onOpenStudent: (klass: string, student: string) => void;
}) {
  return (
    <div className="mb-3 overflow-hidden rounded-[12px] border border-line bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-card-alt px-3.5 py-2.5">
        <b className="text-[13px] font-semibold">{klassLabel(klass)} · 帮扶名单</b>
        <span className="text-[11px] text-ink-sub">红层 {redCount} · 临界 {amberCount} · 每班独立</span>
        {redCount > 0 ? (
          <span className="rounded-[8px] border border-warn/20 bg-warn-soft px-1.5 py-0.5 text-[11px] text-warn">
            红层优先；先看带「顽固」标记的
          </span>
        ) : (
          <span className="rounded-[8px] border border-ok/20 bg-ok-soft px-1.5 py-0.5 text-[11px] text-ok">
            本班暂无红层，以下为临界关注，按掌握度升序
          </span>
        )}
        <button
          type="button"
          onClick={onExport}
          className="ml-auto text-[11px] text-brand-dark underline-offset-2 hover:underline disabled:opacity-50"
          disabled={total === 0}
        >
          导出名单
        </button>
      </div>
      {rows.length === 0 ? (
        <div className="px-3.5 py-4 text-[11px] text-ink-faint">本班暂无红层或临界学生。</div>
      ) : (
        <div className="grid grid-cols-2 gap-2 px-3 py-2.5 min-[1100px]:grid-cols-3 min-[1501px]:grid-cols-6">
          {rows.map((p) => (
            <button
              key={p.student}
              type="button"
              onClick={() => onOpenStudent(klass, p.student)}
              className="min-w-0 rounded-[8px] border border-line bg-card-alt px-2 py-1.5 text-left transition-[background-color,border-color,transform] duration-[120ms] hover:-translate-y-[0.5px] hover:border-brand/35 hover:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/30"
              title={`打开 ${p.student} 的学情`}
            >
              <span className="flex items-center gap-1.5">
                <span
                  aria-hidden
                  className="h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ background: LEVEL_COLOR[p.level] ?? VIZ.faint }}
                />
                <span className="truncate text-[11px] font-semibold">{p.student}</span>
              </span>
              <span className="mt-1 block truncate text-[11px] text-ink-sub">
                {/* 最差域也 >=85% 时不再硬说它“弱”，改显示分层用的综合值，
                    避免出现「临界关注 · Excel 96%」这种自相矛盾的卡片。 */}
                {p.weak && p.weak.rate < TH.DOMAIN_WEAK_RATE
                  ? `${shortDomain(p.weak.domain)} ${pct(p.weak.rate)}`
                  : p.overall != null
                    ? `综合 ${pct(p.overall)}`
                    : "尚无能力域数据"}
                {p.stubborn_count > 0 ? ` · 顽固 ${p.stubborn_count}` : ""}
              </span>
              <span className="mt-1 flex flex-wrap gap-1">
                {p.recent_below > 0 ? (
                  <span className="rounded-[8px] bg-warn-soft px-1 py-[1px] text-[11px] text-warn">
                    低分 {p.recent_below} 题
                  </span>
                ) : null}
                {p.stubborn_count > 0 ? (
                  <span className="rounded-[8px] bg-danger-soft px-1 py-[1px] text-[11px] text-danger">
                    顽固 {p.stubborn_count}
                  </span>
                ) : null}
              </span>
              <span className="mt-1 block text-[11px] text-brand-dark">看学情 →</span>
            </button>
          ))}
        </div>
        )}
        {total > rows.length ? (
          <div className="px-3.5 pb-2.5 text-[11px] text-ink-faint">
            仅预览前 {rows.length} 人，完整 {total} 人名单请点「导出名单」。
          </div>
        ) : null}
    </div>
  );
}

function DomainHealth({ rows }: { rows: DomainRow[] }) {
  return (
    <div className="mb-3 overflow-hidden rounded-[12px] border border-line bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-card-alt px-3.5 py-2.5">
        <b className="text-[13px] font-semibold">能力域健康</b>
        <span className="text-[11px] text-ink-faint">按题库科目分域（≤6），不随热点数增长</span>
        <span className="ml-auto text-[11px] text-ink-faint">固定域顺序 · 状态标出优先级</span>
      </div>
      <div className="px-3.5">
        {rows.length === 0 ? (
          <div className="py-6 text-center text-[11px] text-ink-faint">暂无可用的能力域数据。</div>
        ) : (
          rows.map((r) => (
            <div
              key={r.name}
              className="grid grid-cols-[minmax(110px,154px)_minmax(70px,1fr)_58px_78px_70px] items-center gap-2.5 border-b border-line py-2 last:border-b-0"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-[12px] font-semibold">
                  <span
                    aria-hidden
                    className="h-[7px] w-[7px] shrink-0 rounded-full"
                    style={{ background: domainStatusColor(r.status) }}
                  />
                  <span className="truncate">{r.name}</span>
                </div>
              </div>
              <div className="min-w-0">
                <div className="text-[11px] text-ink-faint">{r.hotspotCount} 个热点</div>
                <div className="mt-1 h-[7px] overflow-hidden rounded-full bg-viz-0">
                  <i
                    className="block h-full rounded-full transition-[width] duration-300"
                    style={{
                      width: `${Math.max(0, Math.min(1, r.rate ?? 0)) * 100}%`,
                      background: domainStatusColor(r.status),
                    }}
                  />
                </div>
              </div>
              <div className="text-right text-[12px] font-semibold tabular-nums">
                {pct(r.rate, 1)}
                <span className="ml-1 text-[11px] font-normal text-ink-faint">/ {r.coverage}人</span>
              </div>
              <div className={cn("rounded-[8px] border px-1.5 py-1 text-center text-[11px] whitespace-nowrap", domainStatusClass(r.status))}>
                {domainStatusText(r.status)}
              </div>
              <div className="text-right text-[11px] text-ink-sub">
                {r.below70 > 0 ? `${r.below70} 人 <70%` : "—"}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

function HotspotTable({
  rows,
  total,
  query,
  setQuery,
  sortKey,
  setSortKey,
  minCoverage,
  setMinCoverage,
  onlyWeak,
  setOnlyWeak,
  selected,
  toggleSelected,
  onOpenWrong,
  onOpenMap,
  onRelax,
  cardRef,
}: {
  rows: HotspotRow[];
  total: number;
  query: string;
  setQuery: (v: string) => void;
  sortKey: "priority" | "mastery" | "impact";
  setSortKey: (v: "priority" | "mastery" | "impact") => void;
  minCoverage: boolean;
  setMinCoverage: (v: boolean) => void;
  onlyWeak: boolean;
  setOnlyWeak: (v: boolean) => void;
  selected: string[];
  toggleSelected: (label: string) => void;
  onOpenWrong: (label: string) => void;
  onOpenMap: () => void;
  onRelax: () => void;
  cardRef: React.RefObject<HTMLDivElement | null>;
}) {
  // 7.1.0：热点 → 操作提示。老师看到"这个考点弱"就能立刻看"这个操作怎么做"，
  // 数据直接取题库 hints.json，与学生端提示窗同源。
  const [hintLabel, setHintLabel] = useState<string | null>(null);
  return (
    <div ref={cardRef} className="overflow-hidden rounded-[12px] border border-line bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-card-alt px-3.5 py-2.5">
        <b className="text-[13px] font-semibold">薄弱热点排行</b>
        <span className="text-[11px] text-ink-faint">默认 12 条，这里预览 {Math.min(12, total)} 条；不铺 151 列</span>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-card-alt px-3.5 py-2">
        <div className="flex gap-0.5 rounded-[8px] border border-line bg-card p-0.5">
          {([
            ["priority", "按优先级"],
            ["mastery", "按掌握度"],
            ["impact", "按影响人数"],
          ] as const).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setSortKey(key)}
              className={cn(
                "rounded-[8px] px-2 py-1 text-[11px] transition-colors",
                sortKey === key ? "bg-brand font-semibold text-white" : "text-ink-sub hover:text-ink",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <Checkbox
          compact
          checked={minCoverage}
          onChange={setMinCoverage}
          label={`只看练过 ≥ ${TH.MIN_COVERAGE} 人`}
        />
        <Checkbox
          compact
          checked={onlyWeak}
          onChange={setOnlyWeak}
          label={`只看 < ${Math.round(TH.WEAK_RATE * 100)}%`}
        />
        <span className="block w-[150px]">
          <TextInput
            value={query}
            onChange={setQuery}
            placeholder="搜索热点 / 考点"
            className="h-7 rounded-[8px] px-2 text-[11px]"
          />
        </span>
        <span className="ml-auto text-[11px] text-ink-faint">已选 {selected.length} / 最多 {MATRIX_LIMIT} 个</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] border-collapse text-[11px]">
          <thead>
            <tr className="bg-card-alt text-left text-[11px] text-ink-faint">
              <th className="w-6 px-2 py-2 font-medium" />
              <th className="px-2 py-2 font-medium">热点</th>
              <th className="px-2 py-2 font-medium">所属域</th>
              <th className="px-2 py-2 text-right font-medium">练过</th>
              <th className="px-2 py-2 font-medium">掌握度</th>
              <th className="px-2 py-2 text-right font-medium">低于70%</th>
              <th className="px-2 py-2 font-medium">主要错误</th>
              <th className="px-2 py-2 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={8}>
                  <Empty
                    compact
                    title="没有符合筛选条件的热点"
                    hint={`本班没有低于 ${Math.round(TH.WEAK_RATE * 100)}% 的热点时，可以显示全部热点再按掌握度查看`}
                    action={<Button size="sm" variant="outline" onClick={onRelax}>显示全部热点</Button>}
                  />
                </td>
              </tr>
            ) : rows.map((h, i) => {
              const on = selected.includes(h.label);
              const st = cellStyle(h.rate);
              return (
                <tr key={h.label} className="border-t border-line hover:bg-card-alt">
                  <td className="px-2 py-1.5">
                    <Checkbox
                      checked={on}
                      onChange={() => toggleSelected(h.label)}
                      ariaLabel={`把${h.label}加入对比`}
                    />
                  </td>
                  <td className="px-2 py-1.5">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="grid h-[18px] w-[18px] shrink-0 place-items-center rounded-[8px] bg-card-alt text-[11px] font-semibold text-ink-faint">
                        {i + 1}
                      </span>
                      <span className="max-w-[160px] truncate font-semibold" title={h.label}>{displayModuleName(h.label)}</span>
                    </div>
                  </td>
                  <td className="px-2 py-1.5">
                    <span className={cn("rounded-[8px] border px-1.5 py-0.5 text-[11px] whitespace-nowrap", domainBadgeClass(h.domain))}>
                      {shortDomain(h.domain)}
                    </span>
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{h.coverage}</td>
                  <td className="px-2 py-1.5">
                    <div className="flex min-w-[92px] items-center gap-1.5">
                      <span className="h-[6px] w-[48px] shrink-0 overflow-hidden rounded-full bg-viz-0">
                        <i className="block h-full rounded-full" style={{ width: `${Math.max(0, Math.min(1, h.rate)) * 100}%`, background: st.background }} />
                      </span>
                      <b className="w-8 text-right text-[11px] tabular-nums">{pct(h.rate)}</b>
                    </div>
                  </td>
                  <td className={cn("px-2 py-1.5 text-right font-semibold tabular-nums", h.below70 === 0 ? "text-ok" : "text-danger")}>
                    {h.below70}
                  </td>
                  <td className="max-w-[130px] truncate px-2 py-1.5 text-[11px] text-ink-sub" title={h.topError}>
                    {h.topError}
                  </td>
                  <td className="px-2 py-1.5">
                    <div className="flex items-center justify-end gap-1.5 whitespace-nowrap">
                      <button type="button" onClick={() => onOpenWrong(h.label)} className="text-[11px] text-brand-dark hover:underline">
                        看错题
                      </button>
                      <button
                        type="button"
                        onClick={() => setHintLabel(h.label)}
                        className="text-[11px] text-brand-dark hover:underline"
                        title="看这个考点在 Office 2010 里的标准操作路径（与学生端提示同源）"
                      >
                        看提示
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleSelected(h.label)}
                        className={cn(
                          "rounded-[8px] border px-1.5 py-0.5 text-[11px] transition-colors",
                          on ? "border-brand bg-brand-soft font-semibold text-brand-dark" : "border-line-strong text-ink-sub hover:border-brand/40",
                        )}
                      >
                        {on ? "已加入" : "加入对比"}
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line px-3.5 py-1.5 text-[11px] text-ink-faint">
        <span>默认按低掌握度 × 覆盖人数 × 低于 {Math.round(TH.LOW_RATE * 100)}% 人数排序；共 {total} 个符合条件的热点。</span>
        <button type="button" onClick={onOpenMap} className="text-brand-dark hover:underline">
          考点映射
        </button>
        <span className="ml-auto">练过人数 &lt; {TH.MIN_COVERAGE} 的热点不参与班级短板结论</span>
      </div>
      {hintLabel ? (
        <HintOfLabelDialog label={hintLabel} onClose={() => setHintLabel(null)} />
      ) : null}
    </div>
  );
}

function BubbleChart({ rows, totalStudents }: { rows: DomainRow[]; totalStudents: number }) {
  const points = rows.filter((r) => r.coverage > 0 && r.rate != null);
  const maxCoverage = Math.max(totalStudents, ...rows.map((r) => r.coverage), 1);
  return (
    <div className="px-3 py-2">
      <div className="flex items-center gap-2">
        <span className="text-[12px] font-semibold">覆盖度 × 掌握度</span>
        <span className="text-[11px] text-ink-faint">先看证据够不够</span>
      </div>
      <div
        className="relative mt-2 h-[190px] overflow-hidden rounded-[8px] border border-dashed border-line-strong"
        style={{
          background:
            "linear-gradient(to right, rgba(59,130,246,.04), transparent 50%, rgba(59,130,246,.04)), linear-gradient(to bottom, rgba(59,130,246,.04), transparent 50%, rgba(59,130,246,.04))",
        }}
      >
        <span className="absolute left-1.5 top-1.5 text-[11px] leading-4 text-ink-faint">低覆盖 / 高掌握<br />先观察</span>
        <span className="absolute right-1.5 top-1.5 text-right text-[11px] leading-4 text-ink-faint">高覆盖 / 高掌握<br />保持</span>
        <span className="absolute bottom-1.5 left-1.5 text-[11px] leading-4 text-ink-faint">低覆盖 / 低掌握<br />样本不足</span>
        <span className="absolute bottom-1.5 right-1.5 text-right text-[11px] leading-4 text-ink-faint">高覆盖 / 低掌握<br />优先讲</span>
        <span className="absolute left-1/2 top-0 bottom-0 w-px bg-line" />
        <span className="absolute left-0 right-0 top-1/2 h-px bg-line" />
        {points.map((r) => {
          const size = Math.min(34, Math.max(24, 24 + r.below70 * 0.8));
          const left = 10 + (r.coverage / maxCoverage) * 74;
          const top = 8 + (1 - (r.rate ?? 0)) * 74;
          const color = r.coverage < TH.MIN_COVERAGE ? VIZ.faint : (r.rate ?? 0) < 0.5 ? VIZ.red : (r.rate ?? 0) < TH.WEAK_RATE ? VIZ.amber : VIZ.green;
          return (
            <span
              key={r.name}
              title={`${r.name}：${r.coverage} 人练过，掌握度 ${pct(r.rate, 1)}，${r.below70} 人低于 70%`}
              className="absolute grid -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full text-[11px] font-semibold text-white shadow-[0_2px_6px_rgba(20,30,50,.15)] transition-transform duration-150 hover:scale-110"
              style={{
                left: `${left}%`,
                top: `${top}%`,
                width: size,
                height: size,
                background: color,
              }}
            >
              {shortDomain(r.name).slice(0, 4)}
            </span>
          );
        })}
      </div>
      <div className="mt-1.5 text-[11px] text-ink-faint">横轴：练过人数；纵轴：掌握度；气泡大小：低于 70% 人数。</div>
      <div className="mt-0.5 text-[11px] text-ink-faint">样本不足的域只做位置提示，不判班级短板。</div>
    </div>
  );
}

function MatrixCard({
  selected,
  students,
  levelByName,
  onRemove,
  onOpenStudent,
  klass,
  onScrollToRanking,
}: {
  selected: HotspotRow[];
  students: DiagnosisOverview["students"];
  levelByName: Map<string, string>;
  onRemove: (label: string) => void;
  onOpenStudent: (klass: string, student: string) => void;
  klass: string;
  onScrollToRanking: () => void;
}) {
  return (
    <div className="mt-3 overflow-hidden rounded-[12px] border border-line bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-card-alt px-3.5 py-2.5">
        <b className="text-[13px] font-semibold">对比矩阵</b>
        <span className="text-[11px] text-ink-faint">只显示老师勾选的热点，最多 {MATRIX_LIMIT} 列</span>
        <span className="ml-auto text-[11px] text-ink-faint">已选 {selected.length} 个热点 · {students.length} 名学生</span>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-card-alt px-3.5 py-2">
        {selected.map((h) => (
          <span key={h.label} className="inline-flex items-center gap-1 rounded-full border border-brand/25 bg-brand-soft px-2 py-0.5 text-[11px] text-brand-dark">
            {displayModuleName(h.label)}
            <button type="button" onClick={() => onRemove(h.label)} aria-label={`移除${h.label}`} className="text-[11px] opacity-65 hover:opacity-100">×</button>
          </span>
        ))}
        <button type="button" onClick={onScrollToRanking} className="rounded-[8px] border border-line-strong bg-card px-1.5 py-0.5 text-[11px] text-ink-sub hover:border-brand/40">
          从排行继续添加
        </button>
        <span className="ml-auto text-[11px] text-ink-faint">点单元格查看该生该热点的学情</span>
      </div>
      {selected.length === 0 ? (
        <div className="px-3.5 py-8 text-center text-[11px] text-ink-faint">先在「薄弱热点排行」里勾选 1–8 个热点。</div>
      ) : (
        <div className="max-h-[300px] overflow-auto">
          <table className="w-full border-collapse text-[11px]">
            <thead>
              <tr className="bg-card-alt text-left text-[11px] text-ink-faint">
                <th className="sticky left-0 top-0 z-30 min-w-[98px] bg-card-alt px-2.5 py-2 font-medium">学生</th>
                {selected.map((h) => (
                  <th key={h.label} className="sticky top-0 z-20 min-w-[96px] whitespace-nowrap bg-card-alt px-2 py-2 text-center font-medium" title={h.label}>
                    {displayModuleName(h.label)}
                  </th>
                ))}
                <th className="sticky right-0 top-0 z-30 min-w-[54px] bg-card-alt px-2 py-2 text-center font-medium">综合</th>
              </tr>
            </thead>
            <tbody>
              {students.map((s) => {
                const level = levelByName.get(s.student) ?? s.level;
                return (
                  <tr key={s.student} className="border-t border-line hover:bg-card-alt/60">
                    <td className="sticky left-0 z-10 bg-card px-2.5 py-1.5">
                      <span className="flex items-center gap-1.5">
                        <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: LEVEL_COLOR[level] ?? VIZ.faint }} />
                        <span className="max-w-[74px] truncate font-medium" title={s.student}>{s.student}</span>
                        <span className="text-[11px] text-ink-faint">{LEVEL_TEXT[level] ?? ""}</span>
                      </span>
                    </td>
                    {selected.map((h) => {
                      const v = s.mastery?.[h.label];
                      const st = cellStyle(v);
                      return (
                        <td key={h.label} className="px-1 py-1 text-center">
                          <button
                            type="button"
                            onClick={() => onOpenStudent(klass, s.student)}
                            title={`${s.student} · ${h.label}：${pct(v, 1)}`}
                            className="inline-block min-w-[39px] rounded-[8px] px-1.5 py-1 text-[11px] font-semibold transition-transform duration-[120ms] hover:scale-[1.04] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/30"
                            style={st}
                          >
                            {v == null ? "—" : Math.round(v * 100)}
                          </button>
                        </td>
                      );
                    })}
                    <td className="sticky right-0 z-10 bg-card px-1 py-1 text-center">
                      <span className="inline-block min-w-[39px] rounded-[8px] px-1.5 py-1 text-[11px] font-semibold" style={cellStyle(s.overall)}>
                        {s.overall == null ? "—" : Math.round(s.overall * 100)}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3 border-t border-line px-3.5 py-2 text-[11px] text-ink-faint">
        <Legend color={VIZ.red} label="薄弱 <50" />
        <Legend color={VIZ.amber} label="临界 50–79" />
        <Legend color={VIZ.green} label="达标 ≥80" />
        <Legend color={VIZ.none} label="无数据" />
        <span className="ml-auto">排行榜里勾选热点 → 这里只显示选中的列</span>
      </div>
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <i className="h-[9px] w-[9px] rounded-[8px]" style={{ background: color }} />
      {label}
    </span>
  );
}

function LearnSkeleton() {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <div className="h-5 w-12 animate-pulse rounded bg-card-alt" />
        <div className="ml-auto h-5 w-24 animate-pulse rounded-full bg-card-alt" />
      </div>
      <div className="h-[82px] animate-pulse rounded-[12px] border border-line bg-card" />
      <div className="h-[110px] animate-pulse rounded-[12px] border border-line bg-card" />
      <div className="grid grid-cols-1 gap-3 min-[1501px]:grid-cols-[minmax(0,1fr)_300px]">
        <div className="space-y-3">
          <div className="h-[260px] animate-pulse rounded-[12px] border border-line bg-card" />
          <div className="h-[360px] animate-pulse rounded-[12px] border border-line bg-card" />
        </div>
        <div className="h-[360px] animate-pulse rounded-[12px] border border-line bg-card" />
      </div>
    </div>
  );
}

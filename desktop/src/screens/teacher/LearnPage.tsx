/* 学情追踪诊断 · 教师端「学情」页（5.0.2 重构）
 *
 * 一屏三件事：**这个班什么水平 / 哪里最差 / 谁要管**。
 *
 * 相比 5.0.1 的改动（都来自实测，不是口味）：
 *   1. **热力图列数不再随题量增长**：主视图换成「能力域」（按题库科目分组，
 *      ≤6 列）。原来一列一个考点，一个班一学期必然几十上百列 —— 实测 59 列、
 *      表格实宽 3456px 塞进 1132px 的卡片，横着只有 1/3 可见。考点明细降为
 *      二级视图（点域进入），默认只显示最差的 12 个，可展开。
 *   2. **KPI 口径统一**：原来「后进生（红层）」读 overview.summary（纯掌握度）
 *      显示 0，而旁边 Tab 读 laggards（多信号）显示 35，同屏两个数打架。
 *      现在整条诊断带的数字**全部来自 laggards**。
 *   3. **后进生 Tab 取消**，红层名单直接常驻右栏 —— "哪里差"和"谁要管"同屏。
 *   4. 术语降级：「近因加权」「顽固点」只在 tooltip/说明里出现。
 *
 * 数据全部来自内核 /api/teacher/diagnosis/*，前端只做呈现，不自己算掌握度。
 * ★ 默认按 klass 跨课堂聚合（绕过课中本堂锁定）—— 学情追踪要的就是跨课堂。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { Tooltip } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";
import { ApiError } from "@/lib/api";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import type {
  DiagnosisOverview,
  DiagnosisLaggards,
  IdentityPending,
} from "@/lib/apiTeacher";
import Empty from "@/components/ui/Empty";
import KpointMapDialog from "@/components/KpointMapDialog";
import IdentityMergeDialog from "@/components/IdentityMergeDialog";

const REFRESH_GAP = 15000;
/** 考点明细默认只显示"最差的 N 个"，其余折叠 */
const MODULE_PAGE = 12;

/* 掌握度 → 语义色（5.0.3：改用 viz 令牌，不再自造 hex。
   原来这里写 #DC2626 / #D97706 / #10B981，跟 tokens 里的语义色是两套红橙绿，
   同一屏上"未达标"的徽标和热力图的格子颜色不一样，看着像两个产品。） */
function cellStyle(rate: number | null | undefined): { bg: string; fg: string } {
  if (rate == null) return { bg: "bg-viz-0", fg: "text-ink-faint" };
  if (rate < 0.5) {
    return rate < 0.4
      ? { bg: "bg-viz-1", fg: "text-white" }
      : { bg: "bg-viz-2", fg: "text-[#7A1010]" };
  }
  if (rate < 0.8) {
    return rate < 0.65
      ? { bg: "bg-viz-3", fg: "text-white" }
      : { bg: "bg-viz-4", fg: "text-[#7A5800]" };
  }
  return rate >= 0.9
    ? { bg: "bg-ok", fg: "text-white" }
    : { bg: "bg-viz-5", fg: "text-[#0F6E56]" };
}

const levelDot: Record<string, string> = {
  red: "bg-danger",
  amber: "bg-warn",
  green: "bg-ok",
  muted: "bg-[#C2CAD6]",
};

export default function LearnPage({
  filter,
  onOpenStudent,
}: {
  filter: TeacherFilter;
  onOpenStudent: (klass: string, student: string) => void;
}) {
  const klass = filter.klass || "";

  const [overview, setOverview] = useState<DiagnosisOverview | null>(null);
  const [laggards, setLaggards] = useState<DiagnosisLaggards | null>(null);
  const [identity, setIdentity] = useState<IdentityPending>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [mapOpen, setMapOpen] = useState(false);
  const [idOpen, setIdOpen] = useState(false);
  /** 视图：能力域（主）/ 考点明细（二级） */
  const [view, setView] = useState<"domain" | "module">("domain");
  /** 考点明细里锁定的能力域（空 = 全部考点） */
  const [domain, setDomain] = useState("");
  const [showAllModules, setShowAllModules] = useState(false);

  /* 15 秒轮询 + 手动刷新 + 对话框 onChanged 会叠请求 → 防重入闸 */
  const inflight = useRef(false);
  const loadAll = useCallback(
    async (silent = false) => {
      if (!klass) {
        setLoading(false);
        return;
      }
      if (inflight.current) return;
      inflight.current = true;
      if (!silent) setLoading(true);
      try {
        const [ov, lg, idp] = await Promise.all([
          teacherApi.diagnosisOverview(klass),
          teacherApi.diagnosisLaggards(klass),
          teacherApi.diagnosisIdentity().catch(() => [] as IdentityPending),
        ]);
        setOverview(ov);
        setLaggards(lg);
        /* 后端曾把 identity 包成 {items:[...]}，前端当数组 .find() → 白屏。
           这里运行时归一化，接口再漂移也带不崩整页。 */
        setIdentity(Array.isArray(idp) ? idp : []);
        setErr(null);
      } catch (e) {
        if (!silent) setErr(e instanceof ApiError ? e.message : "读不到学情数据");
      } finally {
        inflight.current = false;
        setLoading(false);
      }
    },
    [klass],
  );

  useEffect(() => {
    void loadAll();
    const t = window.setInterval(() => void loadAll(true), REFRESH_GAP);
    return () => window.clearInterval(t);
  }, [loadAll]);

  /* 换班时回到能力域视图 */
  useEffect(() => {
    setView("domain");
    setDomain("");
    setShowAllModules(false);
  }, [klass]);

  const pendingKlass = useMemo(
    () => (Array.isArray(identity)
      ? identity.find((g) => g?.klass === klass)?.names ?? []
      : []),
    [identity, klass],
  );
  const pendingCount = pendingKlass.length;

  const domains = overview?.domains ?? [];
  const domainMatrix = overview?.domain_matrix ?? {};
  const modDomain = overview?.mod_domain ?? {};

  /* 诊断带：结论句 + 三个数（全部来自 laggards，与右栏同源） */
  const diag = useMemo(() => {
    if (!overview) return null;
    const vals = domains
      .map((d) => domainMatrix[d])
      .filter((v): v is number => v != null);
    const avg = vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : null;
    /* 最短的板：域均值最低的那个 */
    let worst = "";
    let worstRate: number | null = null;
    for (const d of domains) {
      const v = domainMatrix[d];
      if (v == null) continue;
      if (worstRate == null || v < worstRate) {
        worst = d;
        worstRate = v;
      }
    }
    const lowInWorst = worst
      ? (overview.students ?? []).filter(
          (s) => (s.domains?.[worst] ?? 1) < 0.7,
        ).length
      : 0;
    const red = laggards?.summary?.red ?? 0;
    const amber = laggards?.summary?.amber ?? 0;
    const green = laggards?.summary?.green ?? 0;
    const stubborn = (laggards?.red ?? []).filter(
      (p) => (p.stubborn_count ?? 0) > 0,
    ).length;
    return { avg, worst, worstRate, lowInWorst, red, amber, green, stubborn };
  }, [overview, domains, domainMatrix, laggards]);

  /* 学生行过滤 */
  const rows = useMemo(() => {
    if (!overview) return [];
    const kw = query.trim().toLowerCase();
    return (overview.students ?? []).filter(
      (s) => !kw || String(s?.student ?? "").toLowerCase().includes(kw),
    );
  }, [overview, query]);

  /* 考点明细的列：锁定域 → 该域考点；全部 → 全班最差的 N 个 */
  const moduleCols = useMemo(() => {
    if (!overview) return [] as string[];
    const all = overview.modules ?? [];
    const scoped = domain
      ? all.filter((m) => (modDomain[m] || "其它") === domain)
      : all;
    if (showAllModules || scoped.length <= MODULE_PAGE) return scoped;
    const cm = overview.class_matrix ?? {};
    return [...scoped]
      .sort((a, b) => (cm[a] ?? 2) - (cm[b] ?? 2))
      .slice(0, MODULE_PAGE);
  }, [overview, domain, modDomain, showAllModules]);

  const moduleTotal = useMemo(() => {
    if (!overview) return 0;
    const all = overview.modules ?? [];
    return domain ? all.filter((m) => (modDomain[m] || "其它") === domain).length : all.length;
  }, [overview, domain, modDomain]);

  /* 全班最薄弱的 5 个考点（点一个 → 进考点明细并锁定所属域） */
  const weakPoints = useMemo(() => {
    if (!overview) return [];
    const cm = overview.class_matrix ?? {};
    return Object.entries(cm)
      .filter(([, v]) => v != null)
      .map(([m, v]) => ({ m, v: v as number, d: modDomain[m] || "其它" }))
      .sort((a, b) => a.v - b.v)
      .slice(0, 5);
  }, [overview, modDomain]);

  /* 右栏：红层（没有红层时退回黄层头几个） */
  const rail = useMemo(() => {
    const red = laggards?.red ?? [];
    if (red.length > 0) return { list: red, tone: "red" as const, total: red.length };
    const amber = laggards?.amber ?? [];
    return { list: amber.slice(0, 12), tone: "amber" as const, total: amber.length };
  }, [laggards]);

  if (!klass) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
        <div className="text-[13px] font-medium text-ink">学情追踪诊断</div>
        <div className="max-w-[420px] text-[13px] leading-relaxed text-ink-faint">
          请先在顶栏选择班级。学情按班级跨课堂聚合（绕过课中本堂锁定），
          选好班级后会给出能力域掌握度、最薄弱的考点，以及现在最该管的几个人。
        </div>
      </div>
    );
  }

  if (loading && !overview) {
    return (
      <div className="py-16 text-center text-[13px] text-ink-faint">正在读取学情…</div>
    );
  }

  const empty = (overview?.summary?.total ?? 0) === 0;

  return (
    <>
      {err ? (
        <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] text-danger">
          {err}
        </div>
      ) : null}

      {/* ---------------- 顶部工具条 ---------------- */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="flex overflow-hidden rounded-[8px] border border-line bg-card-alt p-0.5">
          {(
            [
              ["domain", "能力域"],
              ["module", "考点明细"],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => setView(k)}
              className={cn(
                "rounded-[8px] px-3 py-1 text-[12px] font-medium transition-colors dur-fast",
                view === k
                  ? "bg-card text-brand-dark shadow-[0_1px_2px_rgba(27,34,51,.10)]"
                  : "text-ink-sub hover:text-ink",
              )}
            >
              {label}
            </button>
          ))}
        </div>

        <Badge
          tone="brand"
          title={`跨 ${overview?.summary?.lesson_count ?? 0} 堂课聚合（含本堂尚未归档的数据）`}
        >
          {(overview?.summary?.lesson_count ?? 0) > 0
            ? `${overview?.summary?.lesson_count} 堂课 · ${klassLabel(klass)}`
            : `暂无历史 · ${klassLabel(klass)}`}
        </Badge>

        {pendingCount > 0 ? (
          <button
            type="button"
            onClick={() => setIdOpen(true)}
            title="有姓名还没核验 / 合并，确认后跨课堂数据才归到同一人"
            className="inline-flex cursor-pointer items-center gap-1 whitespace-nowrap rounded-full border border-warn/25 bg-warn-soft px-2 py-0.5 text-[12px] font-medium text-warn"
          >
            {pendingCount} 个姓名待确认
          </button>
        ) : (
          <Badge tone="ok">姓名已核验</Badge>
        )}

        <span className="ml-auto flex items-center gap-2">
          {/* ★ TextInput 自带 w-full，直接传 w-[150px] 会被它压回去（Tailwind
              里两个 width 工具类的先后由生成顺序决定，不按 class 书写顺序）。
              所以用定宽外壳把宽度锁死。 */}
          <span className="block w-[150px]">
            <TextInput
              value={query}
              onChange={setQuery}
              placeholder="搜索学生…"
              className="h-8 text-[12px]"
            />
          </span>
          <Button size="sm" variant="outline" onClick={() => setIdOpen(true)}>
            身份核验
          </Button>
          <Button size="sm" variant="outline" onClick={() => setMapOpen(true)}>
            映射维护
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void loadAll()}>
            刷新
          </Button>
        </span>
      </div>

      {empty ? (
        <div className="rounded-[12px] border border-line bg-card">
          <Empty
            title="这个班还没有成绩"
            hint="学生做完题点「评分上报」后，这里会给出能力域掌握度与分层"
          />
        </div>
      ) : (
        <>
          {/* ---------------- 诊断带（替代 4 张 KPI 卡） ---------------- */}
          {diag ? (
            <div className="mb-3 grid items-center gap-3 rounded-[12px] border border-line bg-card px-4 py-3 sm:grid-cols-[1fr_auto_auto_auto]">
              <div className="min-w-0">
                <div className="text-[13px] leading-6">
                  这个班 <b className="tnum">综合 {fmtPct(diag.avg)}</b>
                  {diag.worst ? (
                    <>
                      {"，"}
                      <b className={toneText(diag.worstRate)}>
                        {shortDomain(diag.worst)} 是最短的一块板（{fmtPct(diag.worstRate)}）
                      </b>
                    </>
                  ) : null}
                </div>
                <div className="mt-0.5 text-[12px] text-ink-sub">
                  {diag.worst && diag.lowInWorst > 0
                    ? `${diag.lowInWorst} 人 ${shortDomain(diag.worst)} 低于 70%`
                    : "各域相对均衡"}
                  {diag.stubborn > 0 ? `，其中 ${diag.stubborn} 人跨 2 堂课以上反复错` : ""}
                </div>
              </div>
              <DiagNum v={diag.red} k="红层待帮扶" tone="danger" />
              <DiagNum v={diag.amber} k="临界关注" tone="warn" />
              <DiagNum v={diag.green} k="扎实" tone="ok" />
            </div>
          ) : null}

          {/* ---------------- 主体：热力图 + 红层常驻栏 ---------------- */}
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1fr_290px]">
            <div className="min-w-0">
              <div className="rounded-[12px] border border-line bg-card">
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-3.5 py-2.5">
                  <div className="text-[13px] font-semibold">
                    {view === "domain" ? "能力域掌握度" : "考点明细"}
                  </div>
                  {view === "module" && domain ? (
                    <button
                      type="button"
                      onClick={() => {
                        setDomain("");
                        setShowAllModules(false);
                      }}
                      className="rounded-full border border-line bg-card-alt px-2 py-0.5 text-[12px] text-ink-sub hover:text-ink"
                      title="回到全部考点"
                    >
                      {domain} ✕
                    </button>
                  ) : null}
                  <div className="ml-auto flex items-center gap-2.5 text-[11px] text-ink-faint">
                    <Legend color="var(--color-viz-1)" label="薄弱 <50" />
                    <Legend color="var(--color-viz-3)" label="临界 50–79" />
                    <Legend color="var(--color-ok)" label="达标 ≥80" />
                    <Legend color="var(--color-viz-0)" label="无数据" />
                  </div>
                </div>

                {/* 矩阵自己滚：表头 + 学生列双向吸附，一屏看完全班，
                    不用整页上下找（原来 37 行会把下面"薄弱考点"顶到看不见） */}
                <div className="max-h-[calc(100vh-306px)] overflow-auto">
                  <table className="w-full border-collapse text-[11px]">
                    <thead>
                      <tr className="bg-card-alt text-ink-faint">
                        <th className="sticky left-0 top-0 z-30 bg-card-alt px-2.5 py-2 text-left font-medium">
                          学生
                        </th>
                        {view === "domain"
                          ? domains.map((d) => (
                              <th key={d} className="px-1 py-2 text-center font-medium">
                                <button
                                  type="button"
                                  onClick={() => {
                                    setDomain(d);
                                    setView("module");
                                    setShowAllModules(false);
                                  }}
                                  className="w-full whitespace-nowrap rounded-[4px] px-1 py-0.5 hover:bg-brand-soft hover:text-brand-dark"
                                  title={`点开看 ${d} 下的 ${(overview?.modules_of_domain?.[d] ?? []).length} 个考点`}
                                >
                                  {shortDomain(d)}
                                </button>
                              </th>
                            ))
                          : moduleCols.map((m) => (
                              <th
                                key={m}
                                className="whitespace-nowrap px-1.5 py-2 text-center font-medium"
                                title={m}
                              >
                                {m}
                              </th>
                            ))}
                        <th className="px-1.5 py-2 text-center font-medium">综合</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((s) => (
                        <tr
                          key={s.student}
                          onClick={() => onOpenStudent(klass, s.student)}
                          className="cursor-pointer border-t border-line/60 hover:bg-card-alt/60"
                          title="点开看该生个人纵向学情"
                        >
                          <td className="sticky left-0 z-10 bg-card px-2.5 py-1.5 text-left">
                            <span className="flex items-center gap-1.5">
                              <span
                                className={cn(
                                  "h-2 w-2 shrink-0 rounded-full",
                                  levelDot[s.level],
                                )}
                              />
                              <span className="max-w-[92px] truncate font-medium">
                                {s.student}
                              </span>
                            </span>
                          </td>
                          {(view === "domain" ? domains : moduleCols).map((k) => {
                            const v =
                              view === "domain"
                                ? s.domains?.[k]
                                : s.mastery?.[k];
                            const st = cellStyle(v);
                            return (
                              <td key={k} className="px-1 py-1 text-center">
                                <span
                                  className={cn(
                                    "inline-block h-[22px] w-[44px] rounded-[4px] leading-[22px]",
                                    st.bg,
                                    st.fg,
                                  )}
                                >
                                  {v == null ? "—" : Math.round(v * 100)}
                                </span>
                              </td>
                            );
                          })}
                          <td className="px-1 py-1 text-center">
                            <span
                              className={cn(
                                "inline-block h-[22px] w-[44px] rounded-[4px] leading-[22px]",
                                cellStyle(s.overall).bg,
                                cellStyle(s.overall).fg,
                              )}
                            >
                              {s.overall == null ? "—" : Math.round(s.overall * 100)}
                            </span>
                          </td>
                        </tr>
                      ))}
                      {/* 班级汇总行 */}
                      <tr className="border-t-2 border-line bg-card-alt/70 font-semibold">
                        <td className="sticky left-0 z-10 bg-card-alt px-2.5 py-1.5 text-left text-ink-sub">
                          全班
                        </td>
                        {(view === "domain" ? domains : moduleCols).map((k) => {
                          const v =
                            view === "domain"
                              ? domainMatrix[k]
                              : (overview?.class_matrix ?? {})[k];
                          const st = cellStyle(v);
                          return (
                            <td key={k} className="px-1 py-1 text-center">
                              <span
                                className={cn(
                                  "inline-block h-[22px] w-[44px] rounded-[4px] leading-[22px]",
                                  st.bg,
                                  st.fg,
                                )}
                              >
                                {v == null ? "—" : Math.round(v * 100)}
                              </span>
                            </td>
                          );
                        })}
                        <td className="px-1 py-1 text-center text-[11px] text-ink-faint">
                          —
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div className="flex flex-wrap items-center gap-2 border-t border-line px-3.5 py-1.5 text-[11px] text-ink-faint">
                  <span>
                    {view === "domain"
                      ? "单元格＝该生该能力域的跨课掌握度(%)；点域表头可下钻到该域的考点明细。"
                      : `共 ${moduleTotal} 个考点${moduleTotal > moduleCols.length && !showAllModules ? `，当前按掌握度升序显示最差的 ${moduleCols.length} 个` : ""}。`}
                  </span>
                  {view === "module" && moduleTotal > MODULE_PAGE ? (
                    <button
                      type="button"
                      onClick={() => setShowAllModules((v) => !v)}
                      className="text-brand-dark hover:underline"
                    >
                      {showAllModules ? "只看最差的 12 个" : `展开全部 ${moduleTotal} 个`}
                    </button>
                  ) : null}
                  <span className="ml-auto">点任意学生下钻个人报告</span>
                </div>
              </div>

              {/* 全班最薄弱的考点 */}
              {weakPoints.length > 0 ? (
                <div className="mt-3 rounded-[12px] border border-line bg-card px-3.5 py-2.5">
                  <div className="mb-1.5 flex items-center gap-2">
                    <span className="text-[13px] font-semibold">全班最薄弱的考点</span>
                    <span className="text-[11px] text-ink-faint">
                      点一个看该考点下的错题
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {weakPoints.map((w) => (
                      <button
                        key={w.m}
                        type="button"
                        onClick={() => {
                          setDomain(w.d);
                          setView("module");
                          setShowAllModules(true);
                        }}
                        className={cn(
                          "rounded-full px-2 py-0.5 text-[12px]",
                          w.v < 0.5
                            ? "bg-danger-soft text-danger"
                            : "bg-warn-soft text-warn",
                        )}
                        title={`${w.d} · 全班均值 ${fmtPct(w.v)}`}
                      >
                        {w.m} {fmtPct(w.v)}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>

            {/* ---------------- 红层常驻栏（原「后进生」Tab） ---------------- */}
            <div className="self-start rounded-[12px] border border-line bg-card xl:sticky xl:top-0">
              <div className="flex items-center gap-2 border-b border-line px-3 py-2">
                <span className="text-[13px] font-semibold">
                  {rail.tone === "red" ? "现在最该管的" : "临界关注"}
                </span>
                <Badge tone={rail.tone === "red" ? "danger" : "warn"}>
                  {rail.total} 人
                </Badge>
              </div>
              <div className="thin-scroll max-h-[420px] overflow-y-auto p-1.5">
                {rail.list.length === 0 ? (
                  <div className="py-8 text-center text-[12px] text-ink-faint">
                    这一层暂时没有人。
                  </div>
                ) : (
                  rail.list.map((p) => {
                    const worst = worstDomainOf(
                      overview?.students?.find((x) => x.student === p.student)
                        ?.domains,
                    );
                    return (
                      <button
                        key={p.student}
                        type="button"
                        onClick={() => onOpenStudent(klass, p.student)}
                        className="flex w-full items-center gap-2 rounded-[8px] px-1.5 py-1.5 text-left hover:bg-card-alt"
                        title="看个人学情"
                      >
                        <span
                          className={cn(
                            "h-2 w-2 shrink-0 rounded-full",
                            levelDot[p.level] ?? levelDot.muted,
                          )}
                        />
                        <span className="min-w-0 flex-1 truncate text-[12px] font-medium">
                          {p.student}
                        </span>
                        {/* ★ 5.0.3：原来"最差科目"和"顽固数"是两个标签 + 一个"看"，
                            290px 宽的右栏里挤成两行。并成一个标签：
                            「PPT 40 · 顽固 6」，一眼读完，也不再需要"看"字（整行本来就是按钮）。 */}
                        {worst || p.stubborn_count > 0 ? (
                          <Tooltip
                            text={
                              (worst
                                ? `最差能力域：${worst.domain} ${Math.round(worst.rate * 100)}%`
                                : "") +
                              (p.stubborn_count > 0
                                ? `　跨 2 堂课以上仍错的考点 ${p.stubborn_count} 个`
                                : "")
                            }
                          >
                            <span
                              className={cn(
                                "shrink-0 whitespace-nowrap rounded-[4px] px-1.5 py-0.5 text-[11px]",
                                worst && worst.rate < 0.5
                                  ? "bg-danger-soft text-danger"
                                  : "bg-warn-soft text-warn",
                              )}
                            >
                              {worst ? (
                                <>
                                  {shortDomain(worst.domain)}{" "}
                                  <b className="tnum font-semibold">
                                    {Math.round(worst.rate * 100)}
                                  </b>
                                </>
                              ) : null}
                              {p.stubborn_count > 0 ? (
                                <span className="text-ink-sub">
                                  {worst ? " · " : ""}顽固 {p.stubborn_count}
                                </span>
                              ) : null}
                            </span>
                          </Tooltip>
                        ) : null}
                      </button>
                    );
                  })
                )}
              </div>
              <div className="border-t border-line px-3 py-1.5 text-[11px] text-ink-faint">
                分层＝掌握度 + 跨堂顽固点 + 近 30 天低分堂次，与诊断带同源。
              </div>
            </div>
          </div>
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

/* ------------------------------------------------------------------ 小件 */

function DiagNum({
  v,
  k,
  tone,
}: {
  v: number;
  k: string;
  tone: "danger" | "warn" | "ok";
}) {
  const color =
    tone === "danger" ? "text-danger" : tone === "warn" ? "text-warn" : "text-ok";
  return (
    <div className="min-w-[76px] border-l border-line pl-3 text-center">
      <div className={cn("tnum text-[20px] font-semibold leading-tight", color)}>{v}</div>
      <div className="text-[11px] text-ink-faint">{k}</div>
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span
        className="inline-block h-[10px] w-[10px] rounded-[4px]"
        style={{ background: color }}
      />
      {label}
    </span>
  );
}

function fmtPct(v: number | null | undefined): string {
  return v == null ? "—" : `${Math.round(v * 100)}%`;
}

function toneText(v: number | null | undefined): string {
  if (v == null) return "text-ink";
  if (v < 0.5) return "text-danger";
  if (v < 0.8) return "text-warn";
  return "text-ok";
}

/** 「Word 文字处理」→「Word」：列头/标签只放短名，全名放 tooltip（title） */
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

/** 找出某人最差的能力域（右栏标签用） */
function worstDomainOf(
  m: Record<string, number> | undefined,
): { domain: string; rate: number } | null {
  if (!m) return null;
  let best: { domain: string; rate: number } | null = null;
  for (const [k, v] of Object.entries(m)) {
    if (v == null) continue;
    if (!best || v < best.rate) best = { domain: k, rate: v };
  }
  return best;
}

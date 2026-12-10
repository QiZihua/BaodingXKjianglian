/* 教师端「进度」页（5.2.1 重做）
 *
 * 旧版的问题：
 *   1. 只有「下发即自动」一条自动记录；老师口头讲、学生自己练的题都不算，
 *      进度靠老师记得去点「记录本班进度」—— 不无感，也不扎实。
 *   2. 概览只有百分比和「已讲 x/73」，看不出这个数字是自动、手动还是练出来的，
 *      也看不到最近一次记录是什么时候。
 *   3. 详情只有两列题目清单，没有记录流水；老师无法回溯“这节课到底记了什么”。
 *
 * 这版的口径：
 *   已覆盖 = 下发(auto) ∪ 口头补记(manual) ∪ 学生实际练过(observed) − 取消(undo)。
 *   observed 由内核从 lesson_reports / reports 自动补，老师不需要再点一遍；
 *   显式取消会写 undo，优先级高于 observed，取消后不会被自动补回来。
 *
 * 信息层级：
 *   全部班级：每班覆盖率 + 自动/手动/练过构成 + 最近活动 + 落后科目；
 *   本班详情：科目 → 记录流水 → 未覆盖/已覆盖题目（可补记、可取消、可去讲）。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { useToast } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";
import { ApiError, api, type BankTree, type SubjectGroup, type QuestionBrief } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { TeachProgress } from "@/lib/apiTeacher";

const REFRESH_GAP = 15000;
const FOLD_ROWS = 10;
const OP_KEYS = ["word", "excel", "ppt", "win", "net"];

type Ov = {
  klass: string;
  qids: number[];
  lastAt: number;
  observed?: number;
  sources?: { auto: number; manual: number; observed: number };
  taught?: Record<string, string>;
};

function ago(ts: number): string {
  if (!ts) return "还没开始";
  const d = Math.floor((Date.now() / 1000 - ts) / 86400);
  if (d <= 0) return "今天";
  if (d === 1) return "昨天";
  if (d < 30) return `${d} 天前`;
  return new Date(ts * 1000).toLocaleDateString("zh-CN");
}

function lastSeenLabel(ts: number): string {
  if (!ts) return "—";
  const s = Math.floor(Date.now() / 1000 - ts);
  if (s < 3600) return "刚刚";
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  return ago(ts);
}

function barClass(rate: number): string {
  return rate >= 0.8 ? "bg-ok" : rate >= 0.5 ? "bg-warn" : "bg-danger";
}

const SOURCE_TEXT: Record<string, string> = {
  auto: "下发自动",
  manual: "口头补记",
  observed: "学生练过",
  undo: "已取消",
};

function sourceClass(src: string | undefined): string {
  if (src === "auto") return "bg-ok-soft text-ok";
  if (src === "manual") return "bg-brand-soft text-brand-dark";
  if (src === "observed") return "bg-card-alt text-ink-sub";
  return "bg-danger-soft text-danger";
}

function sourceLabel(src: string | undefined): string {
  return SOURCE_TEXT[src || ""] || "未记录";
}

export default function ProgressPage({
  onGoTeach,
  inClass = false,
  sessionKlass = "",
}: {
  onGoTeach: (klass: string, qid?: number) => void;
  inClass?: boolean;
  sessionKlass?: string;
}) {
  const toast = useToast();
  const [ov, setOv] = useState<Ov[]>([]);
  const [tree, setTree] = useState<BankTree | null>(null);
  const [mode, setMode] = useState<"overview" | "detail">("overview");
  const [klass, setKlass] = useState("");
  const [subject, setSubject] = useState("");
  const [history, setHistory] = useState<TeachProgress[]>([]);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState<"todo" | "done">("todo");
  const [showAll, setShowAll] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(0);
  const [markBusy, setMarkBusy] = useState(0);
  const busy = useRef(false);

  const load = useCallback(async (silent = false) => {
    if (busy.current) return;
    busy.current = true;
    if (!silent) setLoading(true);
    try {
      const [o, t] = await Promise.all([
        teacherApi.teachProgressOverview(),
        api.bankTree(),
      ]);
      setOv(o?.items ?? []);
      setTree(t ?? null);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到进度或题库");
    } finally {
      setLoading(false);
      busy.current = false;
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(true), REFRESH_GAP);
    return () => window.clearInterval(t);
  }, [load]);

  useEffect(() => {
    if (inClass && sessionKlass) {
      setKlass(sessionKlass);
      setSubject("");
      setMode("detail");
    }
  }, [inClass, sessionKlass]);

  const refreshHistory = useCallback(async (k: string, alive?: () => boolean) => {
    if (!k) {
      setHistory([]);
      return;
    }
    setDetailLoading(true);
    try {
      const h = await teacherApi.teachProgressHistory(k, 200);
      if (!alive || alive()) setHistory(h ?? []);
    } catch {
      if (!alive || alive()) setHistory([]);
    } finally {
      if (!alive || alive()) setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (mode !== "detail" || !klass) {
      setHistory([]);
      return;
    }
    let live = true;
    void refreshHistory(klass, () => live);
    return () => {
      live = false;
    };
  }, [klass, mode, refreshHistory]);

  const groups: SubjectGroup[] = tree?.groups ?? [];
  const opGroups = useMemo(() => groups.filter((g) => OP_KEYS.includes(g.key)), [groups]);
  const opTotal = useMemo(() => opGroups.reduce((n, g) => n + g.count, 0), [opGroups]);

  useEffect(() => {
    if (subject || !opGroups.length) return;
    const withDone = opGroups.find((g) => g.questions.some((q) => (ov.find((o) => o.klass === klass)?.qids ?? []).includes(q.id)));
    setSubject((withDone ?? opGroups[0]).key);
  }, [opGroups, subject, ov, klass]);

  const selOv = ov.find((o) => o.klass === klass);
  const sourceMap = useMemo(() => {
    const m = new Map<number, string>();
    if (selOv?.taught) {
      for (const [qid, src] of Object.entries(selOv.taught)) {
        const n = Number(qid);
        if (Number.isFinite(n)) m.set(n, src);
      }
      return m;
    }
    /* 兼容旧内核：没有 taught 映射时，用历史回放兜底 */
    const rows = [...history].sort((a, b) => a.updated_at - b.updated_at);
    for (const r of rows) {
      for (const q of r.qids ?? []) {
        const id = Number(q);
        if (!Number.isFinite(id)) continue;
        if (r.source === "undo") m.delete(id);
        else m.set(id, r.source === "auto" ? "auto" : "manual");
      }
    }
    return m;
  }, [selOv, history]);

  const current = opGroups.find((g) => g.key === subject) ?? opGroups[0] ?? null;
  const match = (q: QuestionBrief) => {
    const k = query.trim().toLowerCase();
    return (
      !k ||
      q.title.toLowerCase().includes(k) ||
      String(q.id).includes(k) ||
      (q.code || "").toLowerCase().includes(k)
    );
  };
  const doneList = useMemo(
    () => (current?.questions ?? []).filter((q) => sourceMap.has(q.id) && match(q)),
    [current, sourceMap, query],
  );
  const todoList = useMemo(
    () => (current?.questions ?? []).filter((q) => !sourceMap.has(q.id) && match(q)),
    [current, sourceMap, query],
  );

  const cards = useMemo(
    () =>
      ov.map((o) => {
        const set = new Set(o.qids);
        let doneOp = 0;
        const per: { key: string; name: string; done: number; total: number }[] = [];
        for (const g of opGroups) {
          const done = g.questions.filter((q) => set.has(q.id)).length;
          doneOp += done;
          per.push({ key: g.key, name: g.name, done, total: g.count });
        }
        const lag = per
          .filter((p) => p.total > 0 && p.done < p.total)
          .sort((a, b) => a.done / a.total - b.done / b.total)
          .slice(0, 2);
        const sources = o.sources ?? { auto: 0, manual: 0, observed: 0 };
        return {
          klass: o.klass,
          rate: opTotal ? doneOp / opTotal : 0,
          doneOp,
          lag,
          lastAt: o.lastAt,
          sources,
          empty: o.qids.length === 0,
          allDone: !lag.length && o.qids.length > 0,
        };
      }),
    [ov, opGroups, opTotal],
  );

  const avgRate = cards.length
    ? cards.reduce((n, c) => n + c.rate, 0) / cards.length
    : 0;
  const totalObserved = cards.reduce((n, c) => n + c.sources.observed, 0);
  const totalAuto = cards.reduce((n, c) => n + c.sources.auto, 0);
  const totalManual = cards.reduce((n, c) => n + c.sources.manual, 0);

  const markManual = async (q: QuestionBrief) => {
    if (!klass || !current) return;
    setMarkBusy(q.id);
    try {
      await teacherApi.teachProgressSet({
        klass,
        qid: q.id,
        qids: [q.id],
        qtitle: q.title,
        subject: current.key,
        note: "进度页手动补记",
      });
      await refreshHistory(klass);
      void load(true);
      toast.push({ message: `已补记 #${q.id} 为已覆盖。`, tone: "ok" });
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "补记失败", tone: "danger" });
    } finally {
      setMarkBusy(0);
    }
  };

  const cancel = async (qid: number) => {
    setCancelBusy(qid);
    try {
      await teacherApi.teachProgressCancel(klass, qid);
      await refreshHistory(klass);
      void load(true);
      toast.push({ message: `已取消 #${qid} 的已覆盖状态。`, tone: "info" });
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "取消失败", tone: "danger" });
    } finally {
      setCancelBusy(0);
    }
  };

  const list = tab === "done" ? doneList : todoList;
  const shown = showAll ? list : list.slice(0, FOLD_ROWS);
  const lastRow = history.length
    ? [...history].sort((a, b) => b.updated_at - a.updated_at)[0]
    : null;
  const lastActivity = Math.max(selOv?.lastAt ?? 0, lastRow?.updated_at ?? 0);

  if (loading) {
    return (
      <div className="space-y-3">
        <div className="h-7 w-40 animate-pulse rounded bg-card-alt" />
        <div className="h-16 animate-pulse rounded-[10px] border border-line bg-card" />
        <div className="grid grid-cols-2 gap-2.5 xl:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-[142px] animate-pulse rounded-[10px] border border-line bg-card" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {/* 页头 */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[15px] font-semibold">进度</span>
        <div className="flex overflow-hidden rounded-[8px] border border-line bg-card">
          <button
            type="button"
            disabled={inClass}
            onClick={() => setMode("overview")}
            className={cn(
              "px-3 py-1 text-[12px] transition-colors",
              mode === "overview" ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
              inClass && "cursor-not-allowed text-ink-faint/60",
            )}
            title={inClass ? "上课中只看本班" : "一屏看完所有班上到哪了"}
          >
            全部班级
          </button>
          <button
            type="button"
            onClick={() => {
              if (!klass) setKlass(inClass && sessionKlass ? sessionKlass : (ov[0]?.klass ?? ""));
              setMode("detail");
            }}
            className={cn(
              "px-3 py-1 text-[12px] transition-colors",
              mode === "detail" ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
            )}
          >
            本班
          </button>
        </div>
        <span className="text-[11px] text-ink-faint">操作题 {opTotal || "—"} 题</span>
        <Badge tone="brand" title="下发题目、学生实际练过都会自动补进已覆盖；口头讲可手动补记">
          自动补记已开启
        </Badge>
        <Button size="sm" variant="ghost" loading={loading} disabled={loading} onClick={() => void load()}>
          刷新
        </Button>
        {inClass && sessionKlass ? (
          <span className="ml-auto rounded-full border border-warn/40 bg-warn-soft px-2.5 py-[3px] text-[11px] text-warn">
            本堂只显示 {klassLabel(sessionKlass)}（已上课）
          </span>
        ) : null}
      </div>

      {err ? <div className="text-[12px] text-danger">{err}</div> : null}

      {mode === "overview" ? (
        <>
          {/* 概览摘要 */}
          <div className="flex flex-wrap items-center gap-3 rounded-[10px] border border-line bg-card-alt px-4 py-2.5 text-[11.5px] text-ink-sub">
            <span><b className="tnum text-[15px] text-ink">{cards.length}</b> 个班</span>
            <span className="text-line-strong">|</span>
            <span>平均覆盖 <b className="tnum text-ink">{Math.round(avgRate * 100)}%</b></span>
            <span className="text-line-strong">|</span>
            <span>自动 <b className="tnum text-ok">{totalAuto}</b></span>
            <span>手动 <b className="tnum text-brand-dark">{totalManual}</b></span>
            <span>学生练过 <b className="tnum text-ink">{totalObserved}</b></span>
            <span className="ml-auto text-[10.5px] text-ink-faint">已覆盖＝下发 ∪ 手动 ∪ 学生练过 − 取消</span>
          </div>

          {cards.length === 0 ? (
            <div className="rounded-[10px] border border-line bg-card px-4 py-10 text-center text-[12px] text-ink-faint">
              还没有班级。先上课或导入名单，这里会按班列出覆盖进度。
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-3 xl:grid-cols-4">
              {cards.map((c) => (
                <button
                  key={c.klass}
                  type="button"
                  onClick={() => {
                    setKlass(c.klass);
                    setSubject("");
                    setMode("detail");
                    setShowAll(false);
                    setTab("todo");
                  }}
                  className="group rounded-[10px] border border-line bg-card px-3 py-2.5 text-left transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-[1px] hover:border-brand/40 hover:shadow-[0_4px_14px_rgba(20,30,50,.06)]"
                >
                  <div className="flex items-center gap-1.5">
                    <i
                      className={cn(
                        "h-[7px] w-[7px] rounded-full",
                        inClass && c.klass === sessionKlass ? "bg-ok" : "bg-line-strong",
                      )}
                    />
                    <span className="text-[13.5px] font-semibold">{klassLabel(c.klass)}</span>
                    {inClass && c.klass === sessionKlass ? (
                      <span className="rounded-[4px] bg-ok-soft px-1 text-[10px] text-ok">本堂</span>
                    ) : null}
                    <span className="ml-auto text-[10px] text-ink-faint opacity-0 transition-opacity group-hover:opacity-100">进入 →</span>
                  </div>
                  <div className="mt-1 flex items-baseline gap-1">
                    <span className="tnum text-[24px] font-semibold leading-none">{Math.round(c.rate * 100)}</span>
                    <span className="text-[11px] text-ink-faint">%</span>
                    <span className="ml-auto text-[10.5px] text-ink-faint">已覆盖 {c.doneOp}/{opTotal}</span>
                  </div>
                  <div className="my-1.5 h-[5px] overflow-hidden rounded-full bg-card-alt">
                    <i className={cn("block h-full rounded-full", barClass(c.rate))} style={{ width: `${Math.max(2, Math.round(c.rate * 100))}%` }} />
                  </div>
                  <div className="flex flex-wrap items-center gap-1 text-[9.5px]">
                    <span className="rounded-[3px] bg-ok-soft px-1 py-[1px] text-ok">自动 {c.sources.auto}</span>
                    <span className="rounded-[3px] bg-brand-soft px-1 py-[1px] text-brand-dark">手动 {c.sources.manual}</span>
                    <span className="rounded-[3px] bg-card-alt px-1 py-[1px] text-ink-sub">练过 {c.sources.observed}</span>
                    <span className={cn("ml-auto", c.lastAt > 0 && Date.now() / 1000 - c.lastAt > 10 * 86400 && "text-danger")}>
                      {lastSeenLabel(c.lastAt)}
                    </span>
                  </div>
                  {c.lag.length ? (
                    <div className="mt-1.5 flex gap-1 overflow-hidden">
                      {c.lag.map((l) => (
                        <span key={l.key} className="truncate rounded-[4px] bg-card-alt px-1.5 text-[10px] text-ink-sub">
                          {l.name} {l.done}/{l.total}
                        </span>
                      ))}
                    </div>
                  ) : c.allDone ? (
                    <div className="mt-1.5 text-[10px] text-ok">操作题全部覆盖</div>
                  ) : null}
                </button>
              ))}
            </div>
          )}
        </>
      ) : !klass ? (
        <div className="py-10 text-center text-[12px] text-ink-faint">先选一个班级（点「全部班级」里的卡片）</div>
      ) : (
        <>
          {/* 本班头部 */}
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-semibold">{klassLabel(klass)}</span>
            <Badge tone="brand">已覆盖 {selOv?.qids.length ?? 0} 题</Badge>
            <span className="text-[10.5px] text-ink-sub">
              自动 {selOv?.sources?.auto ?? 0} · 手动 {selOv?.sources?.manual ?? 0} · 练过 {selOv?.sources?.observed ?? 0}
            </span>
            <span className="text-[11px] text-ink-faint">最近活动 {lastSeenLabel(lastActivity)}</span>
            <span className="ml-auto block w-[150px]">
              <TextInput
                value={query}
                onChange={setQuery}
                placeholder="搜题号 / 题干"
                ariaLabel="搜索题目"
                className="h-7 text-[11.5px]"
              />
            </span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-[150px_260px_minmax(0,1fr)]">
            {/* 科目 */}
            <div className="rounded-[10px] border border-line bg-card p-2">
              <div className="px-1.5 pb-2 text-[11px] text-ink-faint">科目</div>
              {opGroups.map((g) => {
                const done = g.questions.filter((q) => sourceMap.has(q.id)).length;
                return (
                  <button
                    key={g.key}
                    type="button"
                    onClick={() => {
                      setSubject(g.key);
                      setShowAll(false);
                      setTab("todo");
                    }}
                    className={cn(
                      "mb-1 flex w-full items-center gap-2 rounded-[8px] border border-transparent px-2 py-1.5 text-left text-[12px] transition-colors",
                      subject === g.key
                        ? "border-brand/25 bg-brand-soft font-semibold text-brand-dark"
                        : "text-ink hover:bg-card-alt",
                    )}
                  >
                    <span className="min-w-0 flex-1 truncate">{g.name}</span>
                    <span className="tnum shrink-0 text-[11px] text-ink-faint">{done}/{g.count}</span>
                  </button>
                );
              })}
              <div className="px-2 pt-1 text-[10px] leading-4 text-ink-faint/80">选择判断不计入进度</div>
            </div>

            {/* 记录流水 */}
            <div className="rounded-[10px] border border-line bg-card">
              <div className="flex items-center gap-2 border-b border-line bg-card-alt px-3 py-2">
                <span className="text-[11px] font-semibold">记录流水</span>
                <span className="text-[10px] text-ink-faint">可追溯</span>
                {detailLoading ? <span className="ml-auto text-[10px] text-ink-faint">读取中…</span> : null}
              </div>
              <div className="max-h-[420px] overflow-y-auto">
                {selOv?.sources?.observed ? (
                  <div className="border-b border-line px-3 py-2">
                    <div className="flex items-center gap-1.5 text-[10.5px]">
                      <span className="rounded-[3px] bg-card-alt px-1 py-[1px] text-ink-sub">练过</span>
                      <b className="tnum">{selOv.sources.observed}</b>
                      <span className="text-ink-faint">题由学生作答自动补记</span>
                    </div>
                    <div className="mt-0.5 text-[10px] text-ink-faint">最近 {lastSeenLabel(lastActivity)}</div>
                  </div>
                ) : null}
                {history.length === 0 ? (
                  <div className="px-3 py-5 text-[10.5px] leading-5 text-ink-faint">
                    还没有下发或手动记录。学生练过的题会自动补进来，不需要手动点。
                  </div>
                ) : (
                  [...history]
                    .sort((a, b) => b.updated_at - a.updated_at)
                    .slice(0, 12)
                    .map((r) => (
                      <div key={`${r.updated_at}-${r.qid}-${r.source}`} className="border-b border-line/70 px-3 py-2 last:border-b-0">
                        <div className="flex items-center gap-1.5">
                          <span className={cn("rounded-[3px] px-1 py-[1px] text-[9.5px]", sourceClass(r.source))}>
                            {r.source === "undo" ? "取消" : sourceLabel(r.source)}
                          </span>
                          <span className="text-[10px] text-ink-faint">{ago(r.updated_at)}</span>
                          <span className="ml-auto text-[9.5px] text-ink-faint">{(r.qids ?? []).length} 题</span>
                        </div>
                        <div className="mt-1 truncate text-[10.5px] text-ink" title={r.qtitle || r.note || ""}>
                          {r.qtitle || (r.qid ? `题目 #${r.qid}` : "进度记录")}
                        </div>
                        {r.note ? <div className="mt-0.5 truncate text-[9.5px] text-ink-faint">{r.note}</div> : null}
                      </div>
                    ))
                )}
              </div>
            </div>

            {/* 题目 */}
            <div className="min-w-0 rounded-[10px] border border-line bg-card">
              <div className="flex items-center gap-2 border-b border-line bg-card-alt px-3 py-2">
                <button
                  type="button"
                  onClick={() => {
                    setTab("todo");
                    setShowAll(false);
                  }}
                  className={cn(
                    "rounded-[6px] px-2 py-1 text-[11px]",
                    tab === "todo"
                      ? todoList.length > 0
                        ? "bg-danger-soft font-semibold text-danger"
                        : "bg-card-alt font-semibold text-ink-sub"
                      : "text-ink-sub hover:bg-card",
                  )}
                >
                  未覆盖 {todoList.length}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setTab("done");
                    setShowAll(false);
                  }}
                  className={cn(
                    "rounded-[6px] px-2 py-1 text-[11px]",
                    tab === "done" ? "bg-ok-soft font-semibold text-ok" : "text-ink-sub hover:bg-card",
                  )}
                >
                  已覆盖 {doneList.length}
                </button>
                <span className="ml-auto text-[10px] text-ink-faint">
                  {current ? `${current.name} · 已覆盖 ${doneList.length}/${current.count}` : ""}
                </span>
              </div>
              <div className="max-h-[420px] overflow-y-auto">
                {shown.length === 0 ? (
                  <div className="px-3 py-8 text-center text-[11px] text-ink-faint">
                    {query ? "没有匹配的题目" : tab === "done" ? "这一科还没有覆盖记录" : "这一科已全部覆盖"}
                  </div>
                ) : (
                  shown.map((q) => {
                    const src = sourceMap.get(q.id);
                    return (
                      <div key={q.id} className="group/qrow flex items-center gap-2 border-b border-line/60 px-3 py-1.5 text-[11px] last:border-b-0 hover:bg-card-alt/60">
                        <span className="tnum w-[52px] shrink-0 text-ink-faint">{q.id}</span>
                        <span className={cn("min-w-0 flex-1 truncate", src && "text-ink")} title={q.title}>
                          {q.title}
                        </span>
                        {src ? (
                          <span className={cn("shrink-0 rounded-[4px] px-1.5 py-[1px] text-[9.5px]", sourceClass(src))}>
                            {sourceLabel(src)}
                          </span>
                        ) : null}
                        <button
                          type="button"
                          className="shrink-0 text-brand hover:underline"
                          onClick={() => onGoTeach(klass, q.id)}
                        >
                          {src ? "查看" : "去讲 →"}
                        </button>
                        {src ? (
                          <button
                            type="button"
                            className="shrink-0 text-[10px] text-ink-faint/50 transition-colors hover:text-danger focus-visible:text-danger disabled:opacity-40 group-hover/qrow:text-ink-faint group-hover/qrow:hover:text-danger"
                            disabled={cancelBusy === q.id}
                            title="这道题其实不算已覆盖？点一下取消"
                            onClick={() => void cancel(q.id)}
                          >
                            {cancelBusy === q.id ? "…" : "取消"}
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="shrink-0 rounded-[5px] border border-brand/30 px-1.5 py-[1px] text-[9.5px] text-brand-dark hover:bg-brand-soft disabled:opacity-40"
                            disabled={markBusy === q.id}
                            title="口头讲过、没下发也没人练？手动补记"
                            onClick={() => void markManual(q)}
                          >
                            {markBusy === q.id ? "…" : "补记"}
                          </button>
                        )}
                      </div>
                    );
                  })
                )}
                {list.length > FOLD_ROWS ? (
                  <button
                    type="button"
                    className="w-full py-2 text-[11px] text-brand hover:bg-card-alt"
                    onClick={() => setShowAll((v) => !v)}
                  >
                    {showAll ? "收起" : `展开全部 ${list.length} 题`}
                  </button>
                ) : null}
              </div>
              <div className="flex flex-wrap gap-2 border-t border-line px-3 py-1.5 text-[9.5px] text-ink-faint">
                <span>下发＝自动</span><span>学生练过＝自动补记</span><span>口头讲＝手动补记</span><span>取消写 undo</span>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

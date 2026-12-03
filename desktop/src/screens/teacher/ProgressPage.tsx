/* 教师端「进度」页（5.0.9 重设计）
 *
 * 三种态（见 设计稿/进度页重设计方案.html）：
 *   · 概览    —— 非课中的默认视图：每班一张卡片，一屏看完十个班上到哪了；
 *   · 详情    —— 某班的科目完成度 + 已讲 / 未讲题目；
 *   · 课中锁定 —— 已「上课」时自动进本班详情，「全部班级」置灰（顶栏已经锁了班级，
 *                再让这里切班是自相矛盾）。
 *
 * 口径：**已讲 = 手动 ∪ 自动 − 取消**。
 *   下发题目即记为「已讲」（内核 /teacher/assign 写 source=auto），
 *   老师口头讲的可以手动补记；记错了在行尾点「取消」。
 *   分母只算**操作题**（word/excel/ppt/win/net，共 73 题）—— 选判 282 题混进来
 *   会把百分比拉成个位数，看不出"讲到哪了"。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";
import { ApiError, api, type BankTree, type SubjectGroup, type QuestionBrief } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { TeachProgress } from "@/lib/apiTeacher";

const REFRESH_GAP = 15000;
const FOLD_ROWS = 8;
/** 操作题科目（进完成率分母）；single/judge 不计入，但详情里仍可看 */
const OP_KEYS = ["word", "excel", "ppt", "win", "net"];

type Ov = { klass: string; qids: number[]; lastAt: number };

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

export default function ProgressPage({
  onGoTeach,
  inClass = false,
  sessionKlass = "",
}: {
  onGoTeach: (klass: string, qid?: number) => void;
  /** 已上课：锁定本班，不给切班的入口 */
  inClass?: boolean;
  sessionKlass?: string;
}) {
  const [ov, setOv] = useState<Ov[]>([]);
  const [tree, setTree] = useState<BankTree | null>(null);
  const [mode, setMode] = useState<"overview" | "detail">("overview");
  const [klass, setKlass] = useState("");
  const [subject, setSubject] = useState("");
  const [history, setHistory] = useState<TeachProgress[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(0);
  const busy = useRef(false);

  /* ---------- 概览 + 题库 ---------- */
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

  /* 上课 / 下课切换：课上自动进本班详情；课后回到概览 */
  useEffect(() => {
    if (inClass && sessionKlass) {
      setKlass(sessionKlass);
      setSubject("");
      setMode("detail");
    }
  }, [inClass, sessionKlass]);

  /* ---------- 详情：某班的标记历史（用来还原来源 + 取消） ---------- */
  useEffect(() => {
    if (mode !== "detail" || !klass) {
      setHistory([]);
      return;
    }
    let alive = true;
    (async () => {
      try {
        const h = await teacherApi.teachProgressHistory(klass, 200);
        if (alive) setHistory(h ?? []);
      } catch {
        if (alive) setHistory([]);
      }
    })();
    return () => {
      alive = false;
    };
  }, [klass, mode]);

  /* 时间升序回放：manual/auto 加、undo 减 —— 与内核 teach_progress_taught 同口径 */
  const taught = useMemo(() => {
    const rows = [...history].sort((a, b) => a.updated_at - b.updated_at);
    const m = new Map<number, "manual" | "auto">();
    for (const r of rows) {
      for (const q of r.qids ?? []) {
        const id = Number(q);
        if (!Number.isFinite(id)) continue;
        if (r.source === "undo") m.delete(id);
        else m.set(id, r.source === "auto" ? "auto" : "manual");
      }
    }
    return m;
  }, [history]);

  const groups: SubjectGroup[] = tree?.groups ?? [];
  const opGroups = useMemo(() => groups.filter((g) => OP_KEYS.includes(g.key)), [groups]);
  const opTotal = useMemo(() => opGroups.reduce((n, g) => n + g.count, 0), [opGroups]);

  /* 默认落到"有已讲题的科目"，避免一进来停在 0% 的那科上（老师想看的是讲到哪了） */
  useEffect(() => {
    if (subject || !opGroups.length) return;
    const withDone = opGroups.find((g) => g.questions.some((q) => taught.has(q.id)));
    setSubject((withDone ?? opGroups[0]).key);
  }, [opGroups, subject, taught]);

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
    () => (current?.questions ?? []).filter((q) => taught.has(q.id) && match(q)),
    [current, taught, query],
  );
  const todoList = useMemo(
    () => (current?.questions ?? []).filter((q) => !taught.has(q.id) && match(q)),
    [current, taught, query],
  );

  /* ---------- 概览卡数据 ---------- */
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
        // 最落后的两科（有题、且没讲完）
        const lag = per
          .filter((p) => p.total > 0 && p.done < p.total)
          .sort((a, b) => a.done / a.total - b.done / b.total)
          .slice(0, 2);
        return {
          klass: o.klass,
          rate: opTotal ? doneOp / opTotal : 0,
          doneOp,
          lag,
          lastAt: o.lastAt,
          empty: o.qids.length === 0,
          allDone: !lag.length && o.qids.length > 0,
        };
      }),
    [ov, opGroups, opTotal],
  );

  const cancel = async (qid: number) => {
    setCancelBusy(qid);
    try {
      await teacherApi.teachProgressCancel(klass, qid);
      const h = await teacherApi.teachProgressHistory(klass, 200);
      setHistory(h ?? []);
      void load(true);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "取消失败");
    } finally {
      setCancelBusy(0);
    }
  };

  const renderQuestions = (list: QuestionBrief[], done: boolean) => {
    const shown = showAll ? list : list.slice(0, FOLD_ROWS);
    return (
      <div className="overflow-hidden rounded-[8px] border border-line">
        <div
          className={cn(
            "border-b border-line bg-card-alt px-2.5 py-1.5 text-[11px] font-semibold",
            done ? "text-ok" : "text-danger",
          )}
        >
          {done ? "已讲题目" : "未讲题目"} {list.length}
        </div>
        {shown.length === 0 ? (
          <div className="px-2.5 py-3 text-[11px] text-ink-faint">
            {query
              ? "没有匹配的题目"
              : done
                ? "这一科还没讲过题（下发即自动记；也可在讲题页手动记）"
                : "这一科讲完了"}
          </div>
        ) : (
          shown.map((q) => {
            const src = taught.get(q.id);
            return (
              <div
                key={q.id}
                className="group/qrow flex items-center gap-2 border-b border-line/60 px-2.5 py-1.5 text-[11px] last:border-b-0 hover:bg-card-alt/60"
              >
                <span className="tnum w-[52px] shrink-0 text-ink-faint">{q.id}</span>
                <span className={cn("min-w-0 flex-1 truncate", done && "text-ok")} title={q.title}>
                  {q.title}
                </span>
                {done && src ? (
                  <span
                    className={cn(
                      "shrink-0 rounded-[4px] px-1.5 py-[1px] text-[10px]",
                      src === "auto" ? "bg-ok-soft text-ok" : "bg-brand-soft text-brand-dark",
                    )}
                    title={src === "auto" ? "下发题目时自动记录" : "老师手动标记"}
                  >
                    {src === "auto" ? "自动" : "手动"}
                  </span>
                ) : null}
                <button
                  type="button"
                  className="shrink-0 text-brand hover:underline"
                  onClick={() => onGoTeach(klass, q.id)}
                >
                  {done ? "查看" : "去讲 →"}
                </button>
                {done ? (
                  /* ★ 5.1.1：「取消」默认只有 40% 透明，鼠标划过整行才显形 ——
                     每道已讲题都挂一个红色可点文字，太容易被误点；
                     键盘 Tab 到时（focus-visible）同样显形，不影响可达性。 */
                  <button
                    type="button"
                    className="shrink-0 text-[10.5px] text-ink-faint/40 transition-colors dur-fast
                               hover:text-danger focus-visible:text-danger disabled:opacity-40
                               group-hover/qrow:text-ink-faint group-hover/qrow:hover:text-danger"
                    disabled={cancelBusy === q.id}
                    title="这题其实没讲？点一下取消「已讲」"
                    onClick={() => void cancel(q.id)}
                  >
                    {cancelBusy === q.id ? "…" : "取消"}
                  </button>
                ) : null}
              </div>
            );
          })
        )}
        {list.length > FOLD_ROWS ? (
          <button
            type="button"
            className="w-full py-1.5 text-[11px] text-brand hover:bg-card-alt"
            onClick={() => setShowAll((v) => !v)}
          >
            {showAll ? "收起" : `展开全部 ${list.length} 题`}
          </button>
        ) : null}
      </div>
    );
  };

  const className = (k: string) => klassLabel(k);
  const selOv = ov.find((o) => o.klass === klass);
  const selDone = selOv ? selOv.qids.length : 0;
  const lastRow = history.length
    ? [...history].sort((a, b) => b.updated_at - a.updated_at)[0]
    : null;

  return (
    <div className="space-y-2.5">
      {/* ---------- 页头 ---------- */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[15px] font-semibold">进度</span>
        <div className="flex overflow-hidden rounded-[8px] border border-line bg-card">
          <button
            type="button"
            disabled={inClass}
            onClick={() => setMode("overview")}
            className={cn(
              "px-3 py-1 text-[12px]",
              mode === "overview" ? "bg-brand text-white" : "text-ink-sub hover:bg-card-alt",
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
              "px-3 py-1 text-[12px]",
              mode === "detail" ? "bg-brand text-white" : "text-ink-sub hover:bg-card-alt",
            )}
          >
            本班
          </button>
        </div>
        <span className="text-[11px] text-ink-faint">操作题 {opTotal || "—"} 题</span>
        <Button size="sm" variant="ghost" onClick={() => void load()}>
          刷新
        </Button>
        {inClass && sessionKlass ? (
          <span className="ml-auto rounded-full border border-warn/40 bg-warn-soft px-2.5 py-[3px] text-[11px] text-warn">
            本堂只显示 {className(sessionKlass)}（已上课）
          </span>
        ) : null}
      </div>

      {err ? <div className="text-[12px] text-danger">{err}</div> : null}

      {loading ? (
        <div className="py-8 text-center text-[12px] text-ink-faint">正在读取进度与题库…</div>
      ) : mode === "overview" ? (
        /* ---------- 概览 ---------- */
        cards.length === 0 ? (
          <div className="py-10 text-center text-[12px] text-ink-faint">
            还没有班级。先上课或导入名单，这里会按班列出进度。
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
                }}
                className="rounded-[10px] border border-line bg-card px-3 py-2.5 text-left transition-colors hover:border-brand/40"
              >
                <div className="flex items-center gap-1.5">
                  <i
                    className={cn(
                      "h-[7px] w-[7px] rounded-full",
                      inClass && c.klass === sessionKlass ? "bg-ok" : "bg-line-strong",
                    )}
                  />
                  <span className="text-[13.5px] font-semibold">{className(c.klass)}</span>
                  {inClass && c.klass === sessionKlass ? (
                    <span className="rounded-[4px] bg-ok-soft px-1 text-[10px] text-ok">本堂</span>
                  ) : null}
                </div>
                <div className="mt-1 flex items-baseline gap-1">
                  <span className="tnum text-[22px] font-semibold leading-none">
                    {Math.round(c.rate * 100)}
                  </span>
                  <span className="text-[11px] text-ink-faint">%</span>
                </div>
                <div className="my-1.5 h-[5px] overflow-hidden rounded-full bg-card-alt">
                  <i
                    className={cn("block h-full rounded-full", barClass(c.rate))}
                    style={{ width: `${Math.max(2, Math.round(c.rate * 100))}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[10.5px] text-ink-faint">
                  <span className="tnum">
                    {c.empty ? "还没开始" : `已讲 ${c.doneOp}/${opTotal}`}
                  </span>
                  <span
                    className={cn(
                      c.lastAt && Date.now() / 1000 - c.lastAt > 10 * 86400 ? "text-danger" : "",
                    )}
                  >
                    {lastSeenLabel(c.lastAt)}
                  </span>
                </div>
                {c.lag.length ? (
                  <div className="mt-1.5 flex gap-1">
                    {c.lag.map((l) => (
                      <span
                        key={l.key}
                        className="rounded-[4px] bg-card-alt px-1.5 text-[10px] text-ink-sub"
                      >
                        {l.name} {l.done}/{l.total}
                      </span>
                    ))}
                  </div>
                ) : c.allDone ? (
                  <div className="mt-1.5 text-[10px] text-ok">操作题全部讲完</div>
                ) : null}
              </button>
            ))}
          </div>
        )
      ) : /* ---------- 单班详情 ---------- */
      !klass ? (
        <div className="py-10 text-center text-[12px] text-ink-faint">
          先选一个班级（点「全部班级」里的卡片）
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-semibold">{className(klass)}</span>
            <Badge tone="brand">已讲 {selDone} 题</Badge>
            {lastRow ? (
              <span className="text-[11px] text-ink-faint">
                最近 {ago(lastRow.updated_at)} · {(lastRow.qids ?? []).length} 题
                <span
                  className={cn(
                    "ml-1 rounded-[4px] px-1 text-[10px]",
                    lastRow.source === "auto"
                      ? "bg-ok-soft text-ok"
                      : lastRow.source === "undo"
                        ? "bg-danger-soft text-danger"
                        : "bg-brand-soft text-brand-dark",
                  )}
                >
                  {lastRow.source === "auto" ? "自动" : lastRow.source === "undo" ? "取消" : "手动"}
                </span>
              </span>
            ) : null}
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜题号 / 题干"
              className="ml-auto h-7 w-[150px] rounded-[8px] border border-line bg-card px-2 text-[11.5px] outline-none focus:border-brand/50"
            />
          </div>

          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-[150px_236px_1fr]">
            {/* 科目 */}
            <div className="rounded-[8px] border border-line bg-card p-2">
              <div className="px-1.5 pb-2 text-[11px] text-ink-faint">科目</div>
              {opGroups.map((g) => {
                const done = g.questions.filter((q) => taught.has(q.id)).length;
                return (
                  <button
                    key={g.key}
                    type="button"
                    onClick={() => {
                      setSubject(g.key);
                      setShowAll(false);
                    }}
                    className={cn(
                      "mb-1 flex w-full items-center gap-2 rounded-[8px] border border-transparent px-2 py-1.5 text-left text-[12px]",
                      subject === g.key
                        ? "border-brand/25 bg-info font-semibold text-brand"
                        : "hover:bg-card-alt",
                    )}
                  >
                    <span className="min-w-0 flex-1 truncate">{g.name}</span>
                    <span className="tnum shrink-0 text-[11px] text-ink-faint">
                      {done}/{g.count}
                    </span>
                  </button>
                );
              })}
              <div className="px-2 pt-1 text-[10px] leading-4 text-ink-faint/80">
                选择判断不计入进度
              </div>
            </div>

            {/* 完成度 */}
            <div className="rounded-[8px] border border-line bg-card p-2">
              <div className="px-1.5 pb-2 text-[11px] text-ink-faint">
                {current ? `${current.name} 完成度` : "完成度"}
              </div>
              {current
                ? (() => {
                    const done = current.questions.filter((q) => taught.has(q.id)).length;
                    const rate = current.count ? done / current.count : 0;
                    return (
                      <div className="px-1.5">
                        <div className="flex items-baseline gap-1">
                          <span className="tnum text-[26px] font-semibold leading-none">
                            {Math.round(rate * 100)}
                          </span>
                          <span className="text-[11px] text-ink-faint">%</span>
                        </div>
                        <div className="my-2 h-[6px] overflow-hidden rounded-full bg-card-alt">
                          <i
                            className={cn("block h-full rounded-full", barClass(rate))}
                            style={{ width: `${Math.max(2, Math.round(rate * 100))}%` }}
                          />
                        </div>
                        <div className="text-[10.5px] text-ink-faint">
                          已讲 {done} · 未讲 {current.count - done}
                        </div>
                      </div>
                    );
                  })()
                : null}
            </div>

            {/* 题目 */}
            <div className="space-y-2">
              {renderQuestions(todoList, false)}
              {renderQuestions(doneList, true)}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

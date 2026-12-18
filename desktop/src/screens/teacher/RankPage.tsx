/* 排行榜（6.2 重做）
 *
 * 旧版是「选一道题 → 看这个班谁分高谁分低」，一次只能看一道题，
 * 一进页面还得先挑题。老师真正想问的是三件事：
 *   ① 哪个科目整体最弱       → 科目榜（正确率升序，弱科在前）
 *   ② 哪几道题最难、最慢      → 题目榜（正确率升序，可切按用时）
 *   ③ 每题最快做满分的是谁    → 记录榜（满分记录里用时最短）
 *
 * 三张榜的口径全部由内核 `board()` 一处算好，前端不自己聚合 ——
 * 否则「科目正确率」和「题目正确率」迟早各算各的、对不上。
 *
 * 范围条是页内的（6.2 起顶栏那两个全局下拉已撤）：默认全部班级，
 * 只影响本页；上课中换成只读的「本堂 · X 班」。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Card } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import ScopeBar, { ClassGrid, type ScopeView } from "@/components/ScopeBar";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import type { BoardData } from "@/lib/apiTeacher";

type Tab = "subject" | "question" | "record";

const TABS: { key: Tab; label: string }[] = [
  { key: "subject", label: "科目榜" },
  { key: "question", label: "题目榜" },
  { key: "record", label: "记录榜" },
];

function pct(v: number): string {
  return `${(Number(v || 0) * 100).toFixed(1)}%`;
}

function dur(sec: number): string {
  const v = Math.max(0, Math.round(Number(sec || 0)));
  if (!v) return "—";
  const m = Math.floor(v / 60);
  const s = v % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function dayLabel(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** 正确率配色：<50 红、<80 橙、其余绿 */
function rateTone(rate: number): string {
  if (rate < 0.5) return "text-danger";
  if (rate < 0.8) return "text-warn";
  return "text-ok";
}

function barTone(rate: number): string {
  if (rate < 0.5) return "bg-danger";
  if (rate < 0.8) return "bg-warn";
  return "bg-ok";
}

export default function RankPage({
  classes,
  days,
  inClass = false,
  sessionKlass = "",
}: {
  classes: string[];
  days: string[];
  inClass?: boolean;
  sessionKlass?: string;
}) {
  /* ★ 6.2.2：照抄 5.9.0 进度页 —— 「全部班级 | 本班」两段。
     「全部班级」= 班级卡片网格（点卡片进那个班），「本班」= 当前班的排行榜。
     课中默认本堂班 + 本堂时间，但不锁死，可切任意班 / 全部历史。 */
  const [view, setView] = useState<ScopeView>(inClass ? "class" : "all");
  const [klass, setKlass] = useState(inClass && sessionKlass ? sessionKlass : "");
  const [day, setDay] = useState(inClass ? "session" : "");
  useEffect(() => {
    if (inClass) {
      setView("class");
      setKlass(sessionKlass || "");
      setDay("session");
    } else {
      setView("all");
      setDay("");
    }
  }, [inClass, sessionKlass]);
  const pickClass = (k: string) => {
    setKlass(k);
    setView("class");
    if (inClass && k && k !== sessionKlass) setDay("");
  };
  const pickAllAggregate = () => {
    setKlass("");
    setView("class");
    if (inClass) setDay("session");
  };
  const [tab, setTab] = useState<Tab>("subject");
  /** 题目榜的第二种排法：默认按正确率（最难先），可切按用时（最慢先） */
  const [qBy, setQBy] = useState<"rate" | "seconds">("rate");
  const [data, setData] = useState<BoardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const filter: TeacherFilter = useMemo(
    () => ({ klass: klass || undefined, day: day || "all" }),
    [klass, day],
  );

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await teacherApi.board(filter);
      setData(r);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到排行榜数据");
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  const questions = useMemo(() => {
    const arr = (data?.questions ?? []).slice();
    if (qBy === "seconds") {
      arr.sort((a, b) => b.avgSeconds - a.avgSeconds || a.rate - b.rate);
    }
    return arr;
  }, [data, qBy]);

  const scopeName = klass ? `${klass} 班` : "全校";

  const bar = (
    <ScopeBar
      view={view}
      klass={klass}
      classes={classes}
      onView={setView}
      onPick={pickClass}
      day={day}
      days={days}
      onDay={setDay}
      showDay={view === "class"}
      inClass={inClass}
      sessionKlass={sessionKlass}
    />
  );

  /* 「全部班级」= 班级卡片网格（照 5.9.0 进度页）；点卡片进那个班的排行榜 */
  if (view === "all") {
    return (
      <div className="flex flex-col gap-2">
        <div className="text-[12px] text-ink-faint">
          按最新成绩算：科目看整体强弱，题目看哪里最难，记录看最快做满分的是谁。
        </div>
        {bar}
        <ClassGrid
          classes={classes}
          active={undefined}
          onPick={pickClass}
          showAll
          allHint="各班合计（全校排行榜）"
          onAll={pickAllAggregate}
        />
      </div>
    );
  }

  return (
    <>
      <div className="mb-3 flex flex-col gap-2">
        {/* 页面名在顶栏已经显示，这里只留一句"这页怎么读"，不再重复标题 */}
        <div className="text-[12px] text-ink-faint">
          按最新成绩算：科目看整体强弱，题目看哪里最难，记录看最快做满分的是谁。
        </div>
        {bar}
      </div>

      {err ? (
        <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] text-danger">
          {err}
        </div>
      ) : null}

      {loading && !data ? (
        <div className="py-16 text-center text-[13px] text-ink-faint">正在读取…</div>
      ) : (data?.summary.calls ?? 0) === 0 ? (
        <Empty
          title="还没有成绩"
          hint="学生在题库里做完题、点「评分上报」后，这里会自动出现科目、题目和记录"
        />
      ) : (
        <>
          <div className="mb-3 grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            {metric("交卷人次", String(data?.summary.calls ?? 0),
              `${data?.summary.people ?? 0} 人`)}
            {metric("整体正确率", pct(data?.summary.rate ?? 0), "按人次加权")}
            {metric("平均用时", dur(data?.summary.avgSeconds ?? 0), "全部记录")}
            {metric("满分人次", String(data?.summary.full ?? 0),
              `占 ${pct(data?.summary.fullRate ?? 0)}`)}
          </div>

          <div className="mb-3 flex items-center gap-1 border-b border-line">
            {TABS.map((t) => {
              const n = t.key === "subject" ? data?.subjects.length
                : t.key === "question" ? data?.questions.length
                : data?.records.length;
              return (
                <button
                  type="button"
                  key={t.key}
                  onClick={() => setTab(t.key)}
                  className={cn(
                    "rounded-t-[8px] px-3 py-1.5 text-[13px] transition-colors",
                    tab === t.key
                      ? "border-b-2 border-brand font-medium text-brand-dark"
                      : "text-ink-sub hover:bg-card-alt",
                  )}
                >
                  {t.label}
                  {n ? <span className="ml-1 text-[11px] text-ink-faint">{n}</span> : null}
                </button>
              );
            })}
            {tab === "question" ? (
              <div className="ml-auto mb-1 flex items-center gap-1.5 text-[12px]">
                <span className="text-ink-faint">排法</span>
                <div className="flex overflow-hidden rounded-[8px] border border-line">
                  <button
                    type="button"
                    onClick={() => setQBy("rate")}
                    className={cn("px-2.5 py-1 text-[12px]",
                      qBy === "rate" ? "bg-brand-soft font-medium text-brand-dark" : "bg-card text-ink-sub")}
                  >
                    正确率低
                  </button>
                  <button
                    type="button"
                    onClick={() => setQBy("seconds")}
                    className={cn("px-2.5 py-1 text-[12px]",
                      qBy === "seconds" ? "bg-brand-soft font-medium text-brand-dark" : "bg-card text-ink-sub")}
                  >
                    用时长
                  </button>
                </div>
              </div>
            ) : null}
          </div>

          {tab === "subject" ? (
            <Card className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-[13px]">
                  <thead>
                    <tr className="border-b border-line bg-card-alt text-left text-[12px] text-ink-sub">
                      <th className="w-[52px] px-3 py-2 font-medium">#</th>
                      <th className="px-3 py-2 font-medium">科目</th>
                      <th className="px-3 py-2 text-right font-medium">交卷人次</th>
                      <th className="w-[86px] px-3 py-2 text-right font-medium">正确率</th>
                      <th className="w-[96px] px-3 py-2 font-medium">分布</th>
                      <th className="px-3 py-2 text-right font-medium">平均用时</th>
                      <th className="px-3 py-2 text-right font-medium">满分率</th>
                      <th className="px-3 py-2 text-right font-medium">题目数</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(data?.subjects ?? []).map((s, i) => (
                      <tr key={s.subject || i}
                        className={cn("border-b border-line last:border-b-0",
                          i % 2 === 1 ? "bg-card-alt" : "")}>
                        <td className="tnum px-3 py-2 text-ink-sub">{i + 1}</td>
                        <td className="px-3 py-2 font-medium">{s.subject || "未标注"}</td>
                        <td className="tnum px-3 py-2 text-right text-ink-sub">{s.n}</td>
                        <td className={cn("tnum px-3 py-2 text-right font-semibold", rateTone(s.rate))}>
                          {pct(s.rate)}
                        </td>
                        <td className="px-3 py-2">
                          <span className="relative inline-block h-[5px] w-[76px] overflow-hidden rounded-[3px] bg-line">
                            <i className={cn("absolute inset-y-0 left-0 rounded-[3px]", barTone(s.rate))}
                              style={{ width: `${Math.max(2, Math.round(s.rate * 100))}%` }} />
                          </span>
                        </td>
                        <td className="tnum px-3 py-2 text-right text-ink-sub">{dur(s.avgSeconds)}</td>
                        <td className="tnum px-3 py-2 text-right text-ink-sub">{pct(s.fullRate)}</td>
                        <td className="tnum px-3 py-2 text-right text-ink-faint">
                          {(data?.questions ?? []).filter((q) => q.subject === s.subject).length}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          {tab === "question" ? (
            <Card className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[780px] text-[13px]">
                  <thead>
                    <tr className="border-b border-line bg-card-alt text-left text-[12px] text-ink-sub">
                      <th className="w-[52px] px-3 py-2 font-medium">#</th>
                      <th className="w-[74px] px-3 py-2 font-medium">题号</th>
                      <th className="px-3 py-2 font-medium">题目</th>
                      <th className="w-[112px] px-3 py-2 font-medium">科目</th>
                      <th className="px-3 py-2 text-right font-medium">人次</th>
                      <th className="w-[86px] px-3 py-2 text-right font-medium">正确率</th>
                      <th className="px-3 py-2 text-right font-medium">平均用时</th>
                      <th className="px-3 py-2 text-right font-medium">满分</th>
                    </tr>
                  </thead>
                  <tbody>
                    {questions.map((q, i) => (
                      <tr key={`${q.qid}-${i}`}
                        className={cn("border-b border-line last:border-b-0",
                          i % 2 === 1 ? "bg-card-alt" : "")}>
                        <td className="tnum px-3 py-2 text-ink-sub">{i + 1}</td>
                        <td className="tnum px-3 py-2 text-ink-sub">{q.qid}</td>
                        <td className="max-w-[360px] truncate px-3 py-2" title={q.qtitle}>
                          {q.qtitle || "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">
                          <span className="rounded-[5px] border border-line bg-card-alt px-1.5 py-0.5 text-[11px] text-ink-sub">
                            {q.subject || "—"}
                          </span>
                        </td>
                        <td className="tnum px-3 py-2 text-right text-ink-sub">{q.n}</td>
                        <td className={cn("tnum px-3 py-2 text-right font-semibold", rateTone(q.rate))}>
                          {pct(q.rate)}
                        </td>
                        <td className="tnum px-3 py-2 text-right text-ink-sub">{dur(q.avgSeconds)}</td>
                        <td className="tnum px-3 py-2 text-right text-ink-faint">{q.full}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          {tab === "record" ? (
            <Card className="overflow-hidden">
              <div className="flex items-center gap-2 border-b border-line bg-card-alt px-3 py-2">
                <span className="text-[12.5px] font-medium">最快满分 · {scopeName}</span>
                <span className="text-[11.5px] text-ink-faint">
                  每题取用时最短的满分记录；同秒保留先做到的人
                </span>
              </div>
              {(data?.records ?? []).length === 0 ? (
                <div className="px-3 py-8 text-center text-[12.5px] text-ink-faint">
                  这个范围里还没有满分记录
                </div>
              ) : (
                <div className="max-h-[440px] overflow-y-auto">
                  {(data?.records ?? []).map((r) => (
                    <div key={r.qid}
                      className="flex items-center gap-3 border-b border-line px-3 py-2 text-[13px] last:border-b-0">
                      <span className="w-[52px] shrink-0 rounded-[5px] bg-brand-soft px-1.5 py-0.5 text-center text-[11px] font-medium text-brand-dark tnum">
                        {r.qid}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium" title={r.qtitle}>
                          {r.student || "—"}
                          <span className="ml-1.5 text-[11.5px] font-normal text-ink-faint">
                            {r.klass ? `${r.klass} 班` : ""} · {r.subject || "—"}
                          </span>
                        </div>
                        <div className="truncate text-[11.5px] text-ink-faint">{r.qtitle || "—"}</div>
                      </div>
                      <span className="tnum shrink-0 font-semibold text-brand-dark">{dur(r.seconds)}</span>
                      <span className="w-[56px] shrink-0 text-right text-[11.5px] text-ink-faint tnum">
                        {dayLabel(r.ts)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          ) : null}
        </>
      )}
    </>
  );
}

function metric(label: string, value: string, hint: string) {
  return (
    <div className="rounded-[10px] border border-line bg-card-alt px-3 py-2">
      <div className="text-[11px] text-ink-faint">{label}</div>
      <div className="mt-0.5 text-[19px] font-semibold tracking-tight tnum">{value}</div>
      <div className="text-[11px] text-ink-faint">{hint}</div>
    </div>
  );
}
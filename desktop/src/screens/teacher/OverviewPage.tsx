/* 概览页 · 堂课驾驶舱（5.0.2 重构）
 *
 * 原来这页是「四张只有一个数字的卡 + 两张统计图」，看了不知道该干什么：
 *   · 「当前在线」顶栏/学生页/分组页都有；「已交卷 301」是历史累计，不是本堂；
 *   · 「最该讲的题」六行全是 52%~57%，没有区分度，也没有任何可点的动作；
 *   · 「最近提交」班级列写死 52px，「八年级(1)班」折成两行，行高不齐；
 *   · 全页没有一个字回答"这堂课进行到哪"。
 *
 * 现在上半屏回答两个问题：**现在怎么样 / 我下一步做什么**
 *   ① 状态条：本堂已交 / 达标 / 未达标 / 求助 + 一句结论
 *   ② 左：本堂逐题进度（得分率 + 满分人数），行尾直接「讲」
 *   ③ 右：现在要处理的 3 件事 + 最近提交（去掉班级列，不再折行）
 *   ④ 下：堂末体检（本堂分数段 / 各科得分率 / 与上一堂比）
 *
 * 三态：上课前 / 课中 / 课后，各自一套结论与主按钮，不再用"还没有成绩"糊过去。
 *
 * 数据：本堂来自 /api/teacher/overview/session（按下发水位线切分），
 *      累计来自 /api/teacher/overview，上一堂来自 /overview/lesson_last。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, Button, Card, Progress, Skeleton } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";
import { teacherApi } from "@/lib/teacherApi";
import type {
  LessonLast,
  SessionView,
  TeacherCall,
  TeacherGradeAttempt,
  TeacherOverview,
  TeacherStudent,
} from "@/lib/apiTeacher";

const REFRESH_GAP = 5000;

export default function OverviewPage({
  data,
  loading,
  students,
  calls,
  klass,
  inClass,
  sessionKlass,
  goal,
  autoGoal,
  onOpenStudent,
  onGoWrong,
  onGoTeach,
  onGoStudents,
}: {
  data: TeacherOverview | null;
  loading: boolean;
  students: TeacherStudent[];
  calls: TeacherCall[];
  klass: string;
  inClass: boolean;
  sessionKlass: string;
  goal: number;
  autoGoal: boolean;
  onOpenStudent: (s: TeacherStudent) => void;
  onGoWrong: () => void;
  onGoTeach: (qid?: number) => void;
  onGoStudents: () => void;
}) {
  const [sv, setSv] = useState<SessionView | null>(null);
  const [last, setLast] = useState<LessonLast>(null);

  const loadSession = useCallback(async () => {
    const k = sessionKlass || klass || undefined;
    try {
      const [a, b] = await Promise.all([
        teacherApi.sessionView(k),
        teacherApi.lessonLast(k).catch(() => null),
      ]);
      setSv(a);
      setLast(b);
    } catch {
      /* 概览是首屏，取不到就沿用上一轮，不要把整页打成错误态 */
    }
  }, [klass, sessionKlass]);

  useEffect(() => {
    void loadSession();
    const t = window.setInterval(() => void loadSession(), REFRESH_GAP);
    return () => window.clearInterval(t);
  }, [loadSession]);

  /* ★ 5.2.0 全量迁移：集中判分队列（异步判分，老师要看到它跑完） */
  const [queue, setQueue] = useState<TeacherGradeAttempt[]>([]);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const r = await teacherApi.gradeQueue(8);
        if (alive) setQueue(r.items || []);
      } catch {
        /* 队列取不到不影响本堂主线 */
      }
    };
    void load();
    const t = window.setInterval(() => void load(), REFRESH_GAP);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  /* ---------------- 本堂计数（口径：roster 的 level，与学生页一致） ---------------- */
  const stat = useMemo(() => {
    const list = students ?? [];
    const seat = list.length;
    const ok = list.filter((s) => s.level === "ok").length;
    const below = list.filter((s) => s.level === "below").length;
    const zero = list.filter((s) => s.level === "zero").length;
    const notYet = list.filter(
      (s) => s.level === "zero" || s.level === "below",
    );
    const help = (calls ?? []).filter(
      (c) => c.src === "student" && c.kind === "help" && c.state === "open",
    );
    const timedOut = list
      .filter((s) => (s.answered ?? 0) === 0)
      .map((s) => s.student);
    const online = list.filter((s) => s.online).length;
    const withScore = list.filter((s) => (s.count ?? 0) > 0).length;
    return { seat, ok, below, zero, notYet, help, timedOut, online, withScore };
  }, [students, calls]);

  const on = !!sv?.on;
  const questions = sv?.questions ?? [];
  const assignN = sv?.assign?.ids?.length ?? 0;
  const totalN = questions.filter((q) => q.n > 0).length;
  const worstQ = useMemo(() => {
    const done = questions.filter((q) => q.n > 0);
    if (done.length === 0) return null;
    return done.reduce((a, b) => (b.rate < a.rate ? b : a));
  }, [questions]);

  /* 课后：上一堂是不是今天刚下的课 */
  const afterClass = useMemo(() => {
    if (inClass || !last?.ended_at) return false;
    const d = new Date(last.ended_at * 1000);
    const now = new Date();
    return d.toDateString() === now.toDateString();
  }, [inClass, last]);

  if (loading && !data) {
    /* ★ 5.1.0：已知布局铺骨架，比"正在读取…"一句文本更能压住抖动 */
    return (
      <div className="space-y-3">
        <div className="rounded-[12px] border border-line bg-card px-4 py-4">
          <Skeleton lines={2} />
        </div>
        <div className="grid gap-3 xl:grid-cols-[1fr_320px]">
          <div className="rounded-[12px] border border-line bg-card px-4 py-4">
            <Skeleton lines={5} />
          </div>
          <div className="rounded-[12px] border border-line bg-card px-4 py-4">
            <Skeleton lines={3} />
          </div>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="py-16 text-center text-[13px] text-ink-faint">
        读不到统计数据。请确认教师端内核已启动。
      </div>
    );
  }

  const { kpi, dist, subjects, hard } = data;
  const sessionDist = on && (sv?.reports ?? 0) > 0 ? sv!.dist : dist;
  const sessionSubjects =
    on && (sv?.subjects?.length ?? 0) > 0 ? sv!.subjects : subjects;
  const maxDist = Math.max(1, ...sessionDist.map((d) => d[1]));

  /* 最近提交（不再显示班级列：本页已经按班筛选，54px 塞不下"八年级(1)班"） */
  const recent = (students ?? [])
    .filter((s) => s.lastQid !== null && s.lastQid !== undefined)
    .sort((a, b) => (b.lastSeen || 0) - (a.lastSeen || 0))
    .slice(0, 6);

  /* ---------------- 一句话结论 ---------------- */
  const headline = inClass ? (
    questions.length === 0 ? (
      <>
        这堂课还没下发题目。点右上角「讲题」挑几道，学生做完这里就有逐题进度。
      </>
    ) : (
      <>
        这堂课下发 <b className="tnum">{assignN || totalN}</b> 题，
        <b className="tnum">{sv?.submitted ?? 0}</b>/{stat.seat || "?"} 人已交；
        达标线 <b className="tnum">{goal}</b> 题
        {autoGoal ? "（跟随下发题数）" : "（手动设定）"}
        {/* ★ 5.1.0：人数已经由左边的大数字承担，这里不再重复"10 人未达标" */}
        {stat.below + stat.zero === 0 ? <b className="text-ok">，全班都达标了</b> : null}。
      </>
    )
  ) : afterClass && last ? (
    <>
      上一堂（{last.label || klassLabel(last.klass)}）<b className="tnum">{last.reports}</b>{" "}
      人次已归档，平均 <b className="tnum">{Math.round(last.rate * 100)}%</b>
      {last.full > 0 ? `，满分 ${last.full} 人次` : ""}。
      <span className="text-ink-sub">要不要先看看这堂课的错题？</span>
    </>
  ) : (
    <>
      还没开始上课。
      {hard.length > 0 ? (
        <>
          最近累计 <b className="tnum">{kpi.reports}</b> 人次、平均{" "}
          <b className="tnum">{Math.round(kpi.rate * 100)}%</b>
          {subjects.length > 0 ? (
            <>
              ，最弱的是 <b>{subjectLabel(weakestSubject(subjects))}</b>
            </>
          ) : null}
          。
        </>
      ) : (
        "学生做完题点「评分上报」后，这里会给出本堂进度与实测数据。"
      )}
    </>
  );

  return (
    <>
      {/* ---------------- ① 状态条（5.1.0 精修） ----------------
          原来这里是 4 个等权重的数字（已交 / 达标 / 未达标 / 求助），老师说"看不出先管哪个"。
          现在只留**一个主数字**（课中 = 未达标人数），配一句人话 + 最多两个动作；
          其余计数降级成第二行的小字。 */}
      <div className="grid items-center gap-3 rounded-[12px] border border-line bg-card px-4 py-3 md:grid-cols-[auto_1px_1fr_auto]">
        <div className="flex items-baseline gap-1.5">
          <span
            className={cn(
              "tnum t-hero",
              inClass
                ? stat.below + stat.zero > 0
                  ? "text-danger"
                  : "text-ok"
                : "text-ink",
            )}
          >
            {inClass ? stat.below + stat.zero : stat.online}
          </span>
          <span className="t-note text-ink-faint">
            {inClass ? (
              <>
                人
                <br />
                未达标
              </>
            ) : (
              <>
                在线
                <br />/ {stat.seat}
              </>
            )}
          </span>
        </div>

        <div className="hidden h-[26px] w-px bg-line md:block" />

        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Badge tone={inClass ? "brand" : afterClass ? "ok" : "muted"}>
              {inClass
                ? `课中${sessionKlass ? " · " + klassLabel(sessionKlass) : ""}`
                : afterClass
                  ? "已下课"
                  : "课前"}
            </Badge>
            <span className="t-note text-ink-faint">
              {inClass && questions.length > 0
                ? `本轮 ${totalN} 题有提交 · 平均 ${Math.round((sv?.rate ?? 0) * 100)}%`
                : inClass
                  ? "本堂还没下发题目"
                  : `有成绩 ${stat.withScore}/${stat.seat} · 平均得分率 ${Math.round(kpi.rate * 100)}%`}
            </span>
          </div>
          <div className="t-body mt-1 text-ink">{headline}</div>
        </div>

        <div className="flex items-center gap-2 md:justify-end">
          {inClass && stat.below + stat.zero > 0 ? (
            <Button size="sm" variant="secondary" onClick={onGoStudents}>
              看这 {stat.below + stat.zero} 人
            </Button>
          ) : null}
          {stat.help.length > 0 ? (
            <Button size="sm" variant="primary" onClick={onGoStudents}>
              处理求助（{stat.help.length}）
            </Button>
          ) : null}
        </div>
      </div>

      <div className="mt-3 grid grid-cols-1 items-start gap-3 xl:grid-cols-[1fr_320px]">
        {/* ---------------- ② 本堂逐题进度 ---------------- */}
        <Card className="flex flex-col px-4 py-3">
          <div className="mb-2 flex items-center">
            <span className="text-[13px] font-semibold">本堂逐题进度</span>
            <span className="ml-2 text-[12px] text-ink-faint">
              得分率 · 满分人数
            </span>
            <button type="button"
              onClick={() => onGoTeach()}
              className="ml-auto inline-flex h-7 shrink-0 items-center rounded-[8px] px-2 text-[12px] text-brand-dark hover:bg-brand-soft"
            >
              去讲题 →
            </button>
          </div>

          {questions.length === 0 ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 py-10 text-center">
              <div className="text-[12px] text-ink-faint">
                {inClass
                  ? "本堂还没下发题目。"
                  : "上课后、或从讲题页下发题目，这里会逐题显示掌握情况。"}
              </div>
              <button type="button"
                onClick={() => onGoTeach()}
                className="rounded-[8px] bg-brand px-3 py-1.5 text-[12px] font-medium text-white hover:opacity-90"
              >
                去讲题页选题
              </button>
            </div>
          ) : (
            <div className="min-w-0">
              {questions.map((q) => {
                const worst = worstQ && worstQ.qid === q.qid && q.rate < 0.8;
                return (
                  <div
                    key={q.qid}
                    className="flex items-center gap-2 border-b border-line/50 py-1.5 last:border-b-0"
                  >
                    <span className="tnum w-[56px] shrink-0 text-[12px] text-ink-faint">
                      {q.qid}
                    </span>
                    <span
                      className="min-w-0 flex-1 truncate text-[12px]"
                      title={q.title || `题目 ${q.qid}`}
                    >
                      {q.title || `题目 ${q.qid}`}
                    </span>
                    <span className="flex w-[104px] shrink-0 items-center gap-1.5">
                      <Progress
                        value={q.rate * 100}
                        tone={q.rate >= 0.8 ? "ok" : q.rate >= 0.5 ? "brand" : "warn"}
                      />
                    </span>
                    <span
                      className={cn(
                        "tnum w-[38px] shrink-0 text-right text-[12px] font-semibold",
                        q.rate >= 0.8 ? "text-ok" : q.rate >= 0.5 ? "text-warn" : "text-danger",
                      )}
                    >
                      {Math.round(q.rate * 100)}%
                    </span>
                    <span
                      className={cn(
                        "tnum w-[56px] shrink-0 rounded-[5px] px-1.5 text-center text-[11px]",
                        q.n > 0 && q.full === q.n
                          ? "bg-ok-soft text-ok"
                          : "bg-card-alt text-ink-faint",
                      )}
                      title="本堂这道题拿到满分的人数 / 作答人数"
                    >
                      {q.full}/{q.n}
                    </span>
                    <button type="button"
                      onClick={() => onGoTeach(q.qid)}
                      className={cn(
                        "inline-flex h-6 shrink-0 items-center rounded-[8px] px-2 text-[12px]",
                        worst
                          ? "bg-brand text-white hover:opacity-90"
                          : "border border-line bg-card text-ink-sub hover:bg-card-alt",
                      )}
                      title={`去讲题页并定位到 ${q.qid}`}
                    >
                      讲
                    </button>
                  </div>
                );
              })}

              {inClass ? (
                <div className="mt-2 grid gap-2 border-t border-line pt-2 sm:grid-cols-2">
                  <div className="text-[12px]">
                    <div className="mb-1 text-ink-faint">
                      本堂零作答 {stat.timedOut.length} 人
                      {stat.timedOut.length > 0 ? "（可能没打开软件）" : ""}
                    </div>
                    <div className="flex flex-wrap gap-1.5 text-ink-sub">
                      {stat.timedOut.slice(0, 8).map((n) => (
                        <span key={n} className="rounded-[4px] bg-card-alt px-1.5 py-0.5">
                          {n}
                        </span>
                      ))}
                      {stat.timedOut.length === 0 ? (
                        <span className="text-ink-faint">全部有作答</span>
                      ) : null}
                    </div>
                  </div>
                  <div className="text-[12px]">
                    <div className="mb-1 text-ink-faint">低于 80% 的题</div>
                    <div className="flex flex-wrap gap-1.5">
                      {questions.filter((q) => q.n > 0 && q.rate < 0.8).length === 0 ? (
                        <span className="text-ok">本堂每题都在 80% 以上</span>
                      ) : (
                        questions
                          .filter((q) => q.n > 0 && q.rate < 0.8)
                          .slice(0, 4)
                          .map((q) => (
                            <button type="button"
                              key={q.qid}
                              onClick={() => onGoTeach(q.qid)}
                              className="rounded-[4px] bg-warn-soft px-1.5 py-0.5 text-warn hover:opacity-80"
                              title="去讲这题"
                            >
                              {q.qid} {Math.round(q.rate * 100)}%
                            </button>
                          ))
                      )}
                    </div>
                  </div>
                </div>
              ) : null}
            </div>
          )}
          <div className="mt-2 border-t border-line/60 pt-1.5 text-[11px] leading-4 text-ink-faint">
            口径：本堂 = 上课之后 + 本轮下发之后；「满」= 该题得分等于满分；
            「达标」= 本堂作答题数 ≥ 达标线（与学生页同一判据）。
          </div>
        </Card>

        {/* ★ 5.2.0 全量迁移：集中判分队列（空态说明会出现什么，不摆空表） */}
        <Card className="px-3 py-2.5">
          <div className="mb-1.5 flex items-center">
            <span className="text-[13px] font-semibold">集中判分队列</span>
            <span className="ml-2 text-[11px] text-ink-faint">学生交卷后自动回分</span>
          </div>
          {queue.length === 0 ? (
            <div className="rounded-[8px] border border-dashed border-line px-3 py-2.5 text-[12px] text-ink-sub">
              本堂还没有集中判分任务。学生交卷后，这里会显示待判 / 判分中 / 已回的进度。
            </div>
          ) : (
            <div className="divide-y divide-line">
              {queue.map((a) => {
                const tone =
                  a.state === "done" ? "ok"
                    : a.state === "failed" ? "danger"
                      : a.state === "running" ? "brand" : "warn";
                const label =
                  a.state === "done" ? `已回 ${a.got ?? 0}/${a.total ?? 0}`
                    : a.state === "failed" ? "判分失败"
                      : a.state === "running" ? "判分中" : "待判";
                return (
                  <div key={a.attempt_id} className="flex items-center gap-2 py-1.5 text-[12px]">
                    <span className="min-w-0 flex-1 truncate">
                      <b className="font-medium">{a.student || "未知学生"}</b>
                      <span className="ml-2 text-ink-sub">题号 {a.qid}</span>
                    </span>
                    <Badge tone={tone}>{label}</Badge>
                    {a.state === "failed" && a.error ? (
                      <span className="max-w-[180px] truncate text-[11px] text-danger" title={a.error}>
                        {a.error}
                      </span>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        {/* ---------------- ③ 现在要处理的 + 最近提交 ---------------- */}
        <div className="flex flex-col gap-3">
          <Card className="px-3 py-2.5">
            <div className="mb-1.5 flex items-center">
              <span className="text-[13px] font-semibold">现在要处理的</span>
              <span className="ml-2 text-[11px] text-ink-faint">
                {inClass ? "本堂" : "当前筛选"}
              </span>
            </div>
            {/** 课中看"达标/未达标"；课前/课后没有本堂口径，就看"谁没连上" */}
            {inClass ? (
              <TodoRow
                icon="!"
                tone="danger"
                title={`${stat.below + stat.zero} 人未达标`}
                sub={
                  stat.below + stat.zero > 0
                    ? `零作答 ${stat.zero} · 做少了 ${stat.below}`
                    : "本堂没有未达标的学生"
                }
                action={stat.below + stat.zero > 0 ? "去处理" : ""}
                onClick={onGoStudents}
              />
            ) : (
              <TodoRow
                icon="!"
                tone="danger"
                title={`${stat.seat - stat.online} 人不在线`}
                sub={
                  stat.seat - stat.online > 0
                    ? "学生端没开或断网，点开名单逐个看"
                    : "当前筛选范围里全部在线"
                }
                action={stat.seat - stat.online > 0 ? "去处理" : ""}
                onClick={onGoStudents}
              />
            )}
            <TodoRow
              icon="?"
              tone="warn"
              title={`${stat.help.length} 人在求助`}
              sub={
                stat.help.length > 0
                  ? stat.help
                      .slice(0, 3)
                      .map((c) => c.student)
                      .join(" · ")
                  : "没有人举手"
              }
              action={stat.help.length > 0 ? "去处理" : ""}
              onClick={onGoStudents}
            />
            <TodoRow
              icon="✕"
              tone="brand"
              title={`${hard.length > 0 ? "累计最该讲的题" : "错题清单"}`}
              sub={
                hard.length > 0
                  ? `${hard[0].qid} 得分率 ${Math.round(hard[0].rate * 100)}%（${hard[0].n} 人）`
                  : "还没有足够的数据"
              }
              action="看错题"
              onClick={onGoWrong}
            />
          </Card>

          <Card className="flex min-h-0 flex-1 flex-col px-3 py-2.5">
            <div className="mb-1 flex items-center">
              <span className="text-[13px] font-semibold">最近提交</span>
              <span className="ml-auto text-[11px] text-ink-faint">实时</span>
            </div>
            {recent.length === 0 ? (
              <div className="py-6 text-center text-[12px] text-ink-faint">
                还没有学生交卷。
              </div>
            ) : (
              <div className="divide-y divide-line/60">
                {recent.map((r) => (
                  <button type="button"
                    key={`${r.klass}-${r.student}`}
                    onClick={() => onOpenStudent(r)}
                    className="flex w-full items-center gap-2 py-1.5 text-left hover:bg-card-alt"
                  >
                    {/* 只有"全部班级"时才显示班级：不然同名列分不清是谁 */}
                    {!klass ? (
                      <span className="w-[76px] shrink-0 truncate text-[11px] text-ink-faint">
                        {r.klass || "—"}
                      </span>
                    ) : null}
                    <span className="min-w-0 flex-1 truncate text-[12px]">
                      {r.student}
                    </span>
                    <span className="tnum shrink-0 text-[11px] text-ink-faint">
                      {r.lastQid}
                    </span>
                    <span
                      className={cn(
                        "tnum w-[52px] shrink-0 text-right text-[12px] font-semibold",
                        r.lastTotal > 0 && r.lastScore >= r.lastTotal
                          ? "text-ok"
                          : "text-ink",
                      )}
                    >
                      {r.lastScore}
                      <span className="text-[11px] font-normal text-ink-faint">
                        /{r.lastTotal}
                      </span>
                    </span>
                    <span className="tnum w-[38px] shrink-0 text-right text-[11px] text-ink-faint">
                      {fmtTime(r.lastSeen)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* ---------------- ④ 堂末体检 ---------------- */}
      <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-3">
        <Card className="px-4 py-3">
          <div className="mb-2 flex items-center">
            <span className="text-[13px] font-semibold">分数段分布</span>
            <span className="ml-2 text-[12px] text-ink-faint">
              {on && (sv?.reports ?? 0) > 0
                ? `本堂 ${sv?.reports} 人次`
                : `累计 ${kpi.reports} 人次`}
            </span>
          </div>
          {kpi.reports === 0 && (sv?.reports ?? 0) === 0 ? (
            <div className="py-6 text-center text-[12px] text-ink-faint">
              还没有成绩，分布图暂不可用。
            </div>
          ) : (
            <div className="flex h-[74px] items-end gap-2.5">
              {sessionDist.map(([band, n]) => (
                <div key={band} className="flex min-w-0 flex-1 flex-col items-center gap-1">
                  <span className="tnum text-[11px] text-ink-sub">{n}</span>
                  <div
                    className="w-full rounded-t-[3px] bg-brand/80"
                    style={{ height: `${(n / maxDist) * 46}px`, minHeight: n > 0 ? 3 : 0 }}
                  />
                  <span className="tnum text-[11px] text-ink-faint">{band}</span>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="px-4 py-3">
          <div className="mb-2 flex items-center">
            <span className="text-[13px] font-semibold">各科得分率</span>
            <span className="ml-auto text-[12px] text-ink-faint">
              {on && (sv?.subjects?.length ?? 0) > 0 ? "本堂" : "累计"}
            </span>
          </div>
          {sessionSubjects.length === 0 ? (
            <div className="py-6 text-center text-[12px] text-ink-faint">
              还没有分科数据。
            </div>
          ) : (
            <div className="space-y-1.5">
              {sessionSubjects.map((s) => (
                <div key={s.subject} className="flex items-center gap-2">
                  <span className="w-[68px] shrink-0 text-[12px]">
                    {subjectLabel(s.subject)}
                  </span>
                  <Progress
                    value={s.rate * 100}
                    tone={s.rate >= 0.8 ? "ok" : s.rate >= 0.5 ? "brand" : "warn"}
                    className="flex-1"
                  />
                  <span className="tnum w-[62px] shrink-0 text-right text-[12px] text-ink-sub">
                    {Math.round(s.rate * 100)}%
                  </span>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="px-4 py-3">
          <div className="mb-2 flex items-center">
            <span className="text-[13px] font-semibold">与上一堂比</span>
            <span className="ml-auto text-[12px] text-ink-faint">
              {last ? fmtLesson(last) : "—"}
            </span>
          </div>
          {!last ? (
            <div className="py-6 text-center text-[12px] text-ink-faint">
              还没有已归档的堂课。下课后会自动归档，下次就能对比。
            </div>
          ) : (
            <div className="space-y-1.5 text-[12px]">
              <Compare
                k="平均得分率"
                now={on && (sv?.reports ?? 0) > 0 ? sv!.rate : kpi.rate}
                before={last.rate}
                pct
              />
              <Compare
                k="满分人次"
                now={on && (sv?.reports ?? 0) > 0 ? (sv?.full ?? 0) : kpi.full}
                before={last.full}
              />
              <Compare
                k="提交人次"
                now={on && (sv?.reports ?? 0) > 0 ? sv!.reports : kpi.reports}
                before={last.reports}
              />
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

/* ------------------------------------------------------------------ 小件 */


function TodoRow({
  icon,
  tone,
  title,
  sub,
  action,
  onClick,
}: {
  icon: string;
  tone: "danger" | "warn" | "brand";
  title: string;
  sub: string;
  action: string;
  onClick: () => void;
}) {
  const bg =
    tone === "danger" ? "bg-danger" : tone === "warn" ? "bg-warn" : "bg-brand";
  return (
    <div className="mb-1.5 flex items-center gap-2 rounded-[8px] border border-line px-2 py-1.5 last:mb-0">
      <span
        className={cn(
          "grid h-[20px] w-[20px] shrink-0 place-items-center rounded-[8px] text-[11px] font-semibold text-white",
          bg,
        )}
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[12px] font-medium">{title}</span>
        <span className="block truncate text-[11px] text-ink-faint" title={sub}>
          {sub}
        </span>
      </span>
      {action ? (
        <button type="button"
          onClick={onClick}
          className="shrink-0 rounded-[8px] border border-line bg-card px-2 py-0.5 text-[11px] text-ink-sub hover:bg-card-alt"
        >
          {action}
        </button>
      ) : null}
    </div>
  );
}

function Compare({
  k,
  now,
  before,
  pct,
}: {
  k: string;
  now: number;
  before: number;
  pct?: boolean;
}) {
  const d = now - before;
  const fmt = (v: number) => (pct ? `${Math.round(v * 100)}%` : String(Math.round(v)));
  const sign = d > 0 ? "+" : d < 0 ? "−" : "±";
  const txt = pct
    ? `${sign}${Math.abs(Math.round(d * 100))}`
    : `${sign}${Math.abs(Math.round(d))}`;
  return (
    <div className="flex items-center gap-2">
      <span className="w-[76px] shrink-0 text-ink-sub">{k}</span>
      <span className="tnum text-[12px] font-semibold">{fmt(now)}</span>
      <span
        className={cn(
          "tnum ml-auto rounded-[4px] px-1.5 py-0.5 text-[11px]",
          d > 0
            ? "bg-ok-soft text-ok"
            : d < 0
              ? "bg-danger-soft text-danger"
              : "bg-card-alt text-ink-faint",
        )}
        title={`上一堂 ${fmt(before)}`}
      >
        {txt}
      </span>
    </div>
  );
}

/** 得分率最低的科目（人次太少的（<3）不算，避免一两个人拉低就成"最弱"） */
function weakestSubject(list: { subject: string; n: number; rate: number }[]): string {
  const ok = list.filter((s) => s.n >= 3);
  if (ok.length === 0) return list[0]?.subject ?? "";
  return ok.reduce((a, b) => (b.rate < a.rate ? b : a)).subject;
}

function subjectLabel(s: string): string {
  const map: Record<string, string> = {
    word: "Word",
    excel: "Excel",
    ppt: "PPT",
    win: "Windows",
    net: "因特网",
    single: "单选题",
    judge: "判断题",
    choice: "选择题",
  };
  return map[(s || "").toLowerCase()] || s || "其它";
}

function fmtLesson(l: NonNullable<LessonLast>): string {
  const d = new Date((l.ended_at || l.started_at) * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${l.label || ""}`.trim();
}

/** 时间戳 → HH:MM（今天）/ MM-DD（更早） */
function fmtTime(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  const today = new Date();
  const sameDay =
    d.getFullYear() === today.getFullYear() &&
    d.getMonth() === today.getMonth() &&
    d.getDate() === today.getDate();
  return sameDay
    ? `${p(d.getHours())}:${p(d.getMinutes())}`
    : `${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

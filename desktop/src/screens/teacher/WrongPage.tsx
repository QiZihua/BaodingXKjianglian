/* 错题页 4.3.3（A 紧凑表格 + 常驻详情 / B 按人 Tab / 本堂错题导出）
 *
 * 3.x 起这里一直是「一列可展开卡片」：每行约 60px，一次只能展开一道题，
 * 题一多老师就得反复「找题 → 展开 → 收起」。4.3.3 改成左右常驻：
 *   左栏行高 27px，一屏约 18~20 道；点哪一行右栏立刻换，零展开收起。
 * 「按人」Tab 是另一条视线：分母来自在座名单（seen），所以**一题没做的人
 * 也在表里**，不会被「没有错题」悄悄过滤掉 —— 这正是 4.3.3 要解决的问题。
 *
 * 数据全部来自内核 /api/teacher/wrong/by_student（按题 / 按人 / 范围一次给全），
 * 前端只做筛选与呈现，不自己算错误率、不自己判断达标。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Select, TextInput } from "@/components/ui/kit";
import ScopeBar, { ClassGrid, type ScopeView } from "@/components/ScopeBar";
import Empty from "@/components/ui/Empty";
import { useToast } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { POLL, usePolling } from "@/lib/poll";
import { klassLabel } from "@/lib/format";
import { ApiError } from "@/lib/api";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import type {
  TeacherWrongItem,
  TeacherWrongPerson,
  TeacherWrongScope,
} from "@/lib/apiTeacher";

type Tab = "byQ" | "byPerson";
type SortKey = "students" | "rate" | "qid";
type PersonChip = "all" | "below" | "zero";

/** 按人 Tab 每行显示的错题 chip 数：chip 里带短题面后变宽，3 个刚好一行放得下 */
const WRONG_CHIPS_PER_ROW = 3;

const EMPTY_SCOPE: TeacherWrongScope = {
  inClass: false, klass: "", goal: 0, auto: true,
  assignCount: 0, unsigned: [], below: [],
};

/** 机号两位数补零（后端 seat 是数字，界面写法与 StuCard.seatOf 一致） */
function seatText(n: number | null): string {
  return n === null || n === undefined ? "—" : String(n).padStart(2, "0");
}

/** 空题面统一兜底：表格、行悬停、详情标题、按人 chip 悬停都用同一个文案，
    不再让「（无题面标题）」和裸 qid 两处口径打架。 */
function titleOrQid(title: string, qid: number): string {
  return title.trim() || `题 ${qid}`;
}

/** 按人 chip 里的短题面：题号后面跟 4 个字，放不下用省略号；完整题面走悬停。
    4 字是为了让 3 个 chip 在 1366 下列宽里仍然排得下一行（行高保持 30px）。 */
function shortTitle(title: string, n = 4): string {
  const t = title.trim();
  if (!t) return "";
  return t.length > n ? `${t.slice(0, n)}…` : t;
}

export default function WrongPage({
  filter,
  onClearFocus,
  classes = [],
  days = [],
  inClass = false,
  sessionKlass = "",
}: {
  filter: TeacherFilter;
  onClearFocus?: () => void;
  classes?: string[];
  days?: string[];
  inClass?: boolean;
  sessionKlass?: string;
}) {
  /* ★ 6.2：班级 / 时间从顶栏搬到页内（`filter` 只保留热点与演示开关）。
     ★ 6.2.2：照抄 5.9.0 进度页：「全部班级 | 本班」两段；
     「全部班级」= 班级卡片网格（点卡片进那个班），「本班」= 当前班的错题明细。
     上课中默认停在本堂班 + 本堂时间，但不再锁死 —— 可切任意班 / 全部历史。 */
  const [view, setView] = useState<ScopeView>(inClass ? "class" : "all");
  const [klass, setKlass] = useState(inClass && sessionKlass ? sessionKlass : "");
  const [day, setDay] = useState(inClass ? "session" : "");
  useEffect(() => {
    if (inClass) {
      setView("class");
      setKlass(sessionKlass || "");   // 混班（sessionKlass 为空）= 本堂全体
      setDay("session");
    } else {
      setView("all");
      setDay("");
    }
  }, [inClass, sessionKlass]);
  const pickClass = (k: string) => {
    setKlass(k);
    setView("class");
    /* 课中切到别的班：时间自动放宽到「全部」，否则看到的是「别班本堂」= 空 */
    if (inClass && k && k !== sessionKlass) setDay("");
  };
  const pickAllAggregate = () => {
    setKlass("");
    setView("class");
    if (inClass) setDay("session");
  };
  const f: TeacherFilter = useMemo(
    /* day 显式传 "all"：告诉后端「这是我主动选的全部」，课中也不要再套本堂 */
    () => ({ ...filter, klass: klass || undefined, day: day || "all" }),
    [filter, klass, day],
  );
  const [items, setItems] = useState<TeacherWrongItem[]>([]);
  const [people, setPeople] = useState<TeacherWrongPerson[]>([]);
  const [scope, setScope] = useState<TeacherWrongScope>(EMPTY_SCOPE);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const [tab, setTab] = useState<Tab>("byQ");
  const [selected, setSelected] = useState<number | null>(null);
  const [sort, setSort] = useState<SortKey>("students");
  const [subject, setSubject] = useState("all");
  const [onlyUnfixed, setOnlyUnfixed] = useState(true);
  const [query, setQuery] = useState("");
  const [personChip, setPersonChip] = useState<PersonChip>("all");
  const [personQuery, setPersonQuery] = useState("");
  const [exportOpen, setExportOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  /* 统一走全局可交互 Toast */
  const toastApi = useToast();
  const flash = useCallback(
    (msg: string, tone: "info" | "ok" | "danger" = "info", detail?: string) => {
      toastApi.push({ message: msg, tone, detail });
    },
    [toastApi],
  );

  const refresh = useCallback(async (silent = false) => {
    try {
      const r = await teacherApi.wrongByStudent(f);
      setItems(Array.isArray(r.items) ? r.items : []);
      setPeople(Array.isArray(r.people) ? r.people : []);
      setScope(r.scope || EMPTY_SCOPE);
      setErr(null);
    } catch (e) {
      if (!silent) setErr(e instanceof ApiError ? e.message : "读不到错题数据");
    } finally {
      setLoading(false);
    }
  }, [f]);

  /* 内核每 5 秒也在刷主界面；错题页自己拉一次，避免讲评时数据停在上节课。 */
  usePolling(() => refresh(true), POLL.session, { onMount: () => refresh() });

  /* 换班/换日期立刻重取，不等下一轮 5 秒（首轮由上面的 onMount 负责） */
  const firstLoad = useRef(true);
  useEffect(() => {
    if (firstLoad.current) {
      firstLoad.current = false;
      return;
    }
    void refresh();
  }, [refresh]);

  const subjects = useMemo(() => {
    const s = new Set<string>();
    for (const it of items) if (it.subject) s.add(it.subject);
    return Array.from(s).sort();
  }, [items]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    const arr = items.filter((w) => {
      if (subject !== "all" && w.subject !== subject) return false;
      if (onlyUnfixed && w.students <= 0) return false;
      if (q && !(`${w.qid}`.includes(q) || (w.title || "").toLowerCase().includes(q)))
        return false;
      return true;
    });
    arr.sort((a, b) => {
      if (sort === "rate") return b.rate - a.rate || a.qid - b.qid;
      if (sort === "qid") return a.qid - b.qid;
      return b.students - a.students || b.rate - a.rate || a.qid - b.qid;
    });
    return arr;
  }, [items, subject, onlyUnfixed, query, sort]);

  const detail = useMemo(
    () => shown.find((w) => w.qid === selected) ?? shown[0] ?? null,
    [shown, selected],
  );

  const shownPeople = useMemo(() => {
    const q = personQuery.trim().toLowerCase();
    return people.filter((p) => {
      if (personChip === "below" && p.level === "ok") return false;
      if (personChip === "zero" && p.level !== "zero") return false;
      if (q && !(p.student.toLowerCase().includes(q) ||
                 seatText(p.seat).includes(q) ||
                 p.wrongs.some((w) => `${w.qid}`.includes(q)))) return false;
      return true;
    });
  }, [people, personChip, personQuery]);

  const belowCount = people.filter((p) => p.level !== "ok").length;
  const zeroCount = people.filter((p) => p.level === "zero").length;

  const doExport = async (mode: "class" | "each" | "both") => {
    setExportOpen(false);
    setBusy(true);
    try {
      const r = await teacherApi.exportWrong(mode, f);
      // 导出是可逆操作：给成功 Toast + 产物位置，不弹结果 Modal、不需要二次确认
      flash(r.message || "已导出错题清单", "ok", r.folder);
    } catch (e) {
      flash(e instanceof ApiError ? e.message : "导出失败，检查内核是否在运行", "danger");
    } finally {
      setBusy(false);
    }
  };

  const isSessionView = day === "session";

  const bar = (
    <div className="mb-2">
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
    </div>
  );

  /* 「全部班级」= 班级卡片网格（照 5.9.0 进度页）；点卡片进那个班的错题 */
  if (view === "all") {
    return (
      <>
        {bar}
        <ClassGrid
          classes={classes}
          active={undefined}
          onPick={pickClass}
          showAll
          allHint="各班合计（全校错题）"
          onAll={pickAllAggregate}
        />
      </>
    );
  }

  if (loading) {
    /* 读取中也保留范围条：换完班要能立刻再换回去 */
    return (
      <>
        {bar}
        <div className="py-16 text-center text-[13px] text-ink-faint">正在读取…</div>
      </>
    );
  }

  return (
    <>
      {err ? (
        <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] text-danger">
          {err}
        </div>
      ) : null}

      {filter.hotspot ? (
        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-[8px] border border-brand/25 bg-brand-soft px-3 py-2 text-[12px] text-brand-dark">
          <span>只看热点：<b>{filter.hotspot}</b></span>
          <span className="text-[11px] opacity-75">按题、按人和导出都只包含这个热点的失分点。</span>
          {onClearFocus ? (
            <button type="button" onClick={onClearFocus} className="ml-auto rounded-[8px] border border-brand/30 bg-card px-2 py-0.5 text-[11px] hover:underline">
              清除热点筛选
            </button>
          ) : null}
        </div>
      ) : null}

      {/* ------------------------------ 页头 ------------------------------ */}
      {bar}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="flex overflow-hidden rounded-[8px] border border-line bg-card-alt p-0.5">
          <button
            type="button"
            aria-pressed={tab === "byQ"}
            onClick={() => setTab("byQ")}
            className={cn(
              "rounded-[8px] px-3 py-1 text-[12px] font-medium transition-colors dur-fast",
              tab === "byQ"
                ? "bg-card text-brand-dark shadow-[0_1px_2px_rgba(27,34,51,.10)]"
                : "text-ink-sub hover:text-ink",
            )}
          >
            按题（{items.length}）
          </button>
          <button
            type="button"
            aria-pressed={tab === "byPerson"}
            onClick={() => setTab("byPerson")}
            className={cn(
              "rounded-[8px] px-3 py-1 text-[12px] font-medium transition-colors dur-fast",
              tab === "byPerson"
                ? "bg-card text-brand-dark shadow-[0_1px_2px_rgba(27,34,51,.10)]"
                : "text-ink-sub hover:text-ink",
            )}
          >
            按人（{people.length}）
          </button>
        </div>

        {/* ★ 5.1.1：原来「本堂锁定 · 3 班 · 只看本堂数据」+ 第二枚徽标 + 达标线三块
            并排，把工具条挤成了两行。现在合并成一段紧凑说明：状态 → 数字 → 口径。 */}
        {/* 6.2.2：徽标说的是「现在这一屏看的是什么」—— 跟着页内范围条走，
            课中切到别班 / 全部历史时不再冒充「本堂」。 */}
        <Badge tone={scope.inClass && isSessionView ? "brand" : "muted"} title={
          isSessionView && scope.inClass
            ? "正在看本堂：本班 + 上课之后上报的成绩"
            : `正在看${klass ? ` ${klassLabel(klass)} ` : "全校"}${day === "session" ? " · 本堂" : day && day !== "all" ? ` · ${day}` : " · 全部历史"}（随上方范围条变化）`
        }>
          {isSessionView && scope.inClass
            ? `本堂 · ${klass ? klassLabel(klass) : "全体"}`
            : `${klass ? klassLabel(klass) : "全校"} · ${day === "session" ? "本堂" : day && day !== "all" ? day : "全部"}`}
        </Badge>

        {scope.inClass ? (
          <span
            className="shrink-0 whitespace-nowrap text-[12px] text-ink-faint"
            title={`本堂 ${zeroCount} 人零作答 · 达标线 ${scope.goal} 题（${scope.auto ? "跟随下发题数" : "老师设定"}）`}
          >
            <b className={cn("tnum", belowCount > 0 ? "text-danger" : "text-ok")}>{belowCount}</b> 未达标
          </span>
        ) : null}

        {/* flex-wrap + 子项 shrink-0：空间不足时控件整体换行，绝不被压成竖排单字。
            外层顶栏本来就 flex-wrap，这里补上内层，导出按钮不会再被挤掉最后一个字。 */}
        {/* ★ 5.1.1：8 个控件挤一行在 1366 上必然折成参差的两行。
            改成"两条有意分组"：第一行 视图 + 状态 + 导出，第二行 筛选工具。
            这样窄屏也不会出现"左边一个搜索框、右边一个按钮、中间空一片"的断口。 */}
        <span className="ml-auto flex flex-wrap items-center justify-end gap-2">
          {tab === "byQ" ? (
            <>
              <Select
                value={sort}
                onChange={(v) => setSort(v as SortKey)}
                options={[
                  { value: "students", label: "按错的人数" },
                  { value: "rate", label: "按错误率" },
                  { value: "qid", label: "按题号" },
                ]}
                /* 132px 装不下「排序：错的人数」：内容盒要扣 pl-3 + pr-8，
                   原生 select 会静默裁掉最后一个字。放大到 172px。 */
                className="w-[112px]"
              />
              <Select
                value={subject}
                onChange={setSubject}
                options={[
                  { value: "all", label: "全部科目" },
                  ...subjects.map((s) => ({ value: s, label: s })),
                ]}
                /* 科目名可能是「Word 文字处理」这类长文案，留足 160px */
                className="w-[110px]"
              />
              <button
                type="button"
                onClick={() => setOnlyUnfixed((v) => !v)}
                title="只显示还有人没改对的题"
                className={cn(
                  "h-7 shrink-0 whitespace-nowrap rounded-[8px] border px-2.5 text-[12px] transition-colors dur-fast",
                  onlyUnfixed
                    ? "border-brand/40 bg-brand-soft text-brand-dark"
                    : "border-line bg-card text-ink-sub hover:border-brand/40 hover:text-ink",
                )}
              >
                只看未改对
              </button>
              <span className="w-[132px] shrink-0">
                <TextInput
                  value={query}
                  onChange={setQuery}
                  placeholder="搜题号 / 题面…"
                  ariaLabel="搜索错题"
                  className="h-7 text-[12px]"
                />
              </span>
            </>
          ) : (
            <>
              <div className="flex shrink-0 flex-wrap gap-1">
                {([
                  ["all", `全部 ${people.length}`],
                  ["below", `未达标 ${belowCount}`],
                  ["zero", `零作答 ${zeroCount}`],
                ] as [PersonChip, string][]).map(([k, label]) => (
                  <button
                    key={k}
                    type="button"
                    aria-pressed={personChip === k}
                    onClick={() => setPersonChip(k)}
                    className={cn(
                      "shrink-0 whitespace-nowrap rounded-full border px-2.5 py-1 text-[12px] transition-colors dur-fast",
                      personChip === k
                        ? "border-danger/35 bg-danger-soft text-danger"
                        : "border-line bg-card text-ink-sub hover:text-ink",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span className="w-[170px] shrink-0">
                <TextInput
                  value={personQuery}
                  onChange={setPersonQuery}
                  placeholder="搜姓名 / 机号 / 题号…"
                  ariaLabel="搜索学生或题号"
                  className="h-7 text-[12px]"
              />
  </span>
            </>
          )}

          {/* 导出下拉：只出 TXT、不带姓名 */}
          <span className="relative shrink-0">
            <Button
              size="sm"
              variant="primary"
              disabled={busy}
              title="纯 TXT、不带姓名；下课时还会自动生成一份全班讲义"
              onClick={() => setExportOpen((v) => !v)}
            >
              {busy ? "导出中…" : isSessionView && scope.inClass ? "导出本堂错题 ▾" : "导出当前筛选 ▾"}
            </Button>
            {exportOpen ? (
              <>
                <span
                  className="fixed inset-0 z-[calc(var(--z-inline)-1)]"
                  onClick={() => setExportOpen(false)}
                />
                <span className="absolute right-0 top-[38px] z-[var(--z-inline)] block w-[232px] overflow-hidden rounded-[8px] border border-line bg-card shadow-[0_10px_28px_rgba(27,34,51,.16)]">
                  {([
                    ["class", "① 全班讲义", "按题、不点名，可直接发班级群"],
                    ["each", "② 每人一份", "按机号命名，只列他自己的错题"],
                    ["both", "③ 两份都要", "一次生成全班讲义 + 每人一份"],
                  ] as ["class" | "each" | "both", string, string][]).map(
                    ([mode, title, desc]) => (
                      <button
                        key={mode}
                        type="button"
                        disabled={busy}
                        onClick={() => void doExport(mode)}
                        className="block w-full border-b border-line px-3 py-2 text-left last:border-b-0 hover:bg-brand-soft/50 disabled:cursor-not-allowed disabled:opacity-55"
                      >
                        <span className="block text-[12px] font-medium text-ink">{title}</span>
                        <span className="block text-[11px] leading-snug text-ink-faint">
                          {desc}
                        </span>
                      </button>
                    ),
                  )}
                  <span className="block bg-bg px-3 py-1.5 text-[11px] leading-snug text-ink-faint">
                    只出 .txt（UTF-8）、不带姓名；存进「课堂记录」，下课时自动补一份全班讲义。
                  </span>
                </span>
              </>
            ) : null}
          </span>
        </span>
      </div>

      {/* ------------------------------ 内容 ------------------------------ */}
      {tab === "byQ" ? (
        <>
          {shown.length === 0 ? (
            <div className="flex min-h-[52vh] items-center justify-center">
              <Empty
                title={items.length === 0 ? (isSessionView ? "本堂还没有错题" : "还没有错题记录") : "没有符合筛选条件的题目"}
                hint={items.length === 0
                  ? "学生做完题点「评分上报」后，失分的操作点会汇总到这里。"
                  : "把上面的科目 / 考点筛选放宽，或清空关键词再试。"}
                action={items.length === 0 ? undefined : (
                  <Button size="sm" variant="secondary" onClick={() => {
                    setSubject("all"); setQuery(""); setOnlyUnfixed(false);
                  }}>清空筛选</Button>
                )}
              />
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
              {/* 左：紧凑表格 */}
              <div className="overflow-hidden rounded-[12px] border border-line bg-card">
                <div className="flex h-[26px] items-center gap-2 border-b border-line bg-card-alt px-2.5 text-[11px] font-medium text-ink-faint">
                  <span className="w-[52px] shrink-0">题号</span>
                  {/* 题面列按用户要求去掉；科目列吸收剩余宽度，数字列仍靠右 */}
                  <span className="min-w-0 flex-1">科目</span>
                  <span className="w-[76px] shrink-0 text-right">错 / 人次</span>
                  <span className="w-[58px] shrink-0 text-right">错误率</span>
                  <span className="w-[48px] shrink-0 text-right">已改对</span>
                </div>
                <div className="max-h-[calc(100vh-260px)] overflow-y-auto">
                  {shown.map((w) => (
                    <button
                      key={w.qid}
                      type="button"
                      onClick={() => setSelected(w.qid)}
                      title={titleOrQid(w.title, w.qid)}
                      className={cn(
                        "flex h-[27px] w-full items-center gap-2 border-b border-line/60 px-2.5 text-left text-[12px] transition-colors dur-fast last:border-b-0",
                        detail?.qid === w.qid
                          ? "bg-brand-soft shadow-[inset_2px_0_0_var(--color-brand)]"
                          : "hover:bg-card-alt",
                      )}
                    >
                      <span className="tnum w-[52px] shrink-0 text-ink-faint">{w.qid}</span>
                      {/* 题面列已去掉；完整题面仍保留在行悬停 title 与右侧详情悬停 */}
                      <span className="min-w-0 flex-1 truncate text-ink-faint">
                        {w.subject || "—"}
                      </span>
                      <span className="tnum w-[76px] shrink-0 text-right text-ink-sub">
                        {w.students} / {w.attempts}
                      </span>
                      <span
                        className={cn(
                          "tnum w-[58px] shrink-0 text-right font-semibold",
                          w.rate >= 0.6 ? "text-danger" : w.rate >= 0.3 ? "text-warn" : "text-ink",
                        )}
                      >
                        {Math.round(w.rate * 100)}%
                      </span>
                      <span className="tnum w-[48px] shrink-0 text-right text-ok">
                        {w.fixed || "—"}
                      </span>
                    </button>
                  ))}
                </div>
                <div className="border-t border-line bg-card-alt/50 px-2.5 py-1.5 text-[11px] text-ink-faint">
                  共 {shown.length} 道 · 点任意行切换右侧详情
                </div>
              </div>

              {/* 右：常驻详情 */}
              {detail ? (
                <div className="rounded-[12px] border border-line bg-card p-3.5">
                  {/* 第一行只显示题目 ID（用户定稿）；完整题面放悬停，避免标题占两行 */}
                  <div className="text-[13px] font-semibold" title={titleOrQid(detail.title, detail.qid)}>
                    题 {detail.qid}
                  </div>
                  <div className="mt-0.5 text-[12px] text-ink-faint">
                    {detail.subject || "综合"} · 本堂 {detail.attempts} 人次作答
                  </div>

                  <div className="mt-3 flex items-baseline gap-1.5">
                    <span className="tnum text-[28px] font-semibold leading-none text-danger">
                      {Math.round(detail.rate * 100)}%
                    </span>
                    <span className="text-[12px] text-ink-sub">错误率</span>
                    <span className="ml-auto text-[12px] text-ink-sub">
                      {detail.students} 人待讲 · {detail.fixed} 人已改对
                    </span>
                  </div>
                  <div className="mt-2 h-[5px] w-full overflow-hidden rounded-full bg-line">
                    <div
                      className="h-full rounded-full bg-brand"
                      style={{ width: `${Math.min(100, Math.max(0, detail.rate * 100))}%` }}
                    />
                  </div>

                  <div className="mt-3 text-[11px] font-medium tracking-wide text-ink-faint">
                    失分的小题（按人次）
                  </div>
                  <div className="mt-1.5 space-y-1">
                    {detail.subs.length === 0 ? (
                      <div className="text-[12px] text-ink-faint">没有更细的失分点</div>
                    ) : (
                      detail.subs.slice(0, 6).map((s, i) => (
                        <div key={`${s.sub}-${i}`} className="flex items-center gap-2 text-[12px]">
                          {/* 统一取 label || text || 第N小题，两行显示；完整文案仍走悬停 */}
                          <span
                            className="min-w-0 flex-1 line-clamp-2"
                            title={s.label || s.text || `第 ${s.sub} 小题`}
                          >
                            {s.label || s.text || `第 ${s.sub} 小题`}
                          </span>
                          <span className="h-[4px] w-[52px] shrink-0 overflow-hidden rounded-full bg-line">
                            <span
                              className="block h-full rounded-full bg-danger/70"
                              style={{
                                width: `${Math.min(100, (s.errors / (detail.subs[0]?.errors || 1)) * 100)}%`,
                              }}
                            />
                          </span>
                          <span className="tnum w-6 shrink-0 text-right text-danger">
                            {s.errors}
                          </span>
                        </div>
                      ))
                    )}
                  </div>

                  <div className="mt-3 text-[11px] font-medium tracking-wide text-ink-faint">
                    还没改对（{detail.names.filter((n) => !n.fixed).length} 人）
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {detail.names.filter((n) => !n.fixed).slice(0, 18).map((n) => (
                      <span
                        key={`${n.klass}-${n.student}`}
                        title={`${n.student} 错了 ${n.errors} 次，还没改对`}
                        className="rounded-full bg-danger-soft px-2 py-0.5 text-[11px] text-danger"
                      >
                        {n.student} ×{n.errors}
                      </span>
                    ))}
                    {detail.names.filter((n) => !n.fixed).length > 18 ? (
                      <span className="px-1 py-0.5 text-[11px] text-ink-faint">
                        还有 {detail.names.filter((n) => !n.fixed).length - 18} 人
                      </span>
                    ) : null}
                  </div>

                  {detail.fixed > 0 ? (
                    <>
                      <div className="mt-3 text-[11px] font-medium tracking-wide text-ink-faint">
                        已改对（{detail.fixed} 人，不用再讲）
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {detail.names.filter((n) => n.fixed).slice(0, 12).map((n) => (
                          <span
                            key={`${n.klass}-${n.student}`}
                            className="rounded-full bg-ok-soft px-2 py-0.5 text-[11px] text-ok"
                          >
                            {n.student}
                          </span>
                        ))}
                        {detail.names.filter((n) => n.fixed).length > 12 ? (
                          <span className="px-1 py-0.5 text-[11px] text-ink-faint">
                            还有 {detail.names.filter((n) => n.fixed).length - 12} 人
                          </span>
                        ) : null}
                      </div>
                    </>
                  ) : null}

                  <div className="mt-3 border-t border-dashed border-line pt-2 text-[11px] leading-snug text-ink-faint">
                    名单只在教师屏可见；导出的 .txt 一律不带姓名。窄屏时右栏自动折到表格下方。
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </>
      ) : (
        /* ------------------------------ B 按人 ------------------------------ */
        <div className="overflow-hidden rounded-[12px] border border-line bg-card">
          <div className="flex h-[26px] items-center gap-2 border-b border-line bg-card-alt px-2.5 text-[11px] font-medium text-ink-faint">
            <span className="w-[52px] shrink-0">机号</span>
            <span className="w-[92px] shrink-0">姓名</span>
            <span className="w-[62px] shrink-0 text-right">错题数</span>
            <span className="w-[86px] shrink-0 text-right">本堂作答</span>
            <span className="min-w-0 flex-1">错在哪几道 / 失分点</span>
            <span className="w-[86px] shrink-0 text-right">状态</span>
          </div>

          {shownPeople.length === 0 ? (
            <div className="flex min-h-[48vh] items-center justify-center">
              <Empty compact title="没有符合条件的学生"
                hint="放宽筛选条件，或清空关键词再试。"
                action={<Button size="sm" variant="secondary" onClick={() => {
                  setPersonChip("all"); setPersonQuery("");
                }}>清空筛选</Button>} />
            </div>
          ) : (
            shownPeople.map((p) => (
              <div
                key={`${p.klass}\u0000${p.student}`}
                className={cn(
                  "flex min-h-[30px] items-center gap-2 border-b border-line/60 px-2.5 py-1 text-[12px] last:border-b-0",
                  p.level === "zero"
                    ? "bg-danger-soft/45"
                    : p.level === "below" ? "bg-warn-soft/35" : "",
                )}
              >
                <span className="tnum w-[52px] shrink-0 font-semibold text-brand-dark">
                  {seatText(p.seat)}
                </span>
                <span className="w-[92px] shrink-0 truncate font-medium">{p.student}</span>
                <span className="tnum w-[62px] shrink-0 text-right text-danger">
                  {p.wrongCount} 道
                </span>
                <span
                  className={cn(
                    "tnum w-[86px] shrink-0 text-right font-semibold",
                    p.level === "zero" ? "text-danger"
                      : p.level === "below" ? "text-warn" : "text-ok",
                  )}
                >
                  {p.answered} / {p.goal || "—"}
                </span>
                <span className="flex min-w-0 flex-1 flex-wrap gap-1">
                  {p.wrongs.length === 0 ? (
                    <span className="text-ink-faint">
                      {p.level === "ok" ? "本堂没有留下错题" : "本堂没有评分记录"}
                    </span>
                  ) : (
                    p.wrongs.slice(0, WRONG_CHIPS_PER_ROW).map((w) => {
                      /* 题号 + 短题面：光有 6 位数字老师认不出是哪道题。
                         完整题面与失分点放悬停；空题面用统一的「题 N」兜底，
                         不再让裸 qid 冒充题面。 */
                      const brief = shortTitle(w.title);
                      return (
                        <span
                          key={w.qid}
                          title={`${titleOrQid(w.title, w.qid)}：${w.subs.map((s) => s[0]).join("、") || "无细分失分点"}`}
                          className={cn(
                            "max-w-[120px] shrink-0 truncate rounded-[8px] px-1.5 py-0.5 text-[11px]",
                            w.rate >= 0.6 ? "bg-danger-soft text-danger" : "bg-card-alt text-ink-sub",
                          )}
                        >
                          {w.qid}{brief ? ` ${brief}` : ""}
                        </span>
                      );
                    })
                  )}
                  {p.wrongs.length > WRONG_CHIPS_PER_ROW ? (
                    <span className="text-ink-faint">+{p.wrongs.length - WRONG_CHIPS_PER_ROW}</span>
                  ) : null}
                </span>
                <span className="w-[86px] shrink-0 text-right">
                  <span
                    className={cn(
                      "rounded-[8px] px-1.5 py-0.5 text-[11px] font-medium",
                      p.level === "zero" ? "bg-danger-soft text-danger"
                        : p.level === "below" ? "bg-warn-soft text-warn"
                          : "bg-ok-soft text-ok",
                    )}
                  >
                    {p.level === "zero" ? "零作答" : p.level === "below" ? "未达标" : "达标"}
                  </span>
                </span>
              </div>
            ))
          )}

          {/* 未签到机位：算，但单独标「未签到」，不计入未达标人数 */}
          {scope.unsigned.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-line bg-bg px-2.5 py-2 text-[12px] text-ink-faint">
              <span className="font-medium text-ink-sub">未签到 {scope.unsigned.length} 个机位：</span>
              {scope.unsigned.slice(0, 30).map((n) => (
                <span key={n} className="rounded-full border border-line bg-card px-2 py-0.5 text-[11px]">
                  {String(n).padStart(2, "0")} 号机
                </span>
              ))}
              {scope.unsigned.length > 30 ? (
                <span className="text-[11px] text-ink-faint">还有 {scope.unsigned.length - 30} 个</span>
              ) : null}
              <span>学生端没开 / 没登记 / 断网，不计入未达标人数。</span>
            </div>
          ) : null}
        </div>
      )}

      {toast ? (
        <div className="pointer-events-none fixed bottom-4 left-1/2 z-[var(--z-toast)] -translate-x-1/2 rounded-[10px] bg-overlay/95 px-3.5 py-2 text-[13px] text-white shadow-[0_10px_28px_rgba(27,34,51,.28)]">
          {toast}
        </div>
      ) : null}
    </>
  );
}

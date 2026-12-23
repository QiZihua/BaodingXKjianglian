import { useEffect, useMemo, useRef, useState } from "react";
import {
  hintHide,
  type HintQuestion,
  type HintItem,
} from "@/lib/tauri";
import { subjColor } from "@/lib/subject";

/* 操作提示窗（壳开的第三个独立置顶原生窗）。

   做题时 Office 盖住主界面，学生忘了某个操作，从题面卡或题面浮窗点开提示卡，
   看"在哪里设置"的菜单路径。容器是独立置顶窗：居中、不抢焦点、压浮窗之上。

   数据怎么过来：主窗口把本题提示卡交给壳（hint_set），壳再 eval 推进来。
   这里 250ms 轮询读全局变量，与题面浮窗同一套数据流，不引事件总线。

   分级口径：一级只显示操作目标 + 分值，路径默认折叠；点条目再展开菜单路径。
   提示只说明"在哪里设置"，具体取值（对齐方式、字符/磅值、颜色字号）以题面为准。

   ★ 7.0.7 视觉改稿（设计稿 `设计稿/7.0.7-操作提示窗视觉改稿.html` 方案 A「路径轨道」）：
   7.0.6 修完"打不开"和"装不下"之后，课堂反馈的问题变成"认不出"——
   0502004 三个评分点的考点名和路径**一模一样**（都叫「单元格填充色」，题面一句里
   要求三列分别填三色），折叠态只剩序号能区分。所以这版做四件事：
     1. 折叠态右挂「落点预览」（路径里的菜单段取前两跳），知道点进去会看到哪一节；
        同名评分点改挂「第 2/3 条」，并把题面原句（sub）放进展开态。
     2. 展开态把路径 chip 分三类：虚线＝你要动手、描边＝菜单导航、实心学科色＝最后要点的按钮。
        7.0.6 五个 chip 一样深浅，学生要读完五块才知道点哪儿。
     3. 顶部两句重复说明收成一条「概况条」（N 个评分点 · 共 M 分｜已展开 x/N + 轨道），
        480 宽窗里省出近 80px。
     4. 重复点（「与上一点是同一操作」）灰化、徽章变「·」、不可展开 ——
        它不是新任务，只是再校验一次，给轨道会让学生以为要再做一遍。
   不改数据字段以外的任何东西：窗宽仍 480、高仍按主屏 72%（460~880）clamp（壳里 hint_size）。 */

const POLL_MS = 250;

/* 设计稿评审 / 浏览器自检钩子：?hint=1&demo=1 时用这份示例卡渲染。
   Tauri 壳开的提示窗 URL 不带参数，所以真实链路永远走不到这里；
   加它的理由与 App.tsx 的 ?egg=mock、?report=mock 一样 —— 改版式时要能在
   浏览器里直接看提示卡长什么样，不必每次装包到机房里点一遍。

   ★ 7.0.6：示例卡换成**真实题库里点数最多的一题**（0421001，PPT 9 个评分点，
   路径也够长）。7.0.5 那份只有 2 条短路径，撑不满窗口，「全部展开后溢出」
   这种问题在评审页根本复现不出来 —— 示例数据要挑最坏情况，不能挑最好情况。 */
const DEMO_Q: HintQuestion = {
  id: 421001,
  kind: "PPT",
  title: "PPT 第 0421001 题",
  type: "ppt",
  hints: [
    { target: "插入文本框", pnt: 2, path_hint: "插入 → 文本组 → 文本框 → 横排文本框 → 在幻灯片上拖出框 → 输入文字", sub: "在第 1 张幻灯片上插入横排文本框，输入标题文字" },
    { target: "插入文本框", pnt: 2, path_hint: "（与上一点是同一操作）文本框已在且框中文字匹配即得分，不用再插一个", sub: "在第 1 张幻灯片上插入横排文本框，输入标题文字" },
    { target: "输入文字", pnt: 2, path_hint: "单击文本框内部 → 输入文字" },
    { target: "字体名称", pnt: 1, path_hint: "选中文字 → 开始 → 字体组 → 字体框选字体" },
    { target: "字号", pnt: 1, path_hint: "选中文字 → 开始 → 字体组 → 字号框填数值" },
    { target: "加粗", pnt: 1, path_hint: "选中文字 → 开始 → 字体组 → 加粗（B）" },
    { target: "倾斜", pnt: 1, path_hint: "选中文字 → 开始 → 字体组 → 倾斜（I）" },
    { target: "幻灯片背景颜色", pnt: 1, path_hint: "右击幻灯片空白处 → 设置背景格式 → 填充 → 纯色填充 → 选颜色" },
    { target: "删除第一张幻灯片", pnt: 1, path_hint: "选中左侧第 1 张缩略图 → 右击 → 删除幻灯片" },
  ],
};

/** 是否要渲染评审示例卡（仅浏览器 URL 钩子，壳内恒为 false） */
function demoWanted(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return new URLSearchParams(window.location.search).get("demo") === "1";
  } catch {
    return false;
  }
}

/* ---------------------------------------------------------------- 路径解析 */

/** 「与上一点是同一操作」这类评分点：不是新任务，只是再校验一次 */
const DUP_RE = /同一操作/;

/** 学生自己要动手的步骤（不是菜单里的按钮）：选中、单击、输入、拖选、按 Delete… */
const ACT_RE =
  /^(选中|单击|双击|右击|点击|点|拖选|拖出|拖住|拖|输入|敲|按|光标|切到|打开|进入|在|将|把)/;

/** 菜单段里的口号性后缀，预览里留着没信息量 */
function compressStep(s: string): string {
  return s
    .replace(/^点(?=编辑栏)/, "")
    .replace(/左侧|右侧/g, "")
    .replace(/（插入函数）|\(插入函数\)/g, "")
    .replace(/[「」]/g, "")
    .trim();
}

/** 把 path_hint 拆成步骤（`→` 分隔；`›` 是历史数据里的老写法） */
function splitSteps(path: string): string[] {
  return String(path || "")
    .split(/→|›/)
    .map((n) => n.trim())
    .filter(Boolean);
}

/**
 * 折叠态的「落点预览」：这条路径点进去会落在哪一节菜单。
 * 取法：跳过"你自己动手"的步骤，菜单段取前两跳；函数题走「编辑栏 › fx」；
 * 只剩一步时就把那一步显示出来。
 */
function previewOf(steps: string[]): string[] {
  if (!steps.length) return [];
  if (steps.some((n) => n.includes("编辑栏"))) return ["编辑栏", "fx"];
  const nav = steps.filter((n) => !ACT_RE.test(n)).map(compressStep).filter(Boolean);
  const picks = nav.length ? nav : steps.map(compressStep);
  return picks.slice(0, 2);
}

/** 三类 step：末步＝实心（真正要点的按钮）、自主动作＝虚线、菜单＝描边 */
type StepKind = "solid" | "action" | "nav";

function stepKind(step: string, last: boolean): StepKind {
  if (last) return "solid";
  return ACT_RE.test(step) ? "action" : "nav";
}

/* ---------------------------------------------------------------- 图标 */

function BulbIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      /* width/height 是兜底：调用方传了 className 就整段替换默认类，
         漏写尺寸会让 svg 按 300×150 撑满整行（7.0.1 提示窗的「大箭头」事故）。 */
      width={16}
      height={16}
      className={className ?? "h-4 w-4"}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M9 18h6" />
      <path d="M10 22h4" />
      <path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.1h6c0-.8.4-1.6 1-2.1A7 7 0 0 0 12 2z" />
    </svg>
  );
}

function ChevIcon({ open, className }: { open: boolean; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      /* 同上：属性兜底 14×14，漏写尺寸类也不会撑成一张「占位图」 */
      width={12}
      height={12}
      className={className ?? "h-3 w-3"}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      style={{ transform: open ? "rotate(90deg)" : undefined }}
    >
      <path d="m9 6 6 6-6 6" />
    </svg>
  );
}

/* ---------------------------------------------------------------- 一条提示 */

function HintRow({
  index,
  total,
  dup,
  dupIndex,
  dupTotal,
  hint,
  open,
  color,
  onToggle,
}: {
  index: number;
  total: number;
  /** 这条是与上一点重复的校验点（灰化、不可展开） */
  dup: boolean;
  /** 本题内同名考点里的第几个（从 0 起）与同名总数，用来显示「第 2/3 条」 */
  dupIndex: number;
  dupTotal: number;
  hint: HintItem;
  open: boolean;
  color: { main: string; soft: string };
  onToggle: () => void;
}) {
  const steps = useMemo(() => splitSteps(hint.path_hint), [hint.path_hint]);
  const preview = useMemo(() => previewOf(steps), [steps]);
  const sameName = dupTotal > 1;
  const pnt = Number(hint.pnt) || 0;

  /* 折叠态右侧：同名评分点挂「第 k/m 条」（三条路径一样，预览没有区分力），
     其余挂落点预览（点进去会看到哪一节菜单）。 */
  const aside = sameName ? (
    <span className="shrink-0 text-[10.5px] text-ink-faint">
      第 {dupIndex + 1}/{dupTotal} 条
    </span>
  ) : preview.length ? (
    <span className="flex min-w-0 shrink items-center gap-1 text-[10.5px] leading-4 text-ink-faint">
      {preview.map((n, j) => (
        <span key={j} className="flex min-w-0 items-center gap-1">
          {j > 0 ? <span className="shrink-0 opacity-60">›</span> : null}
          <span className="max-w-[104px] truncate">{n}</span>
        </span>
      ))}
      {preview.length < steps.length ? <span className="shrink-0 opacity-60">…</span> : null}
    </span>
  ) : null;

  /* 重复点：静态行，不给展开，也不给学科色徽章 */
  if (dup) {
    return (
      <div className="flex min-h-[44px] items-center gap-2.5 rounded-[9px] border border-line bg-card-alt px-2.5 py-2">
        <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-line text-[11px] font-semibold text-ink-faint">
          ·
        </span>
        <span className="min-w-0 flex-1 text-[12px] leading-[1.45] text-ink-sub">
          {hint.target || "操作提示"}
          <span className="ml-1 text-[10.5px] text-ink-faint">（与上一点同一操作）</span>
        </span>
        <span className="shrink-0 text-[10.5px] text-ink-faint">不用再做</span>
        {pnt > 0 ? (
          <span className="tnum shrink-0 rounded-full border border-line px-1.5 py-px text-[11px] font-semibold text-ink-faint">
            {pnt} 分
          </span>
        ) : null}
      </div>
    );
  }

  return (
    <div
      className="overflow-hidden rounded-[9px] border bg-card transition-colors"
      style={{ borderColor: open ? color.main : "var(--color-line)" }}
    >
      <button
        type="button"
        onClick={onToggle}
        className="flex min-h-[44px] w-full items-center gap-2.5 px-2.5 py-2 text-left"
        aria-expanded={open}
      >
        {/* 序号徽章：折叠浅底、展开实心 —— 相当于「这条已打开」的标记，不用再加图标 */}
        <span
          className="tnum grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold transition-colors"
          style={
            open
              ? { background: color.main, color: "#fff" }
              : { background: color.soft, color: color.main }
          }
        >
          {index + 1}
        </span>
        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold leading-[1.45] text-ink">
          {hint.target || "操作提示"}
        </span>
        {aside}
        {pnt > 0 ? (
          <span
            className="tnum shrink-0 rounded-full border px-1.5 py-px text-[11px] font-semibold"
            style={{ borderColor: color.main, color: color.main }}
          >
            {pnt} 分
          </span>
        ) : null}
        <ChevIcon
          open={open}
          className="h-3 w-3 shrink-0 text-ink-faint transition-transform"
        />
      </button>

      {open ? (
        <div className="px-2.5 pb-2.5">
          {/* 同名评分点：先给题面原句，学生才知道"这条说的是哪件事" */}
          {sameName && hint.sub ? (
            <div className="mb-2 flex gap-1.5 border-t border-line pt-2 text-[11px] leading-[1.6] text-ink-faint">
              <span className="shrink-0">题面</span>
              <span className="min-w-0 break-words">{hint.sub}</span>
            </div>
          ) : null}
          <div
            className={
              "flex flex-wrap items-center gap-x-1.5 gap-y-2 " +
              (sameName && hint.sub ? "" : "border-t border-line pt-2.5")
            }
          >
            {steps.map((n, j) => {
              const kind = stepKind(n, j === steps.length - 1);
              return (
                <span key={j} className="flex min-w-0 max-w-full items-center gap-1.5">
                  {/* break-all：路径里混着英文字号、单元格区间、文件后缀（如
                      F2:F10、=AVERAGE(C2:F2)、*.mhtml），中文能断行、英文不会，
                      窄窗里会把这一行顶出容器（被 overflow-hidden 裁掉，看起来像"溢出"）。 */}
                  <span
                    className={
                      "min-w-0 break-all rounded-[6px] px-1.5 py-0.5 text-[11.5px] leading-5 " +
                      (kind === "solid"
                        ? "font-semibold"
                        : kind === "action"
                          ? "border border-dashed text-ink-sub"
                          : "border text-ink-sub")
                    }
                    style={
                      kind === "solid"
                        ? { background: color.main, color: "#fff" }
                        : { borderColor: "var(--color-line)", background: "var(--color-card)" }
                    }
                  >
                    {n}
                  </span>
                  {/* 分隔符挂在 chip 右边：480 宽窗里整组换行时，行首是一枚 chip 而不是孤零零的 › */}
                  {j < steps.length - 1 ? (
                    <span className="shrink-0 text-[11px] text-ink-faint">›</span>
                  ) : null}
                </span>
              );
            })}
          </div>
          {index === total - 1 ? (
            <div className="mt-2 text-[10.5px] leading-4 text-ink-faint">
              取值（颜色、字号、字符、磅值）以题目要求为准。
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/* ---------------------------------------------------------------- 窗口 */

export default function HintWindow() {
  const [rawQ, setQ] = useState<HintQuestion | null>(
    typeof window !== "undefined" ? (window.__XK_HINT_Q__ ?? null) : null,
  );
  const [open, setOpen] = useState<Set<number>>(new Set());

  useEffect(() => {
    const t = window.setInterval(() => {
      const cur = window.__XK_HINT_Q__ ?? null;
      setQ((old) => {
        const a = old ? JSON.stringify(old) : "";
        const b = cur ? JSON.stringify(cur) : "";
        return a === b ? old : cur;
      });
    }, POLL_MS);
    return () => window.clearInterval(t);
  }, []);

  /* 壳没推内容时才用评审示例卡（真实链路里 rawQ 一定有值） */
  const q = rawQ ?? (demoWanted() ? DEMO_Q : null);
  const hints = q?.hints ?? [];

  /* 换题 → 折叠状态重置。评审页（demo）反过来：默认**全部展开**，
     否则「全部展开后溢出」这类问题在浏览器里看不见。 */
  useEffect(() => {
    if (demoWanted() && hints.length) setOpen(new Set(hints.map((_, i) => i)));
    else setOpen(new Set());
  }, [q?.id]);

  const color = subjColor(q?.type || "word");

  /* 同名考点计数 + 可展开条目（重复点不参与展开/进度） */
  const stats = useMemo(() => {
    const nameCount = new Map<string, number>();
    hints.forEach((h) => {
      const k = (h.target || "").trim();
      nameCount.set(k, (nameCount.get(k) ?? 0) + 1);
    });
    const seen = new Map<string, number>();
    const dupIdx: number[] = [];
    const dupTot: number[] = [];
    hints.forEach((h) => {
      const k = (h.target || "").trim();
      const n = seen.get(k) ?? 0;
      seen.set(k, n + 1);
      dupIdx.push(n);
      dupTot.push(nameCount.get(k) ?? 1);
    });
    const dup = hints.map((h) => DUP_RE.test(String(h.path_hint || "")));
    const expandable = dup.map((d, i) => (d ? -1 : i)).filter((i) => i >= 0);
    const totalPnt = hints.reduce((s, h) => s + (Number(h.pnt) || 0), 0);
    return { dup, dupIdx, dupTot, expandable, totalPnt };
  }, [hints]);

  const openCount = stats.expandable.filter((i) => open.has(i)).length;
  const allOpen = stats.expandable.length > 0 && openCount === stats.expandable.length;

  /* 内容区引用：全部展开 / 全部收起后回到顶部。
     否则学生在列表中间点"全部展开"，新展开的内容全在视野外，看着还是"没变化"。 */
  const bodyRef = useRef<HTMLDivElement>(null);

  const toggle = (i: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });

  const toggleAll = () => {
    setOpen(allOpen ? new Set() : new Set(stats.expandable));
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  };

  const close = () => {
    void hintHide().catch(() => {});
  };

  const title = q ? `${q.kind || ""} 第 ${q.id} 题`.trim() : "操作提示";
  const pct = stats.expandable.length
    ? Math.round((openCount / stats.expandable.length) * 100)
    : 0;

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-card">
      {/* 3px 学科色条：压在圆角上，学生一眼确认「这是这道题」 */}
      <div className="h-[3px] w-full shrink-0" style={{ background: color.main }} />

      {/* 标题条：拖动区（data-tauri-drag-region） */}
      <div
        data-tauri-drag-region
        className="flex h-9 shrink-0 items-center gap-2 border-b border-line px-3"
        style={{
          background: "linear-gradient(to bottom, var(--color-card), var(--color-card-alt))",
        }}
      >
        <BulbIcon className="h-4 w-4 shrink-0" />
        <span
          data-tauri-drag-region
          className="shrink-0 whitespace-nowrap text-[13px] font-semibold text-ink"
        >
          操作提示
        </span>
        <span className="shrink-0 rounded border border-brand/30 bg-brand-soft px-1 py-px text-[10px] font-medium leading-4 text-brand-dark">
          Beta
        </span>
        {/* min-w-0 是 truncate 在 flex 里生效的前提：少了它，题名不收缩，
            把右侧的「全部展开」和 ✕ 顶出窗外（窄窗里就是"标题条溢出"）。 */}
        <span className="tnum min-w-0 flex-1 truncate text-[11px] text-ink-faint">{title}</span>
        <button
          type="button"
          onClick={toggleAll}
          className="h-7 shrink-0 rounded-[8px] px-2 text-[12px] text-ink-sub hover:bg-card-alt"
        >
          {allOpen ? "全部收起" : "全部展开"}
        </button>
        <button
          type="button"
          onClick={close}
          title="关闭提示"
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] p-0 text-[13px] leading-none text-ink-sub hover:bg-card-alt"
        >
          ✕
        </button>
      </div>

      {/* 概况条：替代 7.0.6 顶部那段「先自己想一步…」，信息量更大、更省地方 */}
      {q && hints.length > 0 ? (
        <div className="flex h-[34px] shrink-0 items-center gap-2 border-b border-line bg-card px-3">
          <span
            className="tnum shrink-0 text-[11px] text-ink-sub"
            title="按本题评分点合计；判分按比例折算，与题面声明的总分可能不完全一致"
          >
            {hints.length} 个评分点 · 共 <b className="text-ink">{stats.totalPnt}</b> 分
          </span>
          <span className="flex-1" />
          <span className="tnum shrink-0 text-[10.5px] text-ink-faint">
            已展开 {openCount}/{stats.expandable.length}
          </span>
          <span className="h-1 w-14 shrink-0 overflow-hidden rounded-full bg-line">
            <span
              className="block h-full rounded-full transition-all"
              style={{ width: `${pct}%`, background: color.main }}
            />
          </span>
        </div>
      ) : null}

      <div
        ref={bodyRef}
        className="thin-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-2.5"
      >
        {!q || hints.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 px-4 py-8 text-center">
            <BulbIcon className="h-7 w-7 text-ink-faint" />
            <div className="text-[13px] font-semibold leading-6 text-ink-sub">
              {!q ? "还没选题目" : q.note ? "本题暂时看不了提示" : "本题没有可展开的路径"}
            </div>
            <div className="text-[12px] leading-6 text-ink-faint">
              {/* 三支文案：没选题 / 选了题但还不能看 / 本题确实没有提示 */}
              {!q
                ? "在主窗口点一道题，它的评分点路径会出现在这里。"
                : q.note
                  ? q.note
                  : "题库里这道题还没写提示，不影响作答和判分。"}
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {hints.map((h, i) => (
              <HintRow
                key={i}
                index={i}
                total={hints.length}
                dup={stats.dup[i]}
                dupIndex={stats.dupIdx[i]}
                dupTotal={stats.dupTot[i]}
                hint={h}
                open={open.has(i)}
                color={color}
                onToggle={() => toggle(i)}
              />
            ))}
          </div>
        )}
      </div>

      {q && hints.length > 0 ? (
        <div className="shrink-0 border-t border-line bg-card-alt px-3 py-1.5 text-[10.5px] leading-5 text-ink-faint">
          只给「在哪里设置」，颜色、字符、磅值、字号以题目要求为准。
        </div>
      ) : null}
    </div>
  );
}

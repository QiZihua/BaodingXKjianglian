import { useEffect, useMemo, useState } from "react";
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
   提示只说明"在哪里设置"，具体取值（对齐方式、字符/磅值、颜色字号）以题面为准。 */

const POLL_MS = 250;

/* 设计稿评审 / 浏览器自检钩子：?hint=1&demo=1 时用这份示例卡渲染。
   Tauri 壳开的提示窗 URL 不带参数，所以真实链路永远走不到这里；
   加它的理由与 App.tsx 的 ?egg=mock、?report=mock 一样 —— 改版式时要能在
   浏览器里直接看提示卡长什么样，不必每次装包到机房里点一遍。 */
const DEMO_Q: HintQuestion = {
  id: 502004,
  kind: "Excel",
  title: "Excel 第 502004 题",
  type: "excel",
  hints: [
    { target: "1月销量列填充红色", pnt: 2, path_hint: "选中 C3:C10 → 开始选项卡 → 填充颜色 → 红色" },
    { target: "总计列用 SUM 求和", pnt: 4, path_hint: "选中 F2 → 输入 =SUM(C2:E2) → 回车 → 拖填充柄到 F10" },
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
      width={14}
      height={14}
      className={className ?? "h-3.5 w-3.5"}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      style={{ transform: open ? "rotate(90deg)" : undefined }}
    >
      <path d="m9 6 6 6-6 6" />
    </svg>
  );
}

/** 一条提示条目 */
function HintRow({
  index,
  hint,
  open,
  color,
  onToggle,
}: {
  index: number;
  hint: HintItem;
  open: boolean;
  color: { main: string; soft: string };
  onToggle: () => void;
}) {
  const nodes = useMemo(
    () =>
      String(hint.path_hint || "")
        .split("→")
        .map((n) => n.trim())
        .filter(Boolean),
    [hint.path_hint],
  );

  return (
    <div
      className={
        "overflow-hidden rounded-[8px] border border-line bg-card-alt " +
        (open ? "border-brand/40" : "")
      }
    >
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center gap-2.5 p-2.5 text-left"
        aria-expanded={open}
      >
        <span
          className="tnum grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold"
          style={{ background: color.soft, color: color.main }}
        >
          {index + 1}
        </span>
        <span className="min-w-0 flex-1 text-[13px] font-semibold leading-[1.45] text-ink">
          {hint.target || "操作提示"}
        </span>
        {Number(hint.pnt) > 0 ? (
          <span className="tnum shrink-0 text-[12px] text-ink-faint">
            {hint.pnt} 分
          </span>
        ) : null}
        <ChevIcon open={open} className="h-3.5 w-3.5 shrink-0 text-ink-faint" />
      </button>
      {open ? (
        <div className="px-2.5 pb-2.5 pl-[42px]">
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line pt-2.5">
            {nodes.map((n, j) => (
              <span key={j} className="flex items-center gap-1.5">
                {j > 0 ? <span className="text-[12px] text-ink-faint">→</span> : null}
                <span className="rounded-[4px] border border-line bg-card px-1.5 py-0.5 text-[12px] text-ink-sub">
                  {n}
                </span>
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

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

  /* 换题 → 折叠状态重置 */
  useEffect(() => {
    setOpen(new Set());
  }, [q?.id]);

  const hints = q?.hints ?? [];
  const color = subjColor(q?.type || "word");
  const allOpen = hints.length > 0 && open.size === hints.length;

  const toggle = (i: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });

  const toggleAll = () =>
    setOpen(allOpen ? new Set() : new Set(hints.map((_, i) => i)));

  const close = () => {
    void hintHide().catch(() => {});
  };

  const title = q ? `${q.kind || ""} 第 ${q.id} 题`.trim() : "操作提示";

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-card">
      {/* 标题条：拖动区（data-tauri-drag-region） */}
      <div
        data-tauri-drag-region
        className="flex h-9 shrink-0 items-center gap-2 border-b border-line bg-card-alt px-3"
      >
        <BulbIcon className="h-4 w-4 shrink-0" />
        <span data-tauri-drag-region className="truncate text-[13px] font-semibold text-ink">
          操作提示
        </span>
        <span className="shrink-0 rounded border border-brand/30 bg-brand-soft px-1 py-px text-[10px] font-medium leading-4 text-brand-dark">
          Beta
        </span>
        <span className="tnum truncate text-[11px] text-ink-faint">{title}</span>
        <button
          type="button"
          onClick={toggleAll}
          className="ml-auto h-7 shrink-0 rounded-[8px] px-2 text-[12px] text-ink-sub hover:bg-card-alt"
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

      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-3 py-2.5">
        {!q || hints.length === 0 ? (
          <div className="px-2 py-8 text-center text-[13px] leading-6 text-ink-faint">
            {/* 三支文案：没选题 / 选了题但还不能看 / 本题确实没有提示 */}
            {!q
              ? "在主窗口选一道题，操作提示会显示在这里"
              : q.note
                ? q.note
                : "本题没有可展开的路径提示"}
          </div>
        ) : (
          <>
            <div className="mb-3 flex items-start gap-2 rounded-[8px] border border-line border-l-[3px] border-l-brand bg-card-alt px-3 py-2 text-[12px] leading-6 text-ink-sub">
              <BulbIcon className="mt-1 h-4 w-4 shrink-0 text-brand" />
              <span>
                先自己想一步，卡住了再展开对应路径；
                <b className="text-ink">具体取值以题目要求为准</b>。
              </span>
            </div>
            <div className="flex flex-col gap-2">
              {hints.map((h, i) => (
                <HintRow
                  key={i}
                  index={i}
                  hint={h}
                  open={open.has(i)}
                  color={color}
                  onToggle={() => toggle(i)}
                />
              ))}
            </div>
          </>
        )}
      </div>

      {q && hints.length > 0 ? (
        <div className="shrink-0 border-t border-line bg-card-alt px-3 py-2 text-[11px] leading-5 text-ink-faint">
          提示只说明在哪里设置，具体的对齐方式、缩进字符、磅值、颜色字号等，以题目要求为准。
        </div>
      ) : null}
    </div>
  );
}

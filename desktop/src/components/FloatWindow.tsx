import { useEffect, useState } from "react";
import {
  invoke,
  hintMarkUsed,
  hintShow,
  type FloatQuestion,
} from "@/lib/tauri";

/* 题面浮窗（3.x src/practice/floatwin.py 的 4.0 版）。

   为什么需要它：打开素材做题时 Office 会盖住主界面，学生看不到题面，
   于是把题面单独浮到屏幕上置顶，边看边做。

   4.0 的实现差别：3.x 是一个 Qt 顶层窗口；4.0 是**壳开的第二个原生窗口**
   （置顶、不占任务栏、可拖动），内容仍然是同一段题面文字。

   数据怎么过来：主窗口把当前题面交给壳（float_set），壳再 eval 推进来。
   这里用 250ms 轮询读全局变量——比引事件总线省事，也不依赖额外依赖。

   提示入口（规则2）：浮窗上的「提示」按钮先弹确认；确认后本题记 usedHint，
   用过提示不触发彩蛋、不得星。提示卡内容由主窗口经 hint_set 预置到壳状态，
   浮窗只负责拉起提示窗，不自带第二份数据。 */

function BulbIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className ?? "h-3.5 w-3.5"}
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

export default function FloatWindow() {
  const [q, setQ] = useState<FloatQuestion | null>(
    typeof window !== "undefined" ? (window.__XK_FLOAT_Q__ ?? null) : null,
  );
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const t = window.setInterval(() => {
      const cur = window.__XK_FLOAT_Q__ ?? null;
      setQ((old) => {
        const a = old ? JSON.stringify(old) : "";
        const b = cur ? JSON.stringify(cur) : "";
        return a === b ? old : cur;
      });
    }, 250);
    return () => window.clearInterval(t);
  }, []);

  const close = () => {
    invoke("float_hide").catch(() => {});
  };

  /* 本题是否有可点的提示入口：操作题且有提示点 */
  const hasHint = !!q && Array.isArray(q.hints) && q.hints.length > 0;
  const hintLocked = !!q?.hintLocked;

  /* 确认「仍然查看提示」：记 usedHint，再拉起提示窗（壳状态已由主窗口预置） */
  const confirmUseHint = async () => {
    if (!q || busy) return;
    setBusy(true);
    try {
      await hintMarkUsed(q.id);
      await hintShow();
      setConfirmOpen(false);
    } catch {
      /* 拉起失败不打断做题，学生可回主窗口再点 */
    } finally {
      setBusy(false);
    }
  };

  const title = q
    ? `${q.kind || ""} 第 ${q.id} 题`.trim()
    : "题面";

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-card">
      {/* 标题条：3.x 是可拖动的蓝条，这里同样是拖动区（data-tauri-drag-region） */}
      <div
        data-tauri-drag-region
        className="flex h-9 shrink-0 items-center gap-2 bg-brand px-3 text-[13px] font-semibold text-white"
      >
        <span data-tauri-drag-region className="truncate">
          {title}
        </span>
        {hasHint ? (
          <button
            type="button"
            disabled={hintLocked || busy}
            onClick={() => setConfirmOpen(true)}
            title={hintLocked ? "本题已满分或尚未作答，暂不需要提示" : "卡住时查看操作路径提示"}
            className="ml-1 inline-flex h-7 shrink-0 items-center gap-1 rounded-[8px] px-2 text-[12px] font-medium text-white/90 hover:bg-card/20 disabled:opacity-50"
          >
            <BulbIcon />
            {q?.usedHint ? "已查看提示" : "提示"}
          </button>
        ) : null}
        <button type="button"
          onClick={close}
          title="关闭题面浮窗"
          className="ml-auto flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] p-0 text-[13px] leading-none text-white/85 hover:bg-card/20"
        >
          ✕
        </button>
      </div>

      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-3 py-2">
        {q && q.stem ? (
          <div className="whitespace-pre-wrap text-[13px] leading-6 text-ink">
            {q.stem}
          </div>
        ) : (
          <div className="text-[13px] leading-6 text-ink-faint">
            {q ? "（本题未提供题面文字）" : "在主窗口选一道题，题面会显示在这里"}
          </div>
        )}
      </div>

      {/* 提示确认框（规则2）：用过提示不触发彩蛋、不得星 */}
      {confirmOpen ? (
        <div className="absolute inset-0 z-20 flex items-center justify-center bg-scrim/60 p-4">
          <div className="anim-pop-in w-full max-w-[320px] rounded-[12px] border border-line bg-card p-4 shadow-pop">
            <div className="text-[15px] font-semibold text-ink">查看操作提示</div>
            <div className="mt-2 whitespace-pre-wrap text-[13px] leading-6 text-ink-sub">
              使用提示后本题不触发彩蛋，不可得星，要不要再想想？
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="h-8 rounded-[8px] px-3 text-[12px] text-ink-sub hover:bg-card-alt"
              >
                再想想
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void confirmUseHint()}
                className="h-8 rounded-[8px] bg-brand px-3 text-[12px] font-medium text-white hover:bg-brand-dark disabled:opacity-50"
              >
                {busy ? "处理中…" : "仍然查看提示"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

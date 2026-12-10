import { useEffect, useState } from "react";
import { invoke, type FloatQuestion } from "@/lib/tauri";

/* 题面浮窗（3.x src/practice/floatwin.py 的 4.0 版）。

   为什么需要它：打开素材做题时 Office 会盖住主界面，学生看不到题面，
   于是把题面单独浮到屏幕上置顶，边看边做。

   4.0 的实现差别：3.x 是一个 Qt 顶层窗口；4.0 是**壳开的第二个原生窗口**
   （置顶、不占任务栏、可拖动），内容仍然是同一段题面文字。

   数据怎么过来：主窗口把当前题面交给壳（float_set），壳再 eval 推进来。
   这里用 250ms 轮询读全局变量——比引事件总线省事，也不依赖额外依赖。 */

export default function FloatWindow() {
  const [q, setQ] = useState<FloatQuestion | null>(
    typeof window !== "undefined" ? (window.__XK_FLOAT_Q__ ?? null) : null,
  );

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
    </div>
  );
}

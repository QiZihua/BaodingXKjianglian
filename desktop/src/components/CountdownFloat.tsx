/* 下发计时浮窗（5.2.1 前端改造）
 *
 * 把原来贴在题面卡顶部的那一行 bar 倒计时，改成**置顶悬浮、可自由拖动**的小浮窗：
 *   · 位置记忆：拖动松手写 localStorage，下次启动 / 下一轮下发沿用；
 *   · 三态：倒计时中（蓝）/ 即将结束 ≤60s（红 + 呼吸）/ 时间截止（红底 + 5s 后自动关闭）；
 *   · 时钟权威仍是内核给的 deadline + serverNow（复用 Countdown 的 useRemain，
 *     不按两端各自数秒，避免机房时钟不准 / 后台标签节流导致两边差几秒）。
 *
 * 为什么不做成 fixed 之外的方案：机房学生机可能把任务栏设在屏幕上方，
 * fixed 贴视口反而被遮；可拖动 + 位置记忆让不同分辨率的机器都能摆到顺手的位置。
 */
import { useEffect, useRef, useState } from "react";
import { useRemain, fmtClock } from "@/components/Countdown";
import { ClockIcon } from "@/components/icons";
import { cn } from "@/lib/cn";

const POS_KEY = "xk-countdown-pos";
const EDGE = 12; // 距视口边缘的最小安全距离

type Pos = { left: number; top: number };

/** 默认位置：右上角（顶栏 56px 之下、右侧留 16px），不遮题面左侧题干 */
function defaultPos(el: HTMLDivElement | null): Pos {
  const w = el?.offsetWidth || 210;
  return { left: Math.max(EDGE, window.innerWidth - w - 16), top: 66 };
}

function GripGlyph({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className ?? "h-3.5 w-3.5"} fill="currentColor" aria-hidden>
      <circle cx="5.5" cy="4" r="1.1" />
      <circle cx="10.5" cy="4" r="1.1" />
      <circle cx="5.5" cy="8" r="1.1" />
      <circle cx="10.5" cy="8" r="1.1" />
      <circle cx="5.5" cy="12" r="1.1" />
      <circle cx="10.5" cy="12" r="1.1" />
    </svg>
  );
}

export default function CountdownFloat({
  deadline,
  serverNow,
  total = 0,
  onExpire,
}: {
  /** 截止的绝对 Unix 秒（内核唯一权威） */
  deadline: number;
  /** 同一响应里的服务器当前时间，用于校准本机时钟偏移 */
  serverNow: number;
  /** 本轮总时长（秒），只用于进度条比例；0 = 不画条 */
  total?: number;
  /** 到点回调（只触发一次） */
  onExpire?: () => void;
}) {
  const remain = useRemain(deadline, serverNow);
  const expired = deadline > 0 && remain <= 0;
  const hot = deadline > 0 && !expired && remain <= 60;

  const elRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<Pos | null>(null);
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{ dx: number; dy: number } | null>(null);
  const [closed, setClosed] = useState(false);

  /* 初始化位置：优先记忆，其次默认右上角 */
  useEffect(() => {
    try {
      const raw = localStorage.getItem(POS_KEY);
      if (raw) {
        const p = JSON.parse(raw) as Pos;
        if (typeof p.left === "number" && typeof p.top === "number") {
          setPos(p);
          return;
        }
      }
    } catch {
      /* 读不到就用默认 */
    }
    setPos(defaultPos(elRef.current));
  }, []);

  /* 窗口尺寸变化：把浮窗拉回视口内（避免拖出后改分辨率再也够不着） */
  useEffect(() => {
    const onResize = () => {
      setPos((p) => {
        if (!p) return p;
        const w = elRef.current?.offsetWidth || 210;
        const h = elRef.current?.offsetHeight || 44;
        return {
          left: Math.max(EDGE, Math.min(window.innerWidth - w - EDGE, p.left)),
          top: Math.max(EDGE, Math.min(window.innerHeight - h - EDGE, p.top)),
        };
      });
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  /* 到点：触发一次回调 + 5 秒后自动关闭 */
  const fired = useRef(0);
  useEffect(() => {
    if (!expired) {
      setClosed(false);
      return;
    }
    if (fired.current !== deadline) {
      fired.current = deadline;
      onExpire?.();
    }
    const t = window.setTimeout(() => setClosed(true), 5000);
    return () => window.clearTimeout(t);
  }, [expired, deadline, onExpire]);

  if (!deadline || closed) return null;

  const startDrag = (e: React.PointerEvent) => {
    if (e.button !== 0 || !pos) return;
    dragRef.current = { dx: e.clientX - pos.left, dy: e.clientY - pos.top };
    setDragging(true);
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const moveDrag = (e: React.PointerEvent) => {
    if (!dragging || !dragRef.current) return;
    const w = elRef.current?.offsetWidth || 210;
    const h = elRef.current?.offsetHeight || 44;
    setPos({
      left: Math.max(EDGE, Math.min(window.innerWidth - w - EDGE, e.clientX - dragRef.current.dx)),
      top: Math.max(EDGE, Math.min(window.innerHeight - h - EDGE, e.clientY - dragRef.current.dy)),
    });
  };
  const endDrag = (e: React.PointerEvent) => {
    if (!dragging) return;
    setDragging(false);
    dragRef.current = null;
    (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId);
    setPos((p) => {
      if (p) {
        try {
          localStorage.setItem(POS_KEY, JSON.stringify(p));
        } catch {
          /* 存不了就只在本次会话生效 */
        }
      }
      return p;
    });
  };

  const clock = fmtClock(remain);
  const ratio = total > 0 ? Math.max(0, Math.min(1, remain / total)) : 0;

  return (
    <div
      ref={elRef}
      onPointerDown={startDrag}
      onPointerMove={moveDrag}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      style={{ left: pos?.left ?? 0, top: pos?.top ?? 0, opacity: pos ? 1 : 0 }}
      className={cn(
        "fixed z-[var(--z-sticky)] flex select-none items-center gap-2.5 rounded-[12px] border border-line bg-card py-2 pl-3 pr-2.5",
        "touch-none",
        dragging
          ? "cursor-grabbing shadow-[0_2px_6px_rgba(27,34,51,.10),0_18px_44px_rgba(27,34,51,.22)]"
          : "cursor-grab shadow-[0_1px_2px_rgba(27,34,51,.06),0_10px_28px_rgba(27,34,51,.14)]",
        hot && !expired && "animate-[xk-cd-breathe_2s_ease-in-out_infinite] border-danger/35",
        expired && "border-danger/45 bg-danger-soft",
      )}
    >
      <span
        className={cn(
          "grid h-[26px] w-[26px] shrink-0 place-items-center rounded-[8px]",
          expired || hot ? "bg-danger/12 text-danger" : "bg-brand-soft text-brand-dark",
        )}
      >
        <ClockIcon className="h-[15px] w-[15px]" />
      </span>

      {expired ? (
        <span className="flex items-baseline gap-1 whitespace-nowrap">
          <span className="text-[15px] font-semibold leading-none text-danger">时间截止</span>
          <span className="text-[11px] leading-none text-danger/80">· 可继续作答</span>
        </span>
      ) : (
        <>
          <span
            className={cn(
              "tnum shrink-0 text-[20px] font-semibold leading-none tracking-[-0.4px]",
              hot ? "text-danger" : "text-ink",
            )}
            role={expired ? "status" : undefined}
            aria-live={expired ? "polite" : "off"}
            aria-label={`剩余 ${clock}`}
          >
            {clock}
          </span>
          {total > 0 ? (
            <span className="h-[5px] w-16 shrink-0 overflow-hidden rounded-full bg-viz-0">
              <i
                className={cn(
                  "block h-full rounded-full transition-[width] duration-300",
                  hot ? "bg-danger" : "bg-brand",
                )}
                style={{ width: `${Math.max(2, Math.round(ratio * 100))}%` }}
              />
            </span>
          ) : null}
        </>
      )}

      <span className="ml-0.5 shrink-0 text-line-strong" title="按住拖动">
        <GripGlyph />
      </span>
    </div>
  );
}

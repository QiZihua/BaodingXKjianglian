/* 下发计时（5.1.1）
 *
 * ★ 为什么不是"两端各自数 duration"：机房机器时钟本来就不准（有人还没对时），
 *   浏览器后台标签还会节流定时器，两端各自递减一分钟就能差出好几秒。
 *   所以内核只广播一个**截止时间戳** deadline_ts，两端各自算一次
 *   offset = 服务器时间 − 本机时间，之后每次都用「deadline − (本机 now + offset)」。
 *
 * ★ 250ms 的 tick 只困在本组件里：父组件只传 deadline/serverNow，
 *   否则顶栏每 250ms 重渲染一次，学生页几百张卡片会一起跟着抖。
 *
 * ★ 读屏：aria-live 必须关掉（每 250ms 播报会把人逼疯），只在"时间到"用
 *   role="status" 播报一次。reduced-motion 由 tokens.css 的全局通配符兜住。
 */
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/cn";

export type CountdownShape = "pill" | "bar";

/** 秒 → 显示串：超过 1 小时给 h:mm:ss，否则 mm:ss */
export function fmtClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = s % 60;
  const p = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${p(m)}:${p(ss)}` : `${p(m)}:${p(ss)}`;
}

/** 剩余秒数钩子：只吃 deadline + 服务器时间，内部维护时钟偏移 */
export function useRemain(deadline: number, serverNow: number): number {
  const offset = useRef(0);
  const [now, setNow] = useState(() => Date.now());

  // serverNow 每次变化（下发 / 延长 / 重连）都重新校准一次偏移
  useEffect(() => {
    if (!deadline || !serverNow) return;
    offset.current = serverNow * 1000 - Date.now();
  }, [deadline, serverNow]);

  useEffect(() => {
    if (!deadline) return;
    let timer: number | undefined;
    const step = () => {
      setNow(Date.now());
      // 后台标签降频到 1 秒：反正回来会立刻按绝对值重算，不会丢时间
      const hidden = typeof document !== "undefined" && document.hidden;
      timer = window.setTimeout(step, hidden ? 1000 : 250);
    };
    step();
    return () => {
      if (timer) window.clearTimeout(timer);
    };
  }, [deadline]);

  if (!deadline) return 0;
  return Math.max(0, deadline * 1000 - (now + offset.current)) / 1000;
}

export default function Countdown({
  deadline,
  serverNow,
  total = 0,
  shape = "pill",
  onExpire,
  className,
}: {
  /** 截止的绝对 Unix 秒（内核给，唯一权威） */
  deadline: number;
  /** 同一响应里的服务器当前时间，用来算时钟偏移 */
  serverNow: number;
  /** 本轮总时长（秒），只用于进度条比例；0 = 不画条 */
  total?: number;
  shape?: CountdownShape;
  /** 到点回调（只触发一次）；不传就只显示"时间到" */
  onExpire?: () => void;
  className?: string;
}) {
  const remain = useRemain(deadline, serverNow);
  const expired = deadline > 0 && remain <= 0;
  const hot = deadline > 0 && !expired && remain <= 60;
  /* ★ 只按 deadline 记"这一次已触发过"。
     不能按 serverNow 重置 —— 学生端每 2.5 秒轮询都会带回新的 server_now，
     那样每轮都会把"已触发"清掉，到点后 toast 会每 2.5 秒弹一次。 */
  const firedFor = useRef(0);
  useEffect(() => {
    if (!expired || firedFor.current === deadline) return;
    firedFor.current = deadline;
    onExpire?.();
  }, [expired, deadline, onExpire]);

  if (!deadline) return null;

  const clock = fmtClock(remain);
  const ratio = total > 0 ? Math.max(0, Math.min(1, remain / total)) : 0;

  if (shape === "bar") {
    /* 学生端一行式：剩余 + 数字 + 短进度条 + 一句口径说明。
       不做成整宽大卡 —— 它只是辅助信息，不该比题面还抢眼。 */
    return (
      <div className={cn("flex items-center gap-3", className)}>
        <span className="shrink-0 text-[11px] text-ink-faint">
          {expired ? "时间到" : "剩余"}
        </span>
        <span
          className={cn(
            "tnum shrink-0 text-[20px] font-semibold leading-none tracking-[-0.4px]",
            expired || hot ? "text-danger" : "text-ink",
          )}
          /* 到点这一刻给读屏播报一次；平时 aria-live=off 不打扰 */
          role={expired ? "status" : undefined}
          aria-live={expired ? "polite" : "off"}
          aria-label={`剩余 ${clock}`}
        >
          {clock}
        </span>
        {total > 0 ? (
          <span className="h-[6px] w-[150px] shrink-0 overflow-hidden rounded-full bg-card-alt">
            <i
              className={cn(
                "block h-full rounded-full transition-[width] duration-300",
                expired || hot ? "bg-danger" : "bg-brand",
              )}
              style={{ width: `${Math.max(2, Math.round(ratio * 100))}%` }}
            />
          </span>
        ) : null}
        <span className="ml-auto shrink-0 text-[10.5px] text-ink-faint">
          {expired ? "计时已停止，可以继续做完再提交" : "到点只提醒，不自动收卷"}
        </span>
      </div>
    );
  }

  return (
    <span
      className={cn(
        "tnum inline-flex items-center gap-1 text-[12px] font-semibold tabular-nums",
        expired ? "text-danger" : hot ? "text-danger" : "text-brand-dark",
        className,
      )}
      title={
        expired
          ? "本轮计时已结束"
          : `本轮剩余 ${clock}${total > 0 ? `（共 ${fmtClock(total)}）` : ""}`
      }
      role={expired ? "status" : undefined}
      aria-live={expired ? "polite" : "off"}
    >
      {/* 定宽：10:00 → 9:59 时不会把顶栏其它元素挤来挤去 */}
      <span style={{ minWidth: "5ch", textAlign: "right" }}>{clock}</span>
      {expired ? <span className="text-[10px] font-normal">时间到</span> : null}
    </span>
  );
}

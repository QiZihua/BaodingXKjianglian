/* 统一空状态（5.0.3）
 *
 * 改之前全站有三种写法：一句「还没有成绩」居中、一句「读不到数据」、一句
 * 「暂无数据」—— 措辞不同、留白不同、有的有按钮有的没有。老师分不清
 * "是我没操作"还是"系统坏了"。
 *
 * 这个组件把空态固定成四件套：**图标 + 一句结论 + 一句怎么办 + 一个动作**。
 * 四件里动作与"怎么办"可以省略，图标与结论必须有。
 */

import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/** 空态插图：一张纸 + 一个省略号，中性、不喧哗（不用 emoji / 位图） */
function EmptyArt({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 48 40"
      className={className ?? "h-10 w-12"}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <rect x="6" y="5" width="36" height="30" rx="3" opacity=".55" />
      <path d="M12 13h24M12 19h16" opacity=".35" />
      <circle cx="31" cy="27" r="1.1" fill="currentColor" stroke="none" />
      <circle cx="35" cy="27" r="1.1" fill="currentColor" stroke="none" />
      <circle cx="39" cy="27" r="1.1" fill="currentColor" stroke="none" />
    </svg>
  );
}

export default function Empty({
  title,
  hint,
  action,
  tone = "muted",
  className,
  compact = false,
}: {
  /** 一句结论：为什么这里是空的 */
  title: string;
  /** 一句怎么办（可以是纯文字，也可以放个小提示） */
  hint?: ReactNode;
  /** 一个动作：按钮或链接 */
  action?: ReactNode;
  tone?: "muted" | "warn" | "danger";
  className?: string;
  compact?: boolean;
}) {
  const color =
    tone === "danger"
      ? "text-danger/70"
      : tone === "warn"
        ? "text-warn/70"
        : "text-ink-faint/70";
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center gap-2 text-center",
        compact ? "py-6" : "py-10",
        className,
      )}
    >
      <EmptyArt className={cn("h-10 w-12", color)} />
      <div className="text-[13px] font-medium text-ink-sub">{title}</div>
      {hint ? (
        <div className="max-w-[360px] text-[12px] leading-5 text-ink-faint">
          {hint}
        </div>
      ) : null}
      {action ? <div className="mt-1">{action}</div> : null}
    </div>
  );
}

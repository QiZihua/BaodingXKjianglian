/* ------------------------------------------------------------------
   两端统一反馈 / 浮层组件层（2026-11-12 交互规范）

   六类选型：
     Tooltip    临时说明（悬停，不可交互）
     Toast      操作成功 / 可撤销反馈（可点，4~6 秒，同屏一条）
     Alert      常驻重要提醒
     Modal      仅不可逆重大操作（见 components/Modal.tsx，点蒙层不关）
     Popconfirm 就近轻量确认
     Drawer     列表边看边编辑 / 详情回看
     长表单多步骤 → 独立页面（本文件不提供）

   规则：禁止点蒙层关闭弹窗；表单草稿自动保存；可撤销操作给撤销按钮；
        确认按钮写具体动作；操作结果不用 Modal。
   ------------------------------------------------------------------ */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/cn";
import { useFocusTrap } from "@/components/ui/focusTrap";

/* ============================================================ Toast */

type Tone = "ok" | "info" | "warn" | "danger";

export type ToastAction = {
  label: string;
  onClick: () => void;
  /** 显眼版：给「查看明细」这类主动作更大的点击区（2026-11-13） */
  big?: boolean;
};

export type ToastOptions = {
  message: string;
  tone?: Tone;
  /** 补充细节（悬停/副行）；长文案走 Toast 的 title 也能看到 */
  detail?: string;
  action?: ToastAction;
  duration?: number;
};

type ToastItem = ToastOptions & { id: number };

type ToastApi = {
  /** 推一条提示；同屏只保留最新一条 */
  push: (opts: ToastOptions | string) => void;
  /** 便捷：带「撤销」按钮的成功提示 */
  undo: (message: string, onUndo: () => void, duration?: number) => void;
  dismiss: () => void;
};

const ToastCtx = createContext<ToastApi | null>(null);

const toneStyle: Record<Tone, string> = {
  ok: "border-ok/40 text-ok",
  info: "border-white/20 text-white",
  warn: "border-warn/50 text-warn",
  danger: "border-danger/50 text-danger",
};

/** 轻反馈统一（5.8.9）：tone 决定图标与时长的同一套口径，与 PetToast 对齐 */
const TOAST_MARK: Record<Tone, string> = {
  ok: "✓",
  info: "i",
  warn: "!",
  danger: "×",
};
const TOAST_DURATION: Record<Tone, number> = {
  ok: 2400,
  info: 3000,
  warn: 4000,
  danger: 5000,
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [item, setItem] = useState<ToastItem | null>(null);
  const seq = useRef(0);
  const timer = useRef<number | null>(null);

  const dismiss = useCallback(() => {
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = null;
    setItem(null);
  }, []);

  const push = useCallback(
    (opts: ToastOptions | string) => {
      const o: ToastOptions =
        typeof opts === "string" ? { message: opts } : opts;
      if (timer.current) window.clearTimeout(timer.current);
      seq.current += 1;
      setItem({ ...o, id: seq.current });
      timer.current = window.setTimeout(
        () => setItem(null),
        o.duration ?? TOAST_DURATION[o.tone ?? "info"],
      );
    },
    [],
  );

  const undo = useCallback(
    (message: string, onUndo: () => void, duration = 6000) => {
      push({ message, tone: "ok", action: { label: "撤销", onClick: onUndo }, duration });
    },
    [push],
  );

  const api = useMemo<ToastApi>(
    () => ({ push, undo, dismiss }),
    [push, undo, dismiss],
  );

  useEffect(() => () => {
    if (timer.current) window.clearTimeout(timer.current);
  }, []);

  return (
    <ToastCtx.Provider value={api}>
      {children}
      {item ? (
        <div
          key={item.id}
          role="status"
          aria-live="polite"
          className="anim-fade-in fixed bottom-4 left-1/2 z-[var(--z-toast)] flex max-w-[min(92vw,560px)] -translate-x-1/2 items-center gap-3 rounded-[10px] bg-overlay/95 px-3.5 py-2.5 text-[13px] text-white shadow-[0_10px_28px_rgba(27,34,51,.28)]"
        >
          <span
            aria-hidden
            className={cn(
              "grid h-5 w-5 shrink-0 place-items-center rounded-full border text-[11px] font-bold leading-none",
              toneStyle[item.tone ?? "info"],
            )}
          >
            {TOAST_MARK[item.tone ?? "info"]}
          </span>
          <span className="min-w-0 truncate" title={item.detail || item.message}>
            {item.message}
          </span>
          {item.detail ? (
            <span className="hidden shrink-0 text-[11px] text-white/60 sm:inline">
              {item.detail}
            </span>
          ) : null}
          {item.action ? (
            <button
              type="button"
              className={cn(
                "shrink-0 rounded-[8px] border font-medium text-white transition-colors dur-fast",
                item.action.big
                  ? "border-white/70 bg-white/20 px-3.5 py-1.5 text-[13px] hover:bg-white/30"
                  : "-my-2 min-h-7 border-white/35 px-2.5 py-0.5 text-[12px] hover:bg-white/15",
              )}
              onClick={() => {
                item.action?.onClick();
                dismiss();
              }}
            >
              {item.action.label}
            </button>
          ) : null}
          <button
            type="button"
            aria-label="关闭提示"
            /* ★ 审计 P3：机房鼠标精度差，关闭热区从文字高度扩到 ≥28px */
            className="-my-2 flex h-7 min-w-7 shrink-0 items-center justify-center rounded-[8px] px-1 text-white/60 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40"
            onClick={dismiss}
          >
            ✕
          </button>
        </div>
      ) : null}
    </ToastCtx.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastCtx);
  // Provider 未挂载时（设计稿画廊 / 独立浮窗）静默降级，不抛错
  return ctx ?? { push: () => {}, undo: () => {}, dismiss: () => {} };
}

/* ============================================================ Tooltip */

/** 临时说明：悬停出现，不可交互。替换原生 title 的统一样式。
 *
 * ★ 5.3.1 修复：气泡原先是 absolute 挂在触发元素里，学生卡片的
 *   `overflow-hidden` 会把超出卡片的那截黑框裁掉。现在改成 portal 到 body，
 *   按触发元素的 viewport 坐标定位，并在上下/左右不够时自动翻转与收边；
 *   触发元素的样式和布局零影响。 */
export function Tooltip({
  text,
  children,
  className,
  side = "top",
  align = "center",
}: {
  /** 5.1.0：允许 ReactNode —— 学生页图例收进 tooltip 时要用多行小圆点 */
  text: ReactNode;
  children: ReactNode;
  className?: string;
  /** 顶栏右侧的徽标必须向下弹，否则会顶出窗口上边缘 */
  side?: "top" | "bottom";
  /** 靠窗口右边的元素用 end，避免长文案横向溢出 */
  align?: "start" | "center" | "end";
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ x: 0, y: 0, ready: false });
  const anchor = useRef<HTMLSpanElement>(null);
  const tip = useRef<HTMLSpanElement>(null);

  const place = useCallback(() => {
    const a = anchor.current;
    const t = tip.current;
    if (!a || !t) return;
    const ar = a.getBoundingClientRect();
    const tr = t.getBoundingClientRect();
    const gap = 6;
    const edge = 8;

    let y = side === "bottom" ? ar.bottom + gap : ar.top - tr.height - gap;
    if (side === "top" && y < edge) y = ar.bottom + gap;
    if (side === "bottom" && y + tr.height > window.innerHeight - edge) {
      y = ar.top - tr.height - gap;
    }

    let x =
      align === "end"
        ? ar.right - tr.width
        : align === "start"
          ? ar.left
          : ar.left + ar.width / 2 - tr.width / 2;
    x = Math.max(edge, Math.min(x, window.innerWidth - tr.width - edge));
    y = Math.max(edge, Math.min(y, window.innerHeight - tr.height - edge));
    setPos({ x, y, ready: true });
  }, [side, align]);

  useLayoutEffect(() => {
    if (!open || !text) return;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, text, place]);

  if (!text) return <>{children}</>;
  return (
    <span
      ref={anchor}
      className={cn("group relative inline-flex", className)}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      {children}
      {open
        ? createPortal(
            <span
              ref={tip}
              className="pointer-events-none fixed z-[var(--z-tooltip)] block max-w-[min(320px,calc(100vw-24px))] whitespace-pre-line break-words rounded-[8px] bg-overlay px-2.5 py-1.5 text-left text-[12px] leading-5 text-white shadow-lg"
              style={{
                left: pos.x,
                top: pos.y,
                visibility: pos.ready ? "visible" : "hidden",
              }}
            >
              {text}
            </span>,
            document.body,
          )
        : null}
    </span>
  );
}

/* ============================================================ Alert */

/** 常驻重要提醒：连接异常、课堂锁定、未保存、下发进度等。 */
export function Alert({
  tone = "warn",
  title,
  children,
  action,
  className,
}: {
  tone?: Tone;
  title?: string;
  children: ReactNode;
  action?: ToastAction;
  className?: string;
}) {
  const style: Record<Tone, string> = {
    ok: "border-ok/30 bg-ok-soft text-ink",
    info: "border-brand/25 bg-brand-soft text-ink",
    warn: "border-warn/35 bg-warn-soft text-ink",
    danger: "border-danger/25 bg-danger-soft text-ink",
  };
  return (
    <div
      role="alert"
      className={cn(
        "flex items-start gap-2 rounded-[8px] border px-3 py-2 text-[12px] leading-5",
        style[tone],
        className,
      )}
    >
      <span aria-hidden className="shrink-0 font-semibold">
        {tone === "danger" ? "!" : tone === "ok" ? "✓" : "i"}
      </span>
      <div className="min-w-0 flex-1">
        {title ? <div className="font-medium">{title}</div> : null}
        <div className="text-ink-sub">{children}</div>
      </div>
      {action ? (
        <button
          type="button"
          className="shrink-0 rounded-[8px] border border-line bg-card px-2 py-0.5 text-[12px] hover:text-brand-dark"
          onClick={action.onClick}
        >
          {action.label}
        </button>
      ) : null}
    </div>
  );
}

/* ============================================================ Popconfirm */

/** 就近轻量确认：可逆操作的二次确认。点外部=取消（不是「关闭弹窗」）。
    不可逆删除请用 Modal。 */
export function Popconfirm({
  title,
  description,
  okText,
  cancelText = "取消",
  danger = false,
  disabled = false,
  okDisabled = false,
  okTitle,
  onConfirm,
  children,
  className,
}: {
  title: string;
  /** 5.8.9：可传节点 —— 兑换/扣分这类多行金额摘要也能放进就近确认 */
  description?: ReactNode;
  /** 必须写具体动作，例如「结束下发」而不是「确定」 */
  okText: string;
  cancelText?: string;
  danger?: boolean;
  /** 5.8.9：触发器不可用（如碎片不足）时不展开确认 */
  disabled?: boolean;
  /** 5.8.9：确认按钮禁用（差额不足等），与 okTitle 配合写明原因 */
  okDisabled?: boolean;
  okTitle?: string;
  onConfirm: () => void;
  children: ReactNode;
  /** 5.8.9：需要铺满父容器时传 w-full（如商品卡片里的「兑换」按钮） */
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  /* ★ 6.2.4 修复（设置·清理与备份：按课堂清理 / 名单外的人，点「清理选中项」后
       确认气泡从抽屉右边缘溢出、按钮被窗口裁掉点不到）：
     旧实现是 absolute left-0 挂在触发器里 —— 触发器贴着 496px 抽屉的右下角，
     气泡却向右伸出 232px，正好跑出窗口右缘；抽屉/弹窗里的固定定位祖先还会
     把它裁掉。现在改为 portal 到 body + fixed 定位，按视口四边收边：
       · 横向：先左对齐触发器，右边放不下就改成右对齐触发器，再夹进视口；
       · 纵向：下方放得下就往下弹，否则往上弹，两边都不够就夹进视口。
     遮罩与气泡的层级见 tokens.css 的 --z-popconfirm-mask / --z-popconfirm。 */
  const anchorRef = useRef<HTMLSpanElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: 0, top: 0, ready: false });
  const POP_W = 232;
  const GAP = 6;
  const EDGE = 8;

  const place = useCallback(() => {
    const anchorEl = anchorRef.current;
    const popEl = popRef.current;
    if (!anchorEl || !popEl) return;
    const ar = anchorEl.getBoundingClientRect();
    const pr = popEl.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    let left = ar.left;
    if (left + POP_W > vw - EDGE) left = ar.right - POP_W;
    left = Math.max(EDGE, Math.min(left, vw - POP_W - EDGE));

    const below = ar.bottom + GAP;
    const above = ar.top - GAP - pr.height;
    let top = below;
    if (below + pr.height > vh - EDGE) {
      top = above >= EDGE ? above : Math.max(EDGE, vh - pr.height - EDGE);
    }
    top = Math.max(EDGE, Math.min(top, vh - pr.height - EDGE));
    setPos({ left, top, ready: true });
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  /* 确认气泡里的 ESC 先关气泡，不连带把外面那层抽屉/弹窗也关掉 */
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        e.preventDefault();
        setOpen(false);
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open]);

  const toggle = () => {
    if (!disabled) {
      setPos((p) => ({ ...p, ready: false }));
      setOpen((v) => !v);
    }
  };

  return (
    <span ref={anchorRef} className={cn("relative inline-flex", className)}>
      {/* ★ 审计 P1：触发器改为键盘可达。children 自身常是 <button>，
          这里不再包一层 button（避免按钮嵌套非法 DOM），用 role/tabIndex/keydown 补齐。 */}
      <span
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-disabled={disabled || undefined}
        onClick={toggle}
        onKeyDown={(e) => {
          if (disabled) return;
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            toggle();
          }
        }}
        className={cn(
          "inline-flex w-full cursor-pointer rounded-[8px] outline-none focus-visible:ring-2 focus-visible:ring-brand/40",
          disabled && "cursor-not-allowed",
        )}
      >
        {children}
      </span>
      {open
        ? createPortal(
            <>
              <span
                className="fixed inset-0 z-[var(--z-popconfirm-mask)]"
                onClick={() => setOpen(false)}
              />
              <div
                ref={popRef}
                role="dialog"
                aria-modal="false"
                className="anim-fade-in fixed z-[var(--z-popconfirm)] block w-[232px] rounded-[8px] border border-line bg-card p-3 text-left text-[12px] shadow-[0_10px_28px_rgba(27,34,51,.18)]"
                style={{
                  left: pos.left,
                  top: pos.top,
                  visibility: pos.ready ? "visible" : "hidden",
                }}
              >
                <div className="block font-medium text-ink">{title}</div>
                {description ? (
                  <div className="mt-1 block leading-5 text-ink-sub">
                    {description}
                  </div>
                ) : null}
                <div className="mt-2.5 flex justify-end gap-1.5">
                  <button
                    type="button"
                    className="rounded-[8px] border border-line bg-card px-2 py-1 text-[12px] hover:bg-card-alt"
                    onClick={() => setOpen(false)}
                  >
                    {cancelText}
                  </button>
                  <button
                    type="button"
                    disabled={okDisabled}
                    title={okTitle}
                    className={cn(
                      "rounded-[8px] px-2 py-1 text-[12px] text-white disabled:cursor-not-allowed disabled:opacity-50",
                      danger ? "bg-danger hover:opacity-90" : "bg-brand hover:opacity-90",
                    )}
                    onClick={() => {
                      if (okDisabled) return;
                      setOpen(false);
                      onConfirm();
                    }}
                  >
                    {okText}
                  </button>
                </div>
              </div>
            </>,
            document.body,
          )
        : null}
    </span>
  );
}

/* ============================================================ Drawer */

/** 通用抽屉：列表边看边编辑 / 详情回看。点蒙层不关（草稿已自动保存）。 */
export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  leading,
  children,
  footer,
  width = 560,
  footerClose,
}: {
  open: boolean;
  onClose: () => void;
  /** 6.2.7：允许 ReactNode（宠物页详情标题带「未参与 / N 只」徽标） */
  title: ReactNode;
  subtitle?: string;
  /** 6.2.7：标题左侧的引导块（宠物页座号方块） */
  leading?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
  /** 2026-11-13：学生反馈「评分明细的 ✕ 和系统窗口关闭按钮挨太近，容易误点」。
      传了文案就把关闭按钮从右上角移到**底部左侧**（带文字、语义明确），
      彻底拉开与系统标题栏 X 的距离；ESC 仍然可关。 */
  footerClose?: string;
}) {
  /* ★ 5.8.3 审查修复：抽屉也加焦点陷阱，Tab 不会跑到被遮住的主界面。 */
  const trapRef = useFocusTrap<HTMLDivElement>(open);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <>
      <div className="anim-mask-in fixed inset-0 z-[var(--z-drawer-mask)] scrim-base" />
      <div
        ref={trapRef}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        className="anim-drawer-in fixed right-0 top-0 z-[var(--z-drawer)] flex h-full flex-col border-l border-line bg-card shadow-[-12px_0_36px_rgba(27,34,51,.18)] outline-none"
        style={{ width: `min(100vw, ${width}px)` }}
      >
        <div className="flex shrink-0 items-start gap-3 border-b border-line px-4 py-3">
          {leading ? <div className="shrink-0">{leading}</div> : null}
          <div className="min-w-0">
            <div className="text-[13px] font-semibold">{title}</div>
            {subtitle ? (
              <div className="mt-0.5 text-[12px] text-ink-faint">{subtitle}</div>
            ) : null}
          </div>
          {/* footerClose 模式下右上角不再放 ✕：它与系统标题栏 X 水平几乎重合，
              误点代价是整个学生端进程退出 */}
          {footerClose ? (
            <span className="ml-auto text-[11px] text-ink-faint">按 ESC 也可关闭</span>
          ) : (
            <button
              type="button"
              className="ml-auto flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] text-[13px] text-ink-faint hover:bg-card-alt"
              onClick={onClose}
              aria-label="关闭"
            >
              ✕
            </button>
          )}
        </div>
        <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {children}
        </div>
        {footer || footerClose ? (
          <div className="flex shrink-0 items-center gap-2 border-t border-line bg-card-alt px-4 py-2.5">
            {footerClose ? (
              <button
                type="button"
                onClick={onClose}
                className="rounded-[8px] border border-line bg-card px-3 py-1.5 text-[12px] font-medium text-ink transition-colors dur-fast hover:bg-card-alt"
              >
                {footerClose}
              </button>
            ) : null}
            {footer ? <div className="ml-auto">{footer}</div> : null}
          </div>
        ) : null}
      </div>
    </>
  );
}

/* ============================================================ 草稿 */

/** 表单草稿自动保存：输入即写 sessionStorage，提交成功后 clear()。
    关闭弹窗不清草稿，下次打开自动回填。 */
export function useDraft<T>(key: string, initial: T) {
  const storageKey = `xk.draft.${key}`;
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = window.sessionStorage.getItem(storageKey);
      return raw ? (JSON.parse(raw) as T) : initial;
    } catch {
      return initial;
    }
  });

  const set = useCallback(
    (v: T | ((prev: T) => T)) => {
      setValue((prev) => {
        const next =
          typeof v === "function" ? (v as (p: T) => T)(prev) : v;
        try {
          window.sessionStorage.setItem(storageKey, JSON.stringify(next));
        } catch {
          /* 存储不可用不影响操作 */
        }
        return next;
      });
    },
    [storageKey],
  );

  const clear = useCallback(() => {
    try {
      window.sessionStorage.removeItem(storageKey);
    } catch {
      /* ignore */
    }
  }, [storageKey]);

  return [value, set, clear] as const;
}

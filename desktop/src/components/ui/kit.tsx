import type { CSSProperties, ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Tooltip } from "@/components/ui/feedback";
import { ChevronIcon } from "@/components/icons";

/* ------------------------------------------------------------------
   设计稿用的极简组件层（对齐 shadcn/ui 的 API，后续可原样替换成官方实现）
   · 全部用语义 token，不写死颜色
   · 高度/圆角按 04-设计系统映射.md：控件 36px 高、10px 圆角、卡片 14px
   ------------------------------------------------------------------ */

type ButtonProps = {
  children: ReactNode;
  variant?: "primary" | "secondary" | "ghost" | "danger" | "outline" | "warn" | "ok";
  size?: "sm" | "md" | "lg";
  disabled?: boolean;
  /** 加载中：文字前显示 spinner、点击互斥、宽度不变（不会因图标出现而跳动） */
  loading?: boolean;
  className?: string;
  /** 禁用时**必须**用它说明原因（矩阵里的"禁用 + tooltip"规范） */
  title?: string;
  onClick?: () => void;
};

export function Button({
  children,
  variant = "secondary",
  size = "md",
  disabled,
  loading,
  className,
  title,
  onClick,
}: ButtonProps) {
  const base =
    // whitespace-nowrap：按钮文字绝不能折行。1024 宽的窗口里，右侧一旦多出一行
    // 长提示（比如"已用系统默认程序打开：C:\..."），flex 会把按钮压窄，
    // 「打开本题」变成「打开 / 本题」——截图里就是这么坏的。
    "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[8px] font-medium "
    + "transition-[background-color,border-color,color,box-shadow,transform] duration-[120ms] "
    + "ease-[cubic-bezier(.2,0,0,1)] select-none active:scale-[0.985] "
    // ★ 5.1.0 键盘可达：以前只有鼠标 hover，Tab 走查时看不出焦点在哪
    + "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-1";
  const sizes = {
    /* ★ 5.0.3 三档高度收敛：28 / 32 / 36。
       以前 sm=32、md=36，跟实际用法是错位的 —— 工具条里塞着 36 的按钮，
       卡片里又混着手写的 h-6/h-7，同一行经常参差。 */
    sm: "h-7 px-2.5 text-[12px]",
    md: "h-8 px-3 text-[13px]",
    lg: "h-9 px-4 text-[13px]",
  } as const;
  const variants = {
    /* [--glow:…] = 鼠标指向时的"同色光晕"（tokens.css 里统一消费）。
       主色按钮亮蓝、危险红、警告橙、成功绿；次级/幽灵按钮走极淡的中性蓝，
       保证"能看出来指向了"，但不会跟主按钮抢注意力。 */
    primary:
      "bg-brand text-white hover:bg-brand-dark hover:shadow-[0_2px_10px_rgba(37,99,235,.28)] "
      + "hover:-translate-y-[0.5px] active:translate-y-0 shadow-sm [--glow:var(--glow-brand)]",
    secondary: "bg-card text-ink border border-line hover:bg-card-alt [--glow:var(--glow-neutral)]",
    outline: "bg-transparent text-ink border border-line-strong hover:bg-card [--glow:var(--glow-neutral)]",
    ghost: "bg-transparent text-ink-sub hover:bg-card-alt [--glow:var(--glow-neutral)]",
    danger: "bg-danger-soft text-danger border border-danger/20 hover:bg-danger/10 [--glow:var(--glow-danger)]",
    // 语义色按钮：3.x 的「求指教」是橙底、「已求助」是绿底，两个都要一眼分清
    warn: "bg-warn-soft text-warn border border-warn/25 hover:bg-warn/10 [--glow:var(--glow-warn)]",
    ok: "bg-ok-soft text-ok border border-ok/25 hover:bg-ok/10 [--glow:var(--glow-ok)]",
  } as const;
  return (
    <button
      /* ★ 显式 type：默认 type="submit"，按钮一旦被放进 <form> 就会提交表单、
         整页导航到自身 —— 在壳里表现为"主界面重启"。所有按钮都只该触发 onClick。 */
      type="button"
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      title={title}
      onClick={onClick}
      className={cn(
        base,
        sizes[size],
        variants[variant],
        disabled && !loading && "opacity-50 cursor-not-allowed",
        loading && "cursor-wait",
        className,
      )}
    >
      {loading ? (
        <span
          aria-hidden
          className="inline-block h-3.5 w-3.5 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent"
        />
      ) : null}
      {children}
    </button>
  );
}

export function Card({
  children,
  className,
  style,
}: {
  children: ReactNode;
  className?: string;
  /** 5.6.0：可领取任务卡等状态高亮用 CSS 变量着色，不写死色值 */
  style?: CSSProperties;
}) {
  return (
    <div
      className={cn(
        "rounded-[12px] border border-line bg-card",
        "shadow-[0_1px_2px_rgba(27,34,51,.04),0_4px_12px_rgba(27,34,51,.05)]",
        className,
      )}
      style={style}
    >
      {children}
    </div>
  );
}

const badgeTone = {
  brand: "bg-brand-soft text-brand-dark",
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  danger: "bg-danger-soft text-danger",
  muted: "bg-card-alt text-ink-sub",
} as const;

export function Badge({
  children,
  tone = "muted",
  className,
  title,
  tooltipSide = "top",
  tooltipAlign = "center",
}: {
  children: ReactNode;
  tone?: keyof typeof badgeTone;
  className?: string;
  /** 徽标放不下解释性文字，长说明一律走悬停 */
  title?: string;
  tooltipSide?: "top" | "bottom";
  tooltipAlign?: "start" | "center" | "end";
}) {
  return (
    /* Tooltip 在没有说明文字时不额外包元素，布局零影响 */
    <Tooltip text={title ?? ""} side={tooltipSide} align={tooltipAlign}>
      <span
        className={cn(
          /* py-1：徽标包在按钮里时（学生端顶栏「教师机 未连接」）点击目标要 ≥28px。
             shrink-0：徽标不能被相邻长文案挤扁。 */
          "inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2 py-1 text-[12px] font-medium",
          badgeTone[tone],
          className,
        )}
      >
        {children}
      </span>
    </Tooltip>
  );
}

/**
 * 本堂积分徽章（4.3.1 · 方案 A）——**粉红色五角星**。
 *
 * 每轮下发题全部满分并自动退出下发时 +1；同一数据同时出现在教师端
 * 网格卡 / 分组卡与学生端状态栏。下课归档后由内核清零，下一堂课从 0
 * 重新攒。compact 用于 168×120 的密集卡片（只留「★N」），完整形态
 * 用于学生端（「★ N 轮全对」）。
 */
export function PointsBadge({
  n,
  compact = false,
  className,
  title,
}: {
  n: number;
  compact?: boolean;
  className?: string;
  title?: string;
}) {
  if (!n || n <= 0) return null;
  return (
    <Tooltip text={title ?? `本堂积分：${n} 轮下发题全部满分`}>
      <span
        className={cn(
        "inline-flex shrink-0 items-center gap-0.5 whitespace-nowrap rounded-full border border-star-line bg-star-soft font-semibold text-star",
        compact ? "px-1 py-[1px] text-[11px]" : "px-2 py-0.5 text-[12px]",
        className,
      )}
    >
      <span aria-hidden className="text-[1.1em] leading-none text-star-strong">
        ★
      </span>
        <span className="tnum">{n}</span>
        {!compact ? <span className="font-normal opacity-80">轮全对</span> : null}
      </span>
    </Tooltip>
  );
}

export function Progress({
  value,
  tone = "brand",
  className,
}: {
  value: number;
  tone?: "brand" | "ok" | "warn";
  className?: string;
}) {
  const colors = {
    brand: "bg-brand",
    ok: "bg-ok",
    warn: "bg-warn",
  } as const;
  return (
    <div className={cn("h-1.5 w-full rounded-full bg-line", className)}>
      <div
        /* 宽度变化走 320ms（定稿：数据更新档）——分数变了、色条跟着长过去，
           比"瞬间跳到位"更容易看出"这两次判分差在哪"。
           transition 写成内联：Tailwind 的任意值里带逗号的属性列表在 v4 下不保险。 */
        className={cn("h-full rounded-full", colors[tone])}
        style={{
          width: `${Math.max(0, Math.min(100, value))}%`,
          transition:
            "width 320ms cubic-bezier(0.2, 0, 0, 1), background-color 320ms cubic-bezier(0.2, 0, 0, 1)",
        }}
      />
    </div>
  );
}

export function Switch({
  on = false,
  onChange,
  disabled = false,
  loading = false,
  label,
  description,
  ariaLabel,
  title,
  className,
}: {
  on?: boolean;
  onChange?: (next: boolean) => void;
  disabled?: boolean;
  loading?: boolean;
  label?: ReactNode;
  description?: string;
  ariaLabel?: string;
  title?: string;
  className?: string;
}) {
  const track = (
    <span
      className={cn(
        "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors duration-200",
        on ? "border-brand bg-brand" : "border-line-strong bg-card-alt",
        disabled && "opacity-50",
      )}
    >
      <span
        className={cn(
          "absolute left-0.5 h-4 w-4 rounded-full bg-white shadow-sm transition-transform duration-200 ease-[cubic-bezier(.2,0,0,1)]",
          on && "translate-x-4",
          loading && "opacity-60",
        )}
      >
        {loading ? (
          <span className="absolute inset-0 m-auto h-2.5 w-2.5 animate-spin rounded-full border-2 border-brand/40 border-t-brand" />
        ) : null}
      </span>
    </span>
  );

  if (!onChange) {
    return (
      <span
        role="switch"
        aria-checked={on}
        aria-label={ariaLabel}
        className={cn("inline-flex items-center gap-2", disabled && "cursor-not-allowed", className)}
      >
        {track}
        {label ? <span className="text-[12px] text-ink-sub">{label}</span> : null}
        {description ? <span className="text-[11px] text-ink-faint">{description}</span> : null}
      </span>
    );
  }

  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-busy={loading || undefined}
      aria-label={ariaLabel || (typeof label === "string" ? label : undefined)}
      title={title}
      disabled={disabled || loading}
      onClick={() => onChange(!on)}
      className={cn(
        "group inline-flex items-center gap-2 rounded-[8px] text-left outline-none transition-opacity",
        "focus-visible:ring-2 focus-visible:ring-brand/35 focus-visible:ring-offset-2 focus-visible:ring-offset-card",
        disabled || loading ? "cursor-not-allowed opacity-55" : "cursor-pointer",
        className,
      )}
    >
      {track}
      {label ? (
        <span className="min-w-0">
          <span className="block text-[12px] leading-4 text-ink-sub group-hover:text-ink">{label}</span>
          {description ? <span className="mt-0.5 block text-[11px] leading-4 text-ink-faint">{description}</span> : null}
        </span>
      ) : null}
    </button>
  );
}

export function Field({
  label,
  children,
  hint,
  error,
  htmlFor,
  required = false,
  optional = false,
  className,
  labelClassName,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
  error?: string | null;
  htmlFor?: string;
  required?: boolean;
  optional?: boolean;
  className?: string;
  labelClassName?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <label
        htmlFor={htmlFor}
        className={cn("flex items-center gap-1 text-[12px] text-ink-sub", labelClassName)}
      >
        <span>{label}</span>
        {required ? (
          <span className="text-danger" aria-hidden>*</span>
        ) : optional ? (
          <span className="text-[11px] text-ink-faint">（可选）</span>
        ) : null}
      </label>
      {children}
      {error ? (
        <div id={htmlFor ? `${htmlFor}-error` : undefined} role="alert" className="text-[11px] leading-4 text-danger">
          {error}
        </div>
      ) : hint ? (
        <div id={htmlFor ? `${htmlFor}-hint` : undefined} className="text-[11px] leading-4 text-ink-faint">
          {hint}
        </div>
      ) : null}
    </div>
  );
}

export function Checkbox({
  checked,
  onChange,
  label,
  description,
  disabled = false,
  compact = false,
  ariaLabel,
  className,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: ReactNode;
  description?: string;
  disabled?: boolean;
  compact?: boolean;
  ariaLabel?: string;
  className?: string;
}) {
  return (
    <label
      className={cn(
        "group inline-flex items-start gap-2 rounded-[8px] outline-none",
        disabled ? "cursor-not-allowed opacity-55" : "cursor-pointer",
        compact ? "text-[11px]" : "text-[12px]",
        className,
      )}
    >
      <span className="relative mt-[1px] inline-flex h-4 w-4 shrink-0 items-center justify-center">
        <input
          type="checkbox"
          checked={checked}
          disabled={disabled}
          aria-label={ariaLabel || (typeof label === "string" ? label : undefined)}
          onChange={(e) => onChange(e.target.checked)}
          className="peer sr-only"
        />
        <span
          aria-hidden
          className={cn(
            "absolute inset-0 rounded-[8px] border bg-card transition-[background-color,border-color,box-shadow,transform] duration-150",
            "border-line-strong group-hover:border-brand/55",
            "peer-checked:border-brand peer-checked:bg-brand",
            "peer-focus-visible:ring-2 peer-focus-visible:ring-brand/35 peer-focus-visible:ring-offset-1",
            "peer-active:scale-95",
            disabled && "bg-card-alt",
          )}
        />
        <svg
          aria-hidden
          viewBox="0 0 12 12"
          className="pointer-events-none absolute left-1/2 top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 scale-75 text-white opacity-0 transition-[opacity,transform] duration-150 peer-checked:scale-100 peer-checked:opacity-100"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="m2 6 2.6 2.6L10 3.4" />
        </svg>
      </span>
      {label || description ? (
        <span className="min-w-0">
          {label ? <span className="block leading-4 text-ink-sub group-hover:text-ink">{label}</span> : null}
          {description ? <span className="mt-0.5 block text-[11px] leading-4 text-ink-faint">{description}</span> : null}
        </span>
      ) : null}
    </label>
  );
}

export function Input({
  value,
  placeholder,
  className,
}: {
  value?: string;
  placeholder?: string;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "flex h-9 items-center rounded-[8px] border border-line bg-card px-3 text-sm text-ink",
        className,
      )}
    >
      {value ?? <span className="text-ink-faint">{placeholder}</span>}
    </span>
  );
}

/* ------------------------------------------------------------------
   真正能输入的控件（教师端要用）
   设计稿里的 Input 只是"画出来看"，教师端要真的能打字/选择。
   ------------------------------------------------------------------ */

/** 受控输入框 */
export function TextInput({
  value,
  onChange,
  placeholder,
  className,
  disabled,
  readOnly,
  invalid = false,
  required = false,
  type = "text",
  autoFocus,
  autoComplete,
  inputMode,
  maxLength,
  id,
  name,
  title,
  ariaLabel,
  ariaDescribedBy,
  onKeyDown,
  onBlur,
  onFocus,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  className?: string;
  disabled?: boolean;
  readOnly?: boolean;
  /** 校验失败：边框/焦点环变红，同时写 aria-invalid */
  invalid?: boolean;
  required?: boolean;
  type?: "text" | "number" | "password";
  autoFocus?: boolean;
  autoComplete?: string;
  inputMode?: "none" | "text" | "numeric" | "tel" | "decimal" | "search" | "email" | "url";
  maxLength?: number;
  id?: string;
  name?: string;
  title?: string;
  ariaLabel?: string;
  ariaDescribedBy?: string;
  onKeyDown?: (e: React.KeyboardEvent<HTMLInputElement>) => void;
  onBlur?: () => void;
  onFocus?: () => void;
}) {
  return (
    <input
      type={type}
      id={id}
      name={name}
      value={value}
      disabled={disabled}
      readOnly={readOnly}
      required={required}
      autoFocus={autoFocus}
      autoComplete={autoComplete}
      inputMode={inputMode}
      maxLength={maxLength}
      placeholder={placeholder}
      title={title}
      aria-label={ariaLabel}
      aria-invalid={invalid || undefined}
      aria-required={required || undefined}
      aria-describedby={ariaDescribedBy}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={onKeyDown}
      onBlur={onBlur}
      onFocus={onFocus}
      className={cn(
        /* ★ 5.1.1：基类原来写死 w-full，调用方再传 w-[132px] 时两个类同时存在，
           cn 只是字符串拼接（没有 tailwind-merge），谁生效全看 CSS 产出顺序 ——
           错题页的搜索框就是这样被撑满一整行的。现在由这里判定：
           调用方只要给了任意 w-*，就尊重它的宽度。 */
        "h-8 shrink-0 rounded-[8px] border border-line bg-card px-3 text-[13px] text-ink",
        !/(^|\s)w-/.test(className || "") && "w-full",
        "outline-none transition-[border-color,box-shadow,background-color] duration-150 ease-out placeholder:text-ink-faint",
        !invalid && "hover:border-line-strong focus:border-brand focus:ring-2 focus:ring-brand/15",
        invalid && "border-danger/70 bg-danger-soft/25 focus:border-danger focus:ring-2 focus:ring-danger/20",
        disabled && "cursor-not-allowed bg-card-alt text-ink-faint opacity-60",
        readOnly && "bg-card-alt",
        className,
      )}
    />
  );
}

/** 受控下拉（原生 select，样式统一） */
export function Select({
  value,
  onChange,
  options,
  className,
  disabled,
  loading = false,
  invalid = false,
  required = false,
  placeholder,
  id,
  name,
  title,
  ariaLabel,
  ariaDescribedBy,
  onBlur,
}: {
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  className?: string;
  disabled?: boolean;
  loading?: boolean;
  invalid?: boolean;
  required?: boolean;
  /** 有值时不再显示这个提示 */
  placeholder?: string;
  id?: string;
  name?: string;
  title?: string;
  ariaLabel?: string;
  ariaDescribedBy?: string;
  onBlur?: () => void;
}) {
  return (
    /* shrink-0：外层 span 是 flex 子项，缺了它会被工具栏压到只剩一个字
       （错题页「排序：错的人数」曾显示成「排」）。所有 Select 统一兜住。 */
    <span className={cn("relative inline-flex shrink-0", className)}>
      <select
        id={id}
        name={name}
        value={value}
        disabled={disabled || loading}
        title={title}
        required={required}
        aria-label={ariaLabel || placeholder}
        aria-invalid={invalid || undefined}
        aria-required={required || undefined}
        aria-describedby={ariaDescribedBy}
        aria-busy={loading || undefined}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onBlur}
        className={cn(
          "h-8 w-full appearance-none rounded-[8px] border border-line bg-card pl-3 pr-8 text-[13px] text-ink",
          "outline-none transition-[border-color,box-shadow,background-color] duration-150 ease-out",
          !invalid && "hover:border-line-strong focus:border-brand focus:ring-2 focus:ring-brand/15",
          invalid && "border-danger/70 bg-danger-soft/25 focus:border-danger focus:ring-2 focus:ring-danger/20",
          (disabled || loading) && "cursor-not-allowed bg-card-alt text-ink-faint opacity-60",
        )}
      >
        {placeholder ? (
          <option value="" disabled>
            {placeholder}
          </option>
        ) : null}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <span className="pointer-events-none absolute right-2.5 top-1/2 flex -translate-y-1/2 items-center text-ink-faint">
        {loading ? (
          <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-brand/30 border-t-brand" />
        ) : (
          /* ★ 5.8.3：原为文字字符 "▼"，与全项目的 SVG 图标体系不一致；换成 ChevronIcon */
          <ChevronIcon open={false} className="h-3 w-3" />
        )}
      </span>
    </span>
  );
}

/** 分页签（教师端设置页 7 个分页用）
 *
 *  ★ 5.8.3 审查修复：改用标准 ARIA 标签页语义（tablist / tab / aria-selected），
 *    并支持左右方向键切换 —— 原先只有 aria-pressed，读屏会读成"一组切换按钮"
 *    而不是标签页，键盘也要逐个 Tab 才能挪动。 */
export function Tabs({
  tabs,
  active,
  onChange,
  className,
}: {
  /** disabled = 这一页这会儿不能进（例：上课期间锁住题库与数据源维护）；
   *  hint = 为什么不能进，鼠标悬停时说出来 —— 只变灰不说话，老师会以为软件坏了。 */
  tabs: { key: string; label: string; disabled?: boolean; hint?: string }[];
  active: string;
  onChange: (key: string) => void;
  className?: string;
}) {
  const onKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    const i = tabs.findIndex((t) => t.key === active);
    if (i < 0) return;
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const next = e.key === "ArrowRight"
        ? (i + 1) % tabs.length
        : (i - 1 + tabs.length) % tabs.length;
      onChange(tabs[next].key);
      // 焦点跟着选中项走（roving tabindex 的标准行为）
      const btn = e.currentTarget.parentElement?.querySelectorAll<HTMLElement>('[role="tab"]')[next];
      btn?.focus();
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const next = e.key === "Home" ? 0 : tabs.length - 1;
      onChange(tabs[next].key);
      const btn = e.currentTarget.parentElement?.querySelectorAll<HTMLElement>('[role="tab"]')[next];
      btn?.focus();
    }
  };
  return (
    <div role="tablist" className={cn("flex items-center gap-1 border-b border-line", className)}>
      {tabs.map((t) => {
        const isActive = t.key === active;
        return (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={isActive}
            aria-disabled={t.disabled || undefined}
            disabled={t.disabled}
            title={t.disabled ? t.hint : undefined}
            tabIndex={isActive && !t.disabled ? 0 : -1}
            onClick={() => onChange(t.key)}
            onKeyDown={onKeyDown}
            className={cn(
              "-mb-px border-b-2 px-3 py-2 text-[13px] transition-colors outline-none",
              "focus-visible:ring-2 focus-visible:ring-brand/35 focus-visible:ring-offset-1",
              t.disabled
                ? "cursor-not-allowed border-transparent text-ink-faint/70"
                : isActive
                  ? "border-brand font-medium text-brand-dark"
                  : "border-transparent text-ink-sub hover:text-ink",
            )}
          >
            {t.label}
          </button>
        );
      })}
    </div>
  );
}

/** 多行文本（教师发指导/回复、批量粘贴名单共用） */
export function TextArea({
  value,
  onChange,
  placeholder,
  className,
  disabled,
  invalid = false,
  required = false,
  rows = 4,
  autoFocus,
  maxLength,
  id,
  name,
  title,
  ariaLabel,
  ariaDescribedBy,
  onBlur,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  className?: string;
  disabled?: boolean;
  invalid?: boolean;
  required?: boolean;
  rows?: number;
  autoFocus?: boolean;
  maxLength?: number;
  id?: string;
  name?: string;
  title?: string;
  ariaLabel?: string;
  ariaDescribedBy?: string;
  onBlur?: () => void;
}) {
  return (
    <textarea
      id={id}
      name={name}
      rows={rows}
      value={value}
      maxLength={maxLength}
      disabled={disabled}
      required={required}
      autoFocus={autoFocus}
      placeholder={placeholder}
      title={title}
      aria-label={ariaLabel}
      aria-invalid={invalid || undefined}
      aria-required={required || undefined}
      aria-describedby={ariaDescribedBy}
      onChange={(e) => onChange(e.target.value)}
      onBlur={onBlur}
      className={cn(
        "thin-scroll min-h-[88px] w-full resize-y rounded-[8px] border border-line bg-card px-2.5 py-2 text-[12px] leading-6 text-ink",
        "outline-none transition-[border-color,box-shadow,background-color] duration-150 ease-out placeholder:text-ink-faint",
        !invalid && "hover:border-line-strong focus:border-brand focus:ring-2 focus:ring-brand/15",
        invalid && "border-danger/70 bg-danger-soft/25 focus:border-danger focus:ring-2 focus:ring-danger/20",
        disabled && "cursor-not-allowed bg-card-alt text-ink-faint opacity-60",
        className,
      )}
    />
  );
}

/** 骨架屏（5.1.0）：已知布局时用它代替"正在读取…"那句文本。
 *  轮询刷新不要用 —— 只有首屏没数据时才铺。 */
export function Skeleton({
  className,
  lines = 1,
}: {
  className?: string;
  /** 铺几行；每行宽度按 92% / 74% / 86% 递减，比整齐的等高线更像真内容 */
  lines?: number;
}) {
  const widths = ["92%", "74%", "86%", "64%"];
  return (
    <div className={cn("space-y-2", className)} aria-hidden>
      {Array.from({ length: Math.max(1, lines) }, (_, i) => (
        <div
          key={i}
          className="h-[11px] animate-pulse rounded-[8px] bg-line/70"
          style={{ width: widths[i % widths.length] }}
        />
      ))}
    </div>
  );
}

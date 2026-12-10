import type { ReactNode } from "react";

/* 教师端用的小图标（内联 SVG，不用 emoji）。
 *
 * ★ 为什么不用 emoji：🔔 在没装彩色 emoji 字体的机器上会变成"豆腐块"，
 *   而求助铃铛是老师扫一眼就要看到的东西 —— 不能依赖系统字体。
 *   （3.x 用的是 Qt 的 emoji 渲染，Windows 上基本都有；WebView 不一定。）
 */

/** 铃铛（学生在求指教） */
export function BellIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-3.5 w-3.5"}
      fill="currentColor"
      aria-hidden
    >
      <path d="M8 1.5a4.2 4.2 0 0 0-4.2 4.2v2.6L2.6 11.2a.6.6 0 0 0 .5.95h9.8a.6.6 0 0 0 .5-.95L12.2 8.3V5.7A4.2 4.2 0 0 0 8 1.5Zm0 13.1a1.9 1.9 0 0 0 1.8-1.35H6.2A1.9 1.9 0 0 0 8 14.6Z" />
    </svg>
  );
}

/** 时钟（老师已点名，等他回应） */
export function ClockIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-3.5 w-3.5"}
      fill="currentColor"
      aria-hidden
    >
      <path d="M8 1.4a6.6 6.6 0 1 0 0 13.2A6.6 6.6 0 0 0 8 1.4Zm.75 3.5v3.3l2.4 1.45-.75 1.25-3.15-1.9V4.9h1.5Z" />
    </svg>
  );
}

/** 向下箭头（展开/收起） */
export function ChevronIcon({
  open,
  className,
}: {
  open: boolean;
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 12 12"
      className={className ?? "h-3 w-3"}
      fill="currentColor"
      aria-hidden
      style={{ transform: open ? "rotate(180deg)" : undefined }}
    >
      <path d="M6 8.4 1.8 4.2l1.05-1.05L6 6.3l3.15-3.15 1.05 1.05L6 8.4Z" />
    </svg>
  );
}

/** 对勾（选择题判对）。用描边而不是填充：跟题面里的正文粗细更搭 */
export function CheckIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-4 w-4"}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M3.4 8.6l3.1 3.1 6.1-6.6" />
    </svg>
  );
}

/** 叉号（选择题判错）。★ 判分反馈不只靠颜色：色弱/投屏偏色的教室里，
 *   形状是更可靠的信号，所以图标必须真的画出来。 */
export function CrossIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-4 w-4"}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      aria-hidden
    >
      <path d="M4.3 4.3l7.4 7.4M11.7 4.3l-7.4 7.4" />
    </svg>
  );
}


/* ==========================================================================
   侧栏导航图标（5.0.3）
   ★ 为什么换掉文字符号：原来用的是 ▤ ▦ ▥ ▲ ✕ ◳ ◷ ▶ ⚙ —— 这些字形来自系统
     字体，粗细、字面大小、基线都不受控；10~12px 下糊成一团，换个字体回退就
     变形。SVG 是矢量，跟字号无关，暗色底上直接用 currentColor 跟着变白。
   统一规格：16×16 viewBox、描边 1.5、圆头圆角、currentColor。
   ========================================================================== */

export type NavIconName =
  | "overview" | "students" | "roster" | "group" | "rank" | "wrong"
  | "learn" | "progress" | "teach" | "reward" | "pets" | "settings";

const NAV_PATHS: Record<NavIconName, ReactNode> = {
  overview: (
    <>
      <rect x="2.5" y="2.5" width="4.6" height="4.6" rx="1.2" />
      <rect x="8.9" y="2.5" width="4.6" height="4.6" rx="1.2" />
      <rect x="2.5" y="8.9" width="4.6" height="4.6" rx="1.2" />
      <rect x="8.9" y="8.9" width="4.6" height="4.6" rx="1.2" />
    </>
  ),
  students: (
    <>
      <circle cx="6" cy="5.2" r="2.2" />
      <path d="M2.2 13c0-2.2 1.6-3.5 3.8-3.5S9.8 10.8 9.8 13" />
      <path d="M10.4 3.6c1.3 0 2.3.8 2.5 2" />
      <path d="M10.2 9.8c1.8.1 3.3 1.2 3.6 3.2" />
    </>
  ),
  roster: (
    <>
      <rect x="3" y="2.2" width="10" height="11.6" rx="1.6" />
      <path d="M5.6 5.4h3.2M5.6 8h4.8M5.6 10.6h2.4" />
    </>
  ),
  group: (
    <>
      <rect x="2" y="2.8" width="12" height="3.4" rx="1.2" />
      <rect x="2" y="8.2" width="5.4" height="5" rx="1.2" />
      <rect x="8.6" y="8.2" width="5.4" height="5" rx="1.2" />
    </>
  ),
  rank: (
    <>
      <path d="M3 13.2V7.6M8 13.2V3.6M13 13.2V9.4" />
      <path d="M6 4.8h4l-2 2.2z" strokeLinejoin="round" />
    </>
  ),
  wrong: (
    <>
      <path d="M4 2.4h6.2L12.8 5v8.6H4z" />
      <path d="M6.2 7.6l3.6 3.6M9.8 7.6l-3.6 3.6" />
    </>
  ),
  learn: (
    <>
      <path d="M2 11.4l3.6-4.2 3 2.7L13.6 4.8" />
      <path d="M10.4 4.8h3.2v3.2" />
    </>
  ),
  progress: (
    <>
      <circle cx="8" cy="8" r="5.6" />
      <path d="M8 4.6V8l2.5 1.7" />
    </>
  ),
  teach: (
    <>
      <rect x="2.2" y="2.6" width="11.6" height="10.8" rx="1.8" />
      <path d="M6.4 5.6l4.2 2.4-4.2 2.4z" strokeLinejoin="round" />
    </>
  ),
  reward: (
    <>
      <rect x="2.4" y="6.4" width="11.2" height="7.2" rx="1.4" />
      <path d="M2.4 9h11.2M8 6.4v7.2" />
      <path d="M8 6.4C6.6 6.4 4.4 6 4.4 4.4a1.6 1.6 0 0 1 3.2 0c0 .9.4 2 .4 2Z" />
      <path d="M8 6.4c1.4 0 3.6-.4 3.6-2a1.6 1.6 0 0 0-3.2 0c0 .9-.4 2-.4 2Z" />
    </>
  ),
  pets: (
    <>
      {/* 5.3.2：猫耳 + 圆脸 + 两个眼点，16px 下与奖励礼物盒不撞义 */}
      <path d="M4.3 6.1 3.5 3.4 6.1 5a5.4 5.4 0 0 1 3.8 0l2.6-1.6-.8 2.7" />
      <path d="M8 13.8c3.2 0 5.2-2 5.2-4.6C13.2 6.5 11 4.9 8 4.9S2.8 6.5 2.8 9.2c0 2.6 2 4.6 5.2 4.6Z" />
      <circle cx="6.1" cy="9.2" r=".65" fill="currentColor" stroke="none" />
      <circle cx="9.9" cy="9.2" r=".65" fill="currentColor" stroke="none" />
    </>
  ),
  settings: (
    <>
      <circle cx="8" cy="8" r="2.2" />
      <path d="M8 1.9v1.9M8 12.2v1.9M1.9 8h1.9M12.2 8h1.9M3.7 3.7l1.35 1.35M10.95 10.95l1.35 1.35M12.3 3.7l-1.35 1.35M5.05 10.95L3.7 12.3" />
    </>
  ),
};

/** 侧栏图标：name 与 PageKey 同名，改名时编译期就会报错 */
export function NavIcon({
  name,
  className,
}: {
  name: NavIconName;
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-4 w-4"}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      aria-hidden
    >
      {NAV_PATHS[name]}
    </svg>
  );
}

/** 侧栏收起/展开（朝左 = 可收起，朝右 = 可展开） */
export function SidebarToggleIcon({
  collapsed,
  className,
}: {
  collapsed: boolean;
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-4 w-4"}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      style={{ transform: collapsed ? "rotate(180deg)" : undefined }}
    >
      <rect x="2" y="3" width="12" height="10" rx="1.6" />
      <path d="M6.4 3v10" />
      <path d="M11 6.2L9 8l2 1.8" />
    </svg>
  );
}

/* ==========================================================================
   5.6.0 学生端宠物页签 / 钱包 / 羁绊图标
   ★ 统一规格：16×16 viewBox、描边 1.5、圆头圆角、currentColor、零 emoji。
     与侧栏图标同一语言，深浅主题都靠 currentColor 自动跟随。
   ========================================================================== */
function PetSlimIcon({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className ?? "h-3.5 w-3.5"}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      {children}
    </svg>
  );
}

/** 闪电：抽奖 / 直兑盲盒 */
export function BoltIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M9.1 1.7 3.5 8.8h4L6.7 14.3l5.8-7.3H8.5l.6-5.3Z" />
    </PetSlimIcon>
  );
}

/** 爪印：养成 / 宠物 */
export function PawIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M8 13.8c2.7 0 4.4-1.7 4.4-3.9C12.4 7.6 10.5 6.2 8 6.2S3.6 7.6 3.6 9.9c0 2.2 1.7 3.9 4.4 3.9Z" />
      <path d="M4.7 6.1a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM7 4.6a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM9 4.6a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM11.3 6.1a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" />
    </PetSlimIcon>
  );
}

/** 目标：课堂任务 */
export function TaskTargetIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <circle cx="8" cy="8" r="5.6" />
      <circle cx="8" cy="8" r="3" />
      <circle cx="8" cy="8" r=".7" fill="currentColor" stroke="none" />
    </PetSlimIcon>
  );
}

/** 店铺：碎片商店 */
export function StoreIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M2.2 5.4 3.4 2.8h9.2l1.2 2.6" />
      <path d="M3.4 5.4v7.4a1 1 0 0 0 1 1h7.2a1 1 0 0 0 1-1V5.4" />
      <path d="M2.2 5.4h11.6" />
      <path d="M6.4 13.8V9.6h3.2v4.2" />
    </PetSlimIcon>
  );
}

/** 链接：宠物羁绊 */
export function BondLinkIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M6.3 9.7a3.2 3.2 0 0 0 4.8.4l2-2a3.2 3.2 0 0 0-4.6-4.6l-1.1 1.1" />
      <path d="M9.7 6.3a3.2 3.2 0 0 0-4.8-.4l-2 2a3.2 3.2 0 0 0 4.6 4.6l1.1-1.1" />
    </PetSlimIcon>
  );
}

/** 星星：钱包里的积分 */
export function StarIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M8 1.8 10 5.8l4.4.4-3.3 3 1 4.3L8 11.6l-4.1 1.9 1-4.3-3.3-3 4.4-.4L8 1.8Z" />
    </PetSlimIcon>
  );
}

/** 宝石：钱包里的碎片 */
export function ShardIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M4.4 2.4h7.2l3 4.4L8 13.6 1.4 6.8l3-4.4Z" />
      <path d="M1.4 6.8h13.2M4.4 2.4 6.8 6.8 8 13.6M11.6 2.4 9.2 6.8 8 13.6" />
    </PetSlimIcon>
  );
}

/** 蛋：钱包里的宠物蛋 */
export function EggIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M8 1.8c2.2 0 4.4 4 4.4 7.2a4.4 4.4 0 0 1-8.8 0C3.6 5.8 5.8 1.8 8 1.8Z" />
    </PetSlimIcon>
  );
}

/** 锁：未开放商品 / 未解锁羁绊 */
export function LockIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <rect x="3" y="7" width="10" height="6.6" rx="1.4" />
      <path d="M5.4 7V5.2a2.6 2.6 0 0 1 5.2 0V7" />
      <path d="M8 9.6v1.6" />
    </PetSlimIcon>
  );
}

/** 提示：进行中羁绊 */
export function InfoIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <circle cx="8" cy="8" r="5.6" />
      <path d="M8 7.2v3.6" />
      <path d="M8 5.2h.01" />
    </PetSlimIcon>
  );
}

/** 空盒：空态 */
export function EmptyBoxIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M2.2 5.2h11.6v8.2H2.2z" />
      <path d="M2.2 5.2 3.6 2.8h8.8l1.4 2.4" />
      <path d="M6.4 8h3.2" />
    </PetSlimIcon>
  );
}

/** 警示：错误态 */
export function AlertIcon({ className }: { className?: string }) {
  return (
    <PetSlimIcon className={className}>
      <path d="M8 2.2 1.8 13.2h12.4L8 2.2Z" />
      <path d="M8 6.4v3.2" />
      <path d="M8 11.6h.01" />
    </PetSlimIcon>
  );
}

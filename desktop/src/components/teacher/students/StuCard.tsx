/* 学生卡片（定稿 T02 / T07 / T08）
 *
 * 卡片字段与线上 `StudentsPage.tsx` 的机位卡**逐项对齐**：
 *   左色带（状态）· 班级 · 姓名 · 机号 · 最近题号 · 得分 · 得分率色条 · 在线 · 交卷次数
 * 为什么这么排：老师扫一眼要回答三个问题 —— 这是谁（班级/姓名/机号）、
 * 做到哪了（题号）、做得怎样（得分 + 色条），第三行才是"在不在、交了几次"。
 * 得分色条只是让"做完了没有"不用读数字就能看出来；数字照旧保留。
 */

import { BellIcon, ClockIcon } from "@/components/icons";
import { PointsBadge } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import type { TeacherCall, TeacherStudent } from "@/lib/apiTeacher";

/** 5.10：卡片上额外带一个"题库版本与本堂课不一致"的标记。
 *  不改契约类型（那是后端生成的），只在视图层加可选字段 —— 数据由
 *  StudentsPage 从 /api/teacher/content 取回来后合并。 */
export type StuView = TeacherStudent;

/** 机号 = IP **最后一段的后两位**（172.16.15.101 → "01"）。
 *  机房按座位分配静态 IP，机器名（pc-114）跟座位对不上，老师按座位找人还得换算。
 *  取不到 IP（老数据 / 异常来源）时 no=999，排最后。 */
export function seatOf(ip: string): { no: number; text: string } {
  const last = (ip || "").trim().split(".").pop() || "";
  const digits = last.replace(/\D/g, "");
  if (!digits) return { no: 999, text: "" };
  const tail = digits.slice(-2).padStart(2, "0");
  return { no: Number(tail), text: tail };
}

/** P2-2 统一机号口径：名单席位优先，IP 末段后两位只作兜底。
 *
 * 后端 /api/teacher/students 已返回 seatNo / seatSource；老内核没有字段时
 * 仍按 IP 推导，界面不会因为版本不一致突然空掉。
 */
export function seatInfoOf(s: TeacherStudent): {
  no: number;
  text: string;
  source: "roster" | "ip" | "";
} {
  const n = Number(s.seatNo);
  if (Number.isInteger(n) && n >= 1 && n <= 99) {
    return {
      no: n,
      text: seatText(n),
      source: s.seatSource === "roster" ? "roster" : "ip",
    };
  }
  const ip = seatOf(s.ip);
  return { ...ip, source: ip.no <= 99 ? "ip" : "" };
}

/** 秒 → 分:秒 */
export function fmtDur(sec: number): string {
  if (!sec) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function keyOf(s: TeacherStudent): string {
  return `${s.klass}\u0000${s.student}`;
}

export type AssignState = NonNullable<TeacherStudent["assignState"]>;

/** 本轮下发进度：已交 / 全对 / 总题数 / 状态。
 *  网格、分组、状态筛选按钮共用同一口径，避免三处各算一套。 */
export function assignProgressOf(s: TeacherStudent): {
  total: number;
  full: number;
  answered: number;
  state: AssignState;
} {
  const total = Math.max(0, s.assignTotal || 0);
  const full = Math.min(total, Math.max(0, s.assignFull ?? s.assignDone ?? 0));
  const answered = Math.min(total, Math.max(full, s.assignAnswered ?? full));
  const state: AssignState =
    s.assignState ??
    (total <= 0
      ? s.roundDone
        ? "full"
        : "none"
      : s.roundDone || full >= total
        ? "full"
        : answered >= total
          ? "all_submitted"
          : answered > 0
            ? "working"
            : "not_started");
  return { total, full, answered, state };
}

/* ------------------------------------------------------- 空座位（占位卡） */

/* 机房座位常常不连续（某台机器坏了 / 那排只坐了一半）。
 * 分组后老师要照着屏幕去机房找人，如果第 3 组是 29、30、32、33 紧挨着排，
 * 会让人误以为"32 就在 30 旁边"。所以缺号的位置插一张空卡占住，让卡片的
 * 排列与物理座位一一对应。
 *
 * 表示方式：给空座位造一个**伪键**，跟真学生一起存在 members 里。
 * 真键是 `班级\u0000姓名`（班级名不可能含 \u0001），所以用 \u0001 前缀做哨兵，
 * 既不会撞键，也能原样经 layout 存取（后端只校验"是不是字符串"）。
 */
const HOLE_PREFIX = "\u0001seat:";

export function holeKey(seat: number): string {
  return `${HOLE_PREFIX}${seat}`;
}

/** 是空座位键 → 返回座位号；否则 null */
export function holeSeatOf(k: string): number | null {
  if (!k.startsWith(HOLE_PREFIX)) return null;
  const n = Number(k.slice(HOLE_PREFIX.length));
  return Number.isFinite(n) && n > 0 ? n : null;
}

export function isHole(k: string): boolean {
  return k.startsWith(HOLE_PREFIX);
}

/** 座位号文本：31 → "31"；个位数补零，跟真卡片的机号写法一致 */
export function seatText(seat: number): string {
  return seat < 100 ? String(seat).padStart(2, "0") : String(seat);
}

export type CallState = "help" | "calling" | null;

/** 从呼叫列表里解出"这个学生现在是什么状态" */
export function callStateOf(call?: TeacherCall): CallState {
  if (!call) return null;
  if (call.src === "student" && call.kind === "help" && call.state === "open") return "help";
  if (call.src === "teacher" && (call.state === "pending" || call.state === "seen"))
    return "calling";
  return null;
}

/* ------------------------------------------------------------------ 大卡 */

/**
 * 网格里的大卡（槽位 168×120 起，随窗口自适应；与 4.1.3 的机位卡同尺寸）。
 *
 * ★ 尺寸不能放大：机房教师机要一屏看全班 56 人，卡片一大就得多滚动一屏。
 *
 * 三态（定稿 T07）：
 *   · 悬停：边框加深 + 阴影抬升 1px（120ms，即时反馈）
 *   · 拖动中：浮起 1.02、阴影加深、原槽位画虚线框（由外层 GridBoard 画）
 *   · 松手：transform 归零，180ms 过渡 → 吸附进整格
 */
export function StuCard({
  s,
  call,
  onCloseCall,
  /** 刚刚提交过（1.6s 内浅蓝底 → 白） */
  fresh = false,
  dragging = false,
  /** 拖动中：这张卡是"让位后的落点"，画虚线框 */
  slotHint = false,
  /** 只有"全部班级"时才显示班级：一屏 56 张卡里，同一个班名重复 56 遍是纯噪音 */
  showKlass = false,
}: {
  s: StuView;
  call?: TeacherCall;
  /** ★ 5.1.3：黄铃处一键结束呼叫（不必点开抽屉） */
  onCloseCall?: (s: TeacherStudent) => void;
  fresh?: boolean;
  dragging?: boolean;
  slotHint?: boolean;
  showKlass?: boolean;
}) {
  const seat = seatInfoOf(s);
  const state = callStateOf(call);
  const helping = state === "help";
  const calling = state === "calling";
  const hasScore = s.lastQid !== null && s.lastQid !== undefined;
  const lastFull = s.lastTotal > 0 && s.lastScore >= s.lastTotal;
  const pct =
    s.lastTotal > 0 ? Math.max(0, Math.min(100, (s.lastScore / s.lastTotal) * 100)) : 0;

  /* ★ 5.2.2：本轮下发状态细化。
       已交(assignAnswered) = 至少提交过一次的去重题数；
       全对(assignFull)    = 最近一次提交满分的题数。
     老师要先看出"谁还没动"（未开始），再看"做到哪了"（已交），
     最后才是"做对了多少"（全对）。旧版只有全对，0/8 和 5/8 看起来都像没动。 */
  const points = s.points || 0;
  /* ★ 7.0.1 课堂 Beta：本轮"看过操作提示"的题数。
     提示卡 6.3 就有，但一直只有学生端自己知道用过没有 —— 老师在网格里看不到，
     就没法判断"这孩子的满分是自己想的还是点出来的"。0 时不占位：
     56 张卡一屏，经不起一个恒亮的标签。 */
  const hintUsed = s.hintUsed || 0;
  const {
    total: assignTotal,
    full: assignFull,
    answered: assignAnswered,
    state: assignState,
  } = assignProgressOf(s);
  const roundDone = !!s.roundDone;
  const showAssignLine = assignTotal > 0 && assignState !== "full";
  const assignAnsweredPct = assignTotal > 0
    ? Math.max(0, Math.min(100, (assignAnswered / assignTotal) * 100))
    : 0;
  const assignFullPct = assignTotal > 0
    ? Math.max(0, Math.min(100, (assignFull / assignTotal) * 100))
    : 0;
  const assignStateLabel = {
    none: "",
    not_started: "未开始",
    working: "下发",
    all_submitted: "已交齐",
    full: "全对完成",
    expired: "已截止",
  }[assignState];
  const assignStateClass =
    assignState === "not_started"
      ? "bg-card-alt text-ink-sub"
      : assignState === "all_submitted"
        ? "bg-warn-soft text-warn"
        : assignState === "expired"
          ? "bg-danger-soft text-danger"
          : "bg-brand-soft text-brand-dark";

  return (
    <div
      className={cn(
        "group relative flex h-full w-full flex-col overflow-hidden rounded-[12px] border bg-card",
        "pl-3.5 pr-2.5 pt-2.5 text-left select-none",
        "shadow-[0_1px_2px_rgba(27,34,51,.04)]",
        "transition-[box-shadow,border-color,transform,background-color] dur-fast",
        /* 悬停：抬 1px + 边框提亮 + 同色淡光晕（.lift-hover，见 tokens.css）。
           抬多了在密集网格里会互相蹭到，1px 刚好"动了一下"。 */
        !dragging && "lift-hover",
        s.online ? "border-line" : "border-line/60",
        /* 离线整卡压暗（与 4.1.3 一致）：56 张卡一屏时，靠"灰一片"扫出离线机 */
        !s.online && "opacity-60",
        helping && "border-danger/45 bg-danger-soft/50",
        calling && !helping && "border-warn/45 bg-warn-soft/50",
        /* ②-b：白底不变，只加一圈绿边 —— 56 张卡一屏时仍安静，
           没做完的白卡自然跳出来；求助 / 点名态优先，别抢颜色。 */
        roundDone && !helping && !calling && "glow-ok border-ok/55",
        dragging && "scale-[1.02] shadow-[0_16px_36px_rgba(27,34,51,.22)]",
        fresh && !helping && !calling && "anim-new-submit",
      )}
    >
      {/* 左色带：求助红 > 点名黄 > 在线绿 > 离线灰（与线上一致） */}
      <span
        aria-hidden
        className="absolute inset-y-0 left-0 w-[3px]"
        style={{
          background: helping
            ? "var(--color-danger)"
            : calling
              ? "var(--color-warn)"
              : s.online
                ? "var(--color-ok)"
                : "var(--color-line-strong)",
        }}
      />

      {/* 第一行：班级 · 姓名 · 机号（IP 后两位）
          ★ 状态只用图标，不写"求指教/已点名"这几个字：
            168 宽的卡里写上去会把姓名挤成省略号，而红/黄边框已经说明状态了。 */}
      <div className="flex items-center gap-1.5">
        {showKlass ? (
          <span className="tnum shrink-0 text-[11px] text-ink-faint">{s.klass}</span>
        ) : null}
        {/* 姓名是这张卡唯一的主语：15px 半粗，卡片里最大的字 */}
        <span className="min-w-0 truncate text-[15px] font-semibold leading-tight">
          {s.student}
        </span>
        <span
          title={
            seat.text
              ? `${seat.text} 号机（${seat.source === "roster" ? "名单座位" : "IP 推导"}） · ${s.ip || "未知 IP"}`
              : `未知机号（${s.ip || "—"}）`
          }
          className={cn(
            "tnum ml-auto shrink-0 rounded-full px-1.5 py-0.5 text-[11px] font-medium",
            cn("bg-card-alt", seat.text ? "text-brand-dark" : "text-ink-faint"),
          )}
        >
          {seat.text ? `${seat.text} 号` : "—"}
        </span>
        {helping ? (
          <span title="正在求指教" className="shrink-0 text-danger">
            <BellIcon />
          </span>
        ) : calling ? (
          /* ★ 5.1.3：**点铃铛就结束这次呼叫**（不用点开抽屉）。
             原来只在抽屉里有「结束呼叫」，56 张卡的网格里会以为状态消不掉。
             不用"hover 出一个小 ×"：那张卡整体是 button，再嵌按钮属于非法嵌套
             （浏览器会擅自闭合外层，React 事件错位，实测点了没反应），
             所以铃铛本身用 span[role=button]，并 stopPropagation 挡住"打开抽屉"。 */
          <span
            role={onCloseCall ? "button" : undefined}
            tabIndex={onCloseCall ? 0 : undefined}
            aria-label={onCloseCall ? "结束这次呼叫" : undefined}
            title={
              onCloseCall
                ? "已点名/已发指导，等他回应 · 点这里结束这次呼叫"
                : "已点名，等他回应"
            }
            onClick={
              onCloseCall
                ? (e) => {
                    e.stopPropagation();
                    onCloseCall(s);
                  }
                : undefined
            }
            onKeyDown={
              onCloseCall
                ? (e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.stopPropagation();
                      e.preventDefault();
                      onCloseCall(s);
                    }
                  }
                : undefined
            }
            className={cn(
              "grid h-[18px] w-[18px] shrink-0 place-items-center rounded-full text-warn",
              onCloseCall &&
                "cursor-pointer hover:bg-warn-soft hover:text-danger focus:outline-none focus-visible:ring-2 focus-visible:ring-warn/40",
            )}
          >
            <ClockIcon />
          </span>
        ) : null}
      </div>

      {/* 第二行：本轮下发状态。已交是主数字，全对是副数字；
          全对完成后回到最近题号/得分，保留原来的成绩信息。
          ★ 2026-12-11 视觉审查：这里原来只有 mt-auto，三种模式（有下发 /
            有成绩 / 没做题）内容高度不同 → **同一列卡片的数字基线不齐**，
            老师没法竖着扫「谁没交」。现在固定 28px 高并垂直居中。 */}
      <div className="mt-auto flex h-7 items-center gap-1">
        {showAssignLine ? (
          <>
            <span className={cn("shrink-0 rounded-[8px] px-1 text-[11px] font-semibold", assignStateClass)}>
              {assignStateLabel}
            </span>
            <span className="flex min-w-0 flex-col leading-none">
              <span className="text-[11px] text-ink-faint">已交</span>
              <span className="tnum text-[15px] font-semibold leading-none text-ink">
                {assignAnswered}
                <span className="text-[11px] font-normal text-ink-faint">/{assignTotal}</span>
              </span>
            </span>
            <span className="ml-auto flex shrink-0 flex-col text-right leading-none">
              <span className="text-[11px] text-ink-faint">全对</span>
              <span className={cn("tnum text-[12px] font-semibold leading-none", assignFull > 0 ? "text-ok" : "text-ink-faint")}>
                {assignFull}
              </span>
            </span>
          </>
        ) : !hasScore ? (
          <span className="text-[15px] text-ink-faint">还没做题</span>
        ) : (
          <>
            {roundDone ? (
              <span
                title="本轮下发题已全部满分"
                className="shrink-0 rounded-[8px] bg-ok-soft px-1 text-[11px] font-semibold text-ok"
              >
                ✓
              </span>
            ) : null}
            <span className="tnum min-w-0 truncate text-[15px] font-medium text-ink">
              {s.lastQid}
            </span>
            <span
              className={cn(
                "tnum ml-auto text-[20px] font-semibold leading-none transition-colors dur-data",
                lastFull ? "text-ok" : "text-ink",
              )}
            >
              {s.lastScore}
              <span className="text-[12px] font-normal text-ink-faint">/{s.lastTotal}</span>
            </span>
          </>
        )}
      </div>

      {/* 色条：下发中画「本轮完成度」（蓝），其余仍是得分率（满分绿 / 不满分浅红）。
          宽度变化走 320ms 数据更新节奏。 */}
      {showAssignLine ? (
        <div
          className="relative mt-1.5 h-[5px] w-full overflow-hidden rounded-full bg-viz-0"
          title={`已交 ${assignAnswered}/${assignTotal} · 全对 ${assignFull}/${assignTotal}`}
        >
          {/* 绿段=全对，蓝段=已交未全对，剩下灰段=未交 */}
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-ok transition-[width] dur-data"
            style={{ width: `${assignFullPct}%` }}
          />
          <div
            className="absolute inset-y-0 rounded-full bg-brand transition-[left,width] dur-data"
            style={{
              left: `${assignFullPct}%`,
              width: `${Math.max(0, assignAnsweredPct - assignFullPct)}%`,
            }}
          />
        </div>
      ) : hasScore ? (
        <div className="mt-1.5 h-[5px] w-full overflow-hidden rounded-full bg-viz-0">
          <div
            className={cn(
              "h-full rounded-full transition-[width] dur-data",
              lastFull ? "bg-ok" : "bg-viz-2",
            )}
            style={{ width: `${pct}%` }}
          />
        </div>
      ) : null}

      {/* 第三行（合并后）：状态 + 积分 + 交卷次数
          ★ 5.0.3 把原来"在线/次数"和"本堂作答/达标"两行并成一行：
            两行都只有 11px，一屏 56 张卡时等于把 56 行小字又抄了一遍；
            合并后左色带已经表达了在线与否，这一行只说"本堂达标没达标"。 */}
      <div
        className="mt-1 flex items-center gap-1.5 text-[11px] font-medium"
        title={
          `${s.online ? "在线" : "离线"} · 交卷 ${s.count} 次` +
          (s.goal ? ` · 本堂作答 ${s.answered ?? 0}/${s.goal} 题` : "") +
          (hintUsed > 0 ? ` · 看过操作提示 ${hintUsed} 题（不计彩蛋、不给星）` : "")
        }
      >
        <span
          className={cn(
            "h-[6px] w-[6px] shrink-0 rounded-full",
            s.online ? "bg-ok" : "bg-line-strong",
          )}
        />
        {s.goal ? (
          <span
            className={cn(
              "shrink-0 whitespace-nowrap",
              s.level === "zero"
                ? "text-danger"
                : s.level === "below"
                  ? "text-warn"
                  : "text-ok",
            )}
          >
            {s.level === "zero" ? "零作答" : s.level === "below" ? "未达标" : "达标"}
            <span className="tnum ml-0.5 font-normal text-ink-faint">
              {s.answered ?? 0}/{s.goal}
            </span>
          </span>
        ) : (
          <span className="shrink-0 text-ink-sub">{s.online ? "在线" : "离线"}</span>
        )}
        {points > 0 ? <PointsBadge n={points} compact /> : null}
        {hintUsed > 0 ? (
          <span
            title={`本轮有 ${hintUsed} 道题点开过操作提示（看过提示不计彩蛋、不给星）`}
            className="shrink-0 rounded-[6px] bg-warn-soft px-1 text-[10px] font-semibold leading-[14px] text-warn"
          >
            提示{hintUsed}
          </span>
        ) : null}
        <span className="tnum ml-auto shrink-0 font-normal text-ink-faint">
          {s.count} 次
        </span>
      </div>

      {/* 拖动中的落点提示：整格虚线框（位置由外层决定，这里只画样式） */}
      {slotHint ? (
        <span
          aria-hidden
          className="pointer-events-none absolute inset-0 rounded-[12px] border-2 border-dashed border-brand/60"
        />
      ) : null}
    </div>
  );
}

/* -------------------------------------------------------------- 分组小卡 */

/**
 * 分组模式里的成员卡（定稿 T08 精简版）—— **只有两行**：
 *   ① 机号 · 姓名 · 在线状态
 *   ② 最近题号 · 该题得分
 *
 * 为什么砍到两行：分组视图要看的是"全班 56 人在各组里的分布"，
 * 一屏放不下就得来回滚，分组本身的意义（比较各组水平）就没了。
 * 交卷次数、班级、色条这些都留在大卡（网格视图）里看。
 *
 * 高 42：两行 12px 正文 + 上下各 6 内边距，6 人组正好一屏排两排组。
 */
export function GroupMemberCard({
  s,
  call,
  dragging = false,
  manual = false,
  variant = "row",
}: {
  s: StuView;
  call?: TeacherCall;
  dragging?: boolean;
  /** 手动调整过的组：卡片右侧显示抓手点，暗示可以拖 */
  manual?: boolean;
  /** row = 12 人以内单行 31px；tile = 13–20 人双列两行 37px */
  variant?: "row" | "tile";
}) {
  const seat = seatInfoOf(s);
  const state = callStateOf(call);
  const hasScore = s.lastQid !== null && s.lastQid !== undefined;
  const { total, full, answered, state: assignState } = assignProgressOf(s);
  const points = s.points || 0;
  const hintUsed = s.hintUsed || 0;
  const label =
    state === "help"
      ? "求助"
      : state === "calling"
        ? "点名"
        : assignState === "full"
          ? "全对✓"
          : assignState === "all_submitted"
            ? "已交齐"
            : assignState === "working"
              ? `${answered}/${total}`
              : assignState === "expired"
                ? "已截止"
                : assignState === "not_started"
                  ? "未开始"
                  : hasScore
                    ? `${s.lastScore}/${s.lastTotal}`
                    : "还没做题";
  const tone =
    state === "help"
      ? "text-danger"
      : state === "calling"
        ? "text-warn"
        : assignState === "full"
          ? "text-ok"
          : assignState === "all_submitted"
            ? "text-warn"
            : assignState === "expired"
              ? "text-danger"
              : assignState === "working"
                ? "text-brand-dark"
                : "text-ink-faint";
  const title =
    `${seat.text ? `${seat.text} 号机` : "未知机号"} ${s.student} · ${s.online ? "在线" : "离线"}` +
    (total > 0 ? ` · 已交 ${answered}/${total} · 全对 ${full}/${total}` : "") +
    (points > 0 ? ` · 积分 ${points}` : "") +
    (hintUsed > 0 ? ` · 看过提示 ${hintUsed} 题` : "") +
    (manual ? " · 手动调整" : "");

  return (
    <div
      title={title}
      className={cn(
        "relative flex w-full cursor-grab flex-col justify-center overflow-hidden rounded-[8px] border bg-card",
        variant === "tile" ? "h-[37px] px-1.5 py-0.5" : "h-[31px] px-1.5 py-0",
        "select-none transition-[box-shadow,border-color,transform] dur-fast",
        !dragging && "lift-hover",
        s.online ? "border-line" : "border-line/60",
        state === "help" && "border-danger/45 bg-danger-soft/45",
        state === "calling" && "border-warn/45 bg-warn-soft/45",
        assignState === "full" && state !== "help" && state !== "calling" && "glow-ok border-ok/55",
        dragging && "cursor-grabbing scale-[1.02] shadow-[0_12px_26px_rgba(27,34,51,.18)]",
      )}
    >
      {variant === "tile" ? (
        <>
          <div className="flex min-w-0 items-center gap-1">
            <span className={cn("tnum grid h-[18px] w-[22px] shrink-0 place-items-center whitespace-nowrap rounded-[8px] text-[11px] font-bold", cn("bg-card-alt", seat.text ? "text-ink-sub" : "text-ink-faint"))}>
              {seat.text ? seat.text : "—"}
            </span>
            <span className="min-w-0 truncate text-[11px] font-semibold">{s.student}</span>
            <i className={cn("h-[5px] w-[5px] shrink-0 rounded-full", s.online ? "bg-ok" : "bg-line-strong")} />
          </div>
          <div className={cn("truncate pl-[27px] text-[11px] font-medium leading-none", tone)}>
            {state === "help" || state === "calling" ? label : assignState === "working" || assignState === "all_submitted" ? `已交 ${label}` : label}
          </div>
        </>
      ) : (
        <div className="flex min-w-0 items-center gap-1">
          <span className={cn("tnum grid h-[18px] w-[22px] shrink-0 place-items-center whitespace-nowrap rounded-[8px] text-[11px] font-bold", cn("bg-card-alt", seat.text ? "text-ink-sub" : "text-ink-faint"))}>
            {seat.text ? seat.text : "—"}
          </span>
          <span className="min-w-0 truncate text-[12px] font-semibold">{s.student}</span>
          <i className={cn("h-[5px] w-[5px] shrink-0 rounded-full", s.online ? "bg-ok" : "bg-line-strong")} />
          <span className={cn("ml-auto shrink-0 text-[11px] font-semibold", tone)}>{label}</span>
          {manual ? (
            <span className="shrink-0 text-[11px] leading-none text-ink-faint" aria-hidden>⠿</span>
          ) : null}
        </div>
      )}
    </div>
  );
}

/**
 * 空座位占位卡（机房座位不连续时用）。
 *
 * 与 GroupMemberCard 严格同高（42px）、同圆角、同外边距，只是去掉边框实线
 * 与所有交互：它代表"这台机器没坐人"，不是一个人，所以不可拖、不可点、不可扣分。
 *
 * 只显示「31 号机 · 空座」：老师要的是"这个位置是空的"，不需要更多信息；
 * 写太多反而在一屏几十张卡里显得吵。
 */
export function SeatHoleCard({ seat, variant = "row" }: { seat: number; variant?: "row" | "tile" }) {
  return (
    <div
      title={`${seat} 号机没有学生（座位空缺），仅作占位`}
      className={cn(
        "flex w-full select-none items-center justify-center gap-1 rounded-[8px] border border-dashed border-line-strong/60 bg-card-alt/30 text-[11px] text-ink-faint",
        variant === "tile" ? "h-[37px]" : "h-[31px]",
      )}
    >
      <span className="tnum">{seatText(seat)} 号机</span>
      <span className="opacity-55">· 空座</span>
    </div>
  );
}

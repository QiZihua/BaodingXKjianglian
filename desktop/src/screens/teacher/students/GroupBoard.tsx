/* 分组模式（定稿 T08 自动分组 / T09 手动拖拽调整）
 *
 * 规则（与定稿逐条对应）：
 *   · 每组一个框体，框头显示**该组总体答题正确率** = 组内已交卷学生的平均正确率；
 *     组里一个都没交卷时显示 "—"（不要写 0%，那会被误读成"全错"）；
 *   · 组间按总体正确率降序排列；
 *   · 组内按个人正确率降序，同分按用时短的在前；
 *   · 自动分组按"每组人数"均衡：顺序切块 / 蛇形均衡（按正确率高低交替分配，
 *     让每组的实力尽量接近，老师按组做对抗练习才公平）；
 *   · 手动拖动卡片跨组：拖动中组头**实时预览**人数与正确率，落点画蓝色插入线；
 *     松手后组内重新按正确率排序（组头高亮 800ms），空组自动移除；
 *   · Esc 取消拖动回到原位；Ctrl+Z 撤销上一次调整（由页面层统一提供）。
 *
 * 为什么拖拽不用 HTML5 drag & drop：WebView 里它的拖影是系统截图、不能自定义，
 * 也拿不到"松手瞬间的精确落点"，做不出插入线和组头实时预览。pointer events 全部可控。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/cn";
import Empty from "@/components/ui/Empty";
import type { TeacherCall, TeacherStudent } from "@/lib/apiTeacher";
import {
  GroupMemberCard,
  SeatHoleCard,
  holeKey,
  holeSeatOf,
  isHole,
  keyOf,
  seatOf,
  assignProgressOf,
  type AssignState,
} from "./StuCard";

export type Group = { id: string; members: string[]; manual?: boolean };

const DRAG_THRESHOLD = 4;
type MemberFilter = "all" | Exclude<AssignState, "none">;
const MEMBER_FILTERS: { key: MemberFilter; label: string; active: string }[] = [
  { key: "all", label: "全部", active: "border-brand/40 bg-brand-soft text-brand-dark" },
  { key: "not_started", label: "未开始", active: "border-line-strong bg-card-alt text-ink" },
  { key: "working", label: "作答中", active: "border-brand/40 bg-brand-soft text-brand-dark" },
  { key: "all_submitted", label: "已交齐", active: "border-warn/40 bg-warn-soft text-warn" },
  { key: "full", label: "已全对", active: "border-ok/40 bg-ok-soft text-ok" },
  { key: "expired", label: "已截止", active: "border-danger/40 bg-danger-soft text-danger" },
];

type Props = {
  /** 当前筛选/排序后的学生（查人 + 算正确率都基于它） */
  list: TeacherStudent[];
  callOf: Map<string, TeacherCall>;
  groups: Group[];
  /** 分组方式：决定组内与组间怎么排（与自动分组用的是同一个口径） */
  mode: "sequential" | "snake";
  onChange: (next: Group[], opts?: { manual?: boolean }) => void;
  onOpen: (s: TeacherStudent) => void;
  onRestore: () => void;
  /** 上一次操作是否可撤销（决定按钮禁用态） */
  canUndo: boolean;
  onUndo: () => void;
  /** 把本组信息发到组内学生端（不传就不显示这个按钮） */
  onPushGroup?: (g: GroupAction) => void;
  /** 给本组写评价（不传就不显示这个按钮） */
  onReviewGroup?: (g: GroupAction) => void;
  /** 每组当堂扣分（groupId → 累计扣分），用于算表现分与综合排名 */
  deductOf?: Map<string, number>;
  /** 点成员卡上的「−」：给这个学生记课堂扣分 */
  onDeduct?: (s: TeacherStudent, groupId: string) => void;
};

/** 组头的动作回调要带的信息：页面层拿它组文案、算"错题最多的人" */
export type GroupAction = {
  id: string;
  /** 组序号（从 1 开始，界面上叫"第 N 组"） */
  index: number;
  name: string;
  members: string[];
  rate: number | null;
  count: number;
};

type DragState = {
  key: string;
  x: number;
  y: number;
  /** 卡片浮层的宽度（按下时量出来的实际卡宽，拖动时视觉不突变） */
  w: number;
};

type DropState = { groupId: string; index: number } | null;

/* ---------------------------------------------------------------- 计算 */

/** 组内排序：正确率降序，同分按用时升序，再按机号稳定兜底（蛇形均衡模式用） */
function sortMembers(members: string[], byKey: Map<string, TeacherStudent>): string[] {
  return members.slice().sort((a, b) => {
    /* 空座位不是人，没有正确率可比 —— 一律沉底 */
    const ha = isHole(a);
    const hb = isHole(b);
    if (ha || hb) return ha === hb ? 0 : ha ? 1 : -1;
    const sa = byKey.get(a);
    const sb = byKey.get(b);
    if (!sa || !sb) return 0;
    return (
      sb.rate - sa.rate ||
      (sa.lastSeconds || 0) - (sb.lastSeconds || 0) ||
      a.localeCompare(b, "zh-Hans-CN")
    );
  });
}

/** 机号（IP 后两位）；取不到排最后 */
function seatNoOf(k: string, byKey: Map<string, TeacherStudent>): number {
  const hole = holeSeatOf(k);
  if (hole !== null) return hole;
  const s = byKey.get(k);
  return s ? seatOf(s.ip).no : 999;
}

/** 组内排序：按机号升序（"按机号顺序"分组模式用）——
 *  老师按座位分组时，组内也按座位顺序排，点名找人不用跳着看。 */
function sortMembersBySeat(members: string[], byKey: Map<string, TeacherStudent>): string[] {
  return members.slice().sort((a, b) => {
    const d = seatNoOf(a, byKey) - seatNoOf(b, byKey);
    if (d) return d;
    const sa = byKey.get(a);
    const sb = byKey.get(b);
    return (sa?.student || "").localeCompare(sb?.student || "", "zh-Hans-CN");
  });
}

/** 组总体正确率：只算已交卷的人（没交卷的人不参与平均，否则会被拉低）。
 *
 * 口径必须和后端 `group_panel` 一致：用学生的**累计正确率 s.rate**，
 * 不能用“最近一道题”的得分率 —— 否则教师端组头和组内学生端会算出两个名次。
 */
function groupRate(
  members: string[],
  byKey: Map<string, TeacherStudent>,
): { rate: number | null; graded: number } {
  let sum = 0;
  let n = 0;
  for (const k of members) {
    const s = byKey.get(k);
    if (!s) continue;
    if (s.count <= 0) continue;
    sum += s.rate || 0;
    n += 1;
  }
  return { rate: n > 0 ? sum / n : null, graded: n };
}

/**
 * 把全班座位排成一条序列（**完整 1..最大机号**，任何空位都补空卡），
 * 供「按机号」分组切块用。
 *
 * ★ 空座是**占名额**的：老师说的"每组 11 人"指 11 个**机位**，
 *   不是 11 个登录学生。1 号空着也要占第一组第一个位置，不能把 2 号往前递补。
 *   这和网格页的固定机位口径一致。
 *
 * 返回 null = 有机号读不出来，调用方退回"按学生数切"的旧口径。
 */
function seatSlots(list: TeacherStudent[], seatMax = 0): string[] | null {
  const bySeat = new Map<number, string[]>();
  for (const s of list) {
    const n = seatOf(s.ip).no;
    if (!Number.isFinite(n) || n <= 0 || n >= 999) return null;
    const arr = bySeat.get(n);
    if (arr) arr.push(keyOf(s));
    else bySeat.set(n, [keyOf(s)]);
  }
  let maxNo = Math.max(0, Math.min(99, Math.round(seatMax || 0)));
  for (const n of bySeat.keys()) if (n > maxNo) maxNo = n;
  if (maxNo <= 0) return null;

  const out: string[] = [];
  for (let n = 1; n <= maxNo; n += 1) {
    const arr = bySeat.get(n);
    if (arr) out.push(...arr);
    else out.push(holeKey(n));
  }
  return out;
}

/** 按人数切块（机号读不出来时的兜底口径） */
function chunkByCount(list: TeacherStudent[], per: number): Group[] {
  const count = Math.max(1, Math.ceil(list.length / per));
  const buckets: string[][] = Array.from({ length: count }, () => []);
  list.forEach((s, i) => {
    buckets[Math.min(count - 1, Math.floor(i / per))].push(keyOf(s));
  });
  return buckets
    .filter((b) => b.length > 0)
    .map((b, i) => ({ id: `g${i + 1}`, members: b }));
}

/** 自动分组 */
export function buildGroups(
  list: TeacherStudent[],
  size: number,
  mode: "sequential" | "snake",
  seatMax = 0,
): Group[] {
  const per = Math.max(1, Math.min(50, Math.round(size)));

  if (mode === "snake") {
    /* 蛇形均衡：按正确率降序，来回来去地发牌 —— 1,2,3,3,2,1,1,2,3…
       这样每组的高分/低分数量接近，组间总体正确率不会一边倒。
       这个模式是按成绩撒人，座位本来就交错，不补空座。 */
    const count = Math.max(1, Math.ceil(list.length / per));
    const buckets: string[][] = Array.from({ length: count }, () => []);
    const sorted = sortMembers(
      list.map(keyOf),
      new Map(list.map((s) => [keyOf(s), s])),
    );
    sorted.forEach((k, i) => {
      const round = Math.floor(i / count);
      const idx = round % 2 === 0 ? i % count : count - 1 - (i % count);
      buckets[idx].push(k);
    });
    return buckets
      .filter((b) => b.length > 0)
      .map((b, i) => ({ id: `g${i + 1}`, members: b }));
  }

  const slots = seatSlots(list, seatMax);
  if (!slots) return chunkByCount(list, per);

  /* 按机位切块：每 per 个座位一组，空座跟着占名额 */
  const out: Group[] = [];
  for (let i = 0; i < slots.length; i += per) {
    const chunk = slots.slice(i, i + per);
    /* 即使一整组都是空位也要保留：固定机位分组必须让“第 3 组”
       始终对应 23–33，后面有人上线才能原地补进来。 */
    out.push({ id: `g${out.length + 1}`, members: chunk });
  }
  return out;
}

/** 把后来上线的学生补进固定机位里的空位。
 *
 * 关键场景：分组时 22 号不在，组里留下 hole(22)；之后 22 号登记上线，
 * 这里把 hole(22) 原地替换成真实学生，**不重排、不重建其它组**，
 * 老师手动调过的分组也不会丢。
 */
export function syncGroupsWithSeats(
  groups: Group[],
  list: TeacherStudent[],
): Group[] {
  if (!groups.length) return groups;
  const byKey = new Map(list.map((s) => [keyOf(s), s]));
  const bySeat = new Map<number, TeacherStudent[]>();
  for (const s of list) {
    const n = seatOf(s.ip).no;
    if (n < 1 || n >= 999) continue;
    const arr = bySeat.get(n);
    if (arr) arr.push(s);
    else bySeat.set(n, [s]);
  }
  const used = new Set<string>();
  for (const g of groups) {
    for (const k of g.members) if (!isHole(k) && byKey.has(k)) used.add(k);
  }

  let changed = false;
  const next = groups.map((g) => ({ ...g, members: [...g.members] }));

  /* 1) 空位 → 真实学生：只替换对应机号的 hole，位置不变 */
  for (const g of next) {
    for (let i = 0; i < g.members.length; i += 1) {
      const k = g.members[i];
      const seat = holeSeatOf(k);
      if (seat === null) continue;
      const candidate = (bySeat.get(seat) || []).find((s) => !used.has(keyOf(s)));
      if (!candidate) continue;
      g.members[i] = keyOf(candidate);
      used.add(keyOf(candidate));
      changed = true;
    }
  }

  /* 2) 极端情况：分组数据里没有这个机位的 hole（老数据/手动删过），
        按组内机号范围把人插进去，仍然不重建整组。 */
  for (const [seat, arr] of bySeat) {
    for (const s of arr) {
      const k = keyOf(s);
      if (used.has(k)) continue;
      const target = next.find((g) => {
        const nums = g.members
          .map((m) => holeSeatOf(m) ?? seatNoOf(m, byKey))
          .filter((n) => n >= 1 && n < 999);
        return nums.length > 0 && Math.min(...nums) <= seat && seat <= Math.max(...nums);
      });
      if (!target) continue;
      const at = target.members.findIndex((m) => (holeSeatOf(m) ?? seatNoOf(m, byKey)) > seat);
      target.members.splice(at < 0 ? target.members.length : at, 0, k);
      used.add(k);
      changed = true;
    }
  }

  return changed ? next : groups;
}

/* ---------------------------------------------------------------- 组件 */

export default function GroupBoard({
  list,
  callOf,
  groups,
  mode,
  onChange,
  onOpen,
  onRestore,
  canUndo,
  onUndo,
  onPushGroup,
  onReviewGroup,
  deductOf,
  onDeduct,
}: Props) {
  const byKey = useMemo(() => new Map(list.map((s) => [keyOf(s), s])), [list]);
  const [memberFilter, setMemberFilter] = useState<MemberFilter>("all");
  const filterActive = memberFilter !== "all";
  const memberCounts = useMemo(() => {
    const m: Record<MemberFilter, number> = {
      all: 0,
      not_started: 0,
      working: 0,
      all_submitted: 0,
      full: 0,
      expired: 0,
    };
    for (const g of groups) {
      for (const k of g.members) {
        if (isHole(k)) continue;
        const s = byKey.get(k);
        const state = s ? assignProgressOf(s).state : "none";
        if (state !== "none") {
          m[state] += 1;
          m.all += 1;
        }
      }
    }
    return m;
  }, [groups, byKey]);
  const hasAssign = memberCounts.all > 0;
  useEffect(() => {
    if (!hasAssign && memberFilter !== "all") setMemberFilter("all");
  }, [hasAssign, memberFilter]);

  /* 组间排序 + 组内排序都在渲染层做：数据里存的只是"谁在哪组"。
   *
   * ★ 两种模式两套口径（4.1.6 修）：
   *   · 按机号顺序（默认）：组内按机号升序；组序沿用 g1、g2… 的生成顺序，
   *     也就是机号区间从小到大 —— 不会出现"第 4 组全是 5x 号、第 5 组全是 4x 号"
   *     这种看着像分错了的画面。
   *   · 蛇形均衡：组内、组间都按正确率降序，用来做水平接近的对抗分组。 */
  const view = useMemo(() => {
    const rows = groups.map((g) => {
      const members =
        mode === "sequential" ? sortMembersBySeat(g.members, byKey) : sortMembers(g.members, byKey);
      const { rate, graded } = groupRate(members, byKey);
      return { ...g, members, rate, graded };
    });

    /* 手动调整过任一组后固定组序：否则蛇形模式会按正确率重排，
       老师刚记住的“第 3 组”可能因为一次拖人变成“第 2 组”。 */
    if (mode === "sequential" || groups.some((g) => g.manual)) {
      return rows;
    }
    return rows.sort((a, b) => {
      /* 未交卷的组（rate=null）永远排最后，别和 "0%" 混在一起 */
      if (a.rate === null && b.rate === null) return b.members.length - a.members.length;
      if (a.rate === null) return 1;
      if (b.rate === null) return -1;
      return b.rate - a.rate;
    });
  }, [groups, byKey, mode]);

  /* 课堂表现 + 综合分：每组 10 分底，一人扣分全组连坐 */
  const scored = useMemo(() => {
    const arr = view.map((g) => {
      const deduct = deductOf?.get(g.id) ?? 0;
      const score10 = Math.max(0, 10 - deduct);
      const perf = score10 * 10;
      const r100 = g.rate === null ? null : Math.round(g.rate * 1000) / 10;
      const comp = r100 === null ? perf : r100 * 0.5 + perf * 0.5;
      return { id: g.id, deduct, score10, perf, r100, comp };
    });
    /* 竞赛式并列名次（1,1,3）：同分同名次。
       表现分都是 10 分的组必须都显示"第 1"，不能被依次标成 1~10 ——
       否则老师会读成"这组被扣了很多分"。 */
    const rankBy = (key: "comp" | "r100" | "perf") => {
      const val = (i: number) => arr[i][key] ?? -1;
      const order = arr
        .map((_, i) => i)
        .sort((a, b) => val(b) - val(a) || a - b);
      const m = new Map<string, number>();
      let prev = Number.NaN;
      let prevRank = 0;
      order.forEach((i, pos) => {
        const v = val(i);
        const rank = Math.abs(v - prev) < 1e-9 ? prevRank : pos + 1;
        m.set(arr[i].id, rank);
        prev = v;
        prevRank = rank;
      });
      return m;
    };
    return {
      byId: new Map(arr.map((x) => [x.id, x])),
      rankAll: rankBy("comp"),
      rankRate: rankBy("r100"),
      rankPerf: rankBy("perf"),
    };
  }, [view, deductOf]);


  const wrapRef = useRef<HTMLDivElement>(null);
  const groupRefs = useRef(new Map<string, HTMLElement>());
  const [drag, setDrag] = useState<DragState | null>(null);
  const [drop, setDrop] = useState<DropState>(null);
  /* 刚变过的组：组头闪一下 800ms，提示"这组的人数/正确率刚更新" */
  const [flashId, setFlashId] = useState<string | null>(null);

  const meta = useRef<{
    key: string;
    student: TeacherStudent;
    fromGroup: string;
    startX: number;
    startY: number;
    grabX: number;
    grabY: number;
    w: number;
    moved: boolean;
  } | null>(null);

  /* ★★ 拖拽为什么"松手不生效"（4.1.3 之后的回归）：
   *   pointermove / pointerup 是在 onDown 那一刻注册到 window 上的，
   *   注册进去的是**当时那次渲染的闭包** —— 那时 drop 还是 null。
   *   之后 onMove 里 setDrop 虽然更新了状态，但挂在 window 上的 onUp
   *   读的仍然是旧闭包里的 drop=null，于是"拖了半天，松手什么也没发生"。
   *
   *   修法：window 上挂**稳定函数**（依赖为空），内部通过 ref 调用最新一次
   *   渲染的 onMove / onUp；同时 drop 额外镜像到 dropRef，
   *   避免"状态更新还没提交就松手"这种时序空档。
   */
  const moveRef = useRef<(e: PointerEvent) => void>(() => {});
  const upRef = useRef<() => void>(() => {});
  const dropRef = useRef<DropState>(null);
  const onWindowMove = useCallback((e: PointerEvent) => moveRef.current(e), []);
  const onWindowUp = useCallback(() => upRef.current(), []);

  useEffect(() => {
    if (!flashId) return;
    const t = window.setTimeout(() => setFlashId(null), 850);
    return () => window.clearTimeout(t);
  }, [flashId]);

  const finish = useCallback(() => {
    meta.current = null;
    setDrag(null);
    setDrop(null);
    dropRef.current = null;
    document.body.style.overflow = "";
  }, []);

  /** 指针落在哪一组的哪个位置（按组框矩形 + 组内卡片中线判断） */
  const hitTest = useCallback(
    (x: number, y: number): DropState => {
      let found: { groupId: string; index: number } | null = null;
      for (const [id, el] of groupRefs.current) {
        const r = el.getBoundingClientRect();
        /* 左右各放宽 24px、上下放宽 16px，靠近组框边缘也能接住 —— 
           不然老师必须精准落在框内，拖起来很别扭 */
        if (x < r.left - 24 || x > r.right + 24 || y < r.top - 16 || y > r.bottom + 16) continue;
        const cards = Array.from(el.querySelectorAll<HTMLElement>("[data-member]"));
        let index = cards.length;
        for (let i = 0; i < cards.length; i += 1) {
          const cr = cards[i].getBoundingClientRect();
          if (y < cr.top + cr.height / 2) {
            index = i;
            break;
          }
        }
        found = { groupId: id, index };
        break;
      }
      return found;
    },
    [],
  );

  const onMove = useCallback(
    (e: PointerEvent) => {
      const m = meta.current;
      if (!m) return;
      if (!m.moved && Math.hypot(e.clientX - m.startX, e.clientY - m.startY) < DRAG_THRESHOLD)
        return;
      if (!m.moved) {
        m.moved = true;
        document.body.style.overflow = "hidden";
      }
      setDrag({ key: m.key, x: e.clientX - m.grabX, y: e.clientY - m.grabY, w: m.w });
      const hit = hitTest(e.clientX, e.clientY);
      dropRef.current = hit;
      setDrop(hit);
    },
    [hitTest],
  );

  const onUp = useCallback(() => {
    const m = meta.current;
    const target = dropRef.current;
    if (!m) return;

    if (!m.moved) {
      const s = m.student;
      finish();
      onOpen(s);
      return;
    }

    if (target && byKey.has(m.key)) {
      const next = groups.map((g) => ({
        ...g,
        members: g.members.filter((k) => k !== m.key),
      }));
      const g = next.find((x) => x.id === target.groupId);
      if (g) {
        g.members.splice(Math.max(0, Math.min(target.index, g.members.length)), 0, m.key);
        g.manual = true;
      }
      /* 只剩空座位的组直接移除：它已经没有学生了，
         留一个"只有虚线卡"的框会让人以为这组还在 */
      const cleaned = next.filter((x) => x.members.some((k) => !isHole(k)));
      onChange(cleaned, { manual: true });
      setFlashId(target.groupId);
    }
    finish();
  }, [groups, byKey, onChange, finish, onOpen]);

  /* 每帧把最新闭包塞进 ref —— window 上挂的是稳定函数，永远调到最新逻辑 */
  moveRef.current = onMove;
  upRef.current = onUp;

  const onDown = (e: React.PointerEvent, s: TeacherStudent, groupId: string) => {
    if (e.button !== 0) return;
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    meta.current = {
      key: keyOf(s),
      student: s,
      fromGroup: groupId,
      startX: e.clientX,
      startY: e.clientY,
      grabX: e.clientX - rect.left,
      grabY: e.clientY - rect.top,
      w: rect.width,
      moved: false,
    };
    window.addEventListener("pointermove", onWindowMove);
    window.addEventListener("pointerup", onWindowUp);
    window.addEventListener("pointercancel", onWindowUp);
  };

  /* Esc 取消：不落地，直接回原位 */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!meta.current || e.key !== "Escape") return;
      window.removeEventListener("pointermove", onWindowMove);
      window.removeEventListener("pointerup", onWindowUp);
      window.removeEventListener("pointercancel", onWindowUp);
      finish();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onWindowMove, onWindowUp, finish]);

  useEffect(
    () => () => {
      window.removeEventListener("pointermove", onWindowMove);
      window.removeEventListener("pointerup", onWindowUp);
      window.removeEventListener("pointercancel", onWindowUp);
      document.body.style.overflow = "";
    },
    [onWindowMove, onWindowUp],
  );

  /* 拖动预览：落点组的人数与正确率，按"已经把人放进去"算 */
  const previewOf = (g: Group) => {
    if (!drag || !drop || drop.groupId !== g.id) return null;
    if (meta.current?.fromGroup === g.id) return null;
    const members = g.members.filter((k) => k !== drag.key);
    members.splice(Math.max(0, Math.min(drop.index, members.length)), 0, drag.key);
    const { rate } = groupRate(members, byKey);
    /* 人数按**机位**算（空座占名额）：拖动预览也要跟组头同一个口径，
       否则拖一下人数从 11 跳到 9，老师会以为拖丢了人 */
    return { count: members.length, holes: members.filter(isHole).length, rate };
  };

  const hasManual = view.some((g) => g.manual);
  if (view.length === 0) {
    return (
      <Empty
        compact
        title="还没有可分组的学生"
        hint="先把「只看当前在线」关掉，或者等学生端连上来"
      />
    );
  }

  return (
    <div className="relative">
      {/* 分组工具条：每组人数 / 分配方式 / 自动分组 / 撤销 */}
      <div className="mb-3 flex flex-wrap items-center gap-2 text-[12px] text-ink-sub">
        <span className="text-ink-faint">
          共{" "}
          {groups.reduce((n, g) => n + g.members.filter((k) => !isHole(k)).length, 0)} 人 ·{" "}
          {groups.reduce((n, g) => n + g.members.length, 0)} 机位 · {view.length} 组
        </span>
        <span className="text-line-strong">|</span>
        <span>
          {mode === "sequential"
            ? "按机号顺序分组：每组按机位切块（空机位占名额），组内按机号排"
            : "组头 = 组内已交卷学生的平均正确率；组间、组内都按正确率降序"}
        </span>
        <button
          type="button"
          onClick={onUndo}
          disabled={!canUndo}
          title="撤销上一次分组调整（Ctrl+Z）"
          className={cn(
            "ml-auto rounded-[8px] border px-2.5 py-1 transition-colors dur-fast",
            canUndo
              ? "border-line bg-card text-ink-sub hover:bg-card-alt"
              : "cursor-not-allowed border-line/60 text-ink-faint opacity-60",
          )}
        >
          撤销
        </button>
        {hasManual ? (
          <button
            type="button"
            onClick={onRestore}
            title="清掉手动调整，按当前参数重新自动分组"
            className="rounded-[8px] border border-line bg-card px-2.5 py-1 text-ink-sub transition-colors dur-fast hover:bg-card-alt"
          >
            恢复自动分组
          </button>
        ) : null}
      </div>

      {hasAssign ? (
        <div
          className="mb-2 flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="按成员本轮下发状态筛选"
          title="只筛选成员卡，不改变分组结构；筛选中暂停拖拽"
        >
          <span className="shrink-0 text-[11px] text-ink-faint">成员状态</span>
          {MEMBER_FILTERS.map((f) => {
            const n = memberCounts[f.key];
            const active = memberFilter === f.key;
            const empty = f.key !== "all" && n === 0;
            return (
              <button
                key={f.key}
                type="button"
                aria-pressed={active}
                disabled={empty && !active}
                onClick={() => {
                  if (active && f.key !== "all") setMemberFilter("all");
                  else setMemberFilter(f.key);
                }}
                className={cn(
                  "h-6 shrink-0 rounded-full border px-2 text-[11px] font-medium transition-[background-color,border-color,color,opacity] duration-150",
                  active
                    ? cn(f.active, "font-semibold shadow-sm")
                    : "border-line bg-card text-ink-sub hover:border-brand/40 hover:text-ink",
                  empty && !active && "cursor-not-allowed opacity-40",
                )}
              >
                {f.label}
                <span className="tnum ml-1 font-normal opacity-70">{n}</span>
              </button>
            );
          })}
          {filterActive ? (
            <span className="ml-1 text-[10px] text-warn">筛选中 · 拖拽暂停</span>
          ) : null}
        </div>
      ) : null}

      <div
        ref={wrapRef}
        className="grid grid-cols-[repeat(auto-fill,minmax(232px,1fr))] items-start gap-2.5"
      >
        {view.map((g, gi) => {
          const preview = previewOf(g);
          /* 组头人数 = 机位数（空座占名额），与「每组 N 人」设置同一个口径 */
          const visibleMembers = filterActive
            ? g.members.filter((k) => {
                if (isHole(k)) return false;
                const member = byKey.get(k);
                return !!member && assignProgressOf(member).state === memberFilter;
              })
            : g.members;
          const count = preview?.count ?? (filterActive ? visibleMembers.length : g.members.length);
          const holes = preview?.holes ?? (filterActive ? 0 : g.members.filter((k) => isHole(k)).length);
          const rate = preview
            ? preview.rate
            : filterActive
              ? groupRate(visibleMembers, byKey).rate
              : g.rate;
          const online = g.members.filter((k) => byKey.get(k)?.online).length;
          const help = g.members.filter((k) => {
            const c = callOf.get(k);
            return c?.src === "student" && c.kind === "help" && c.state === "open";
          }).length;
          const drops = drop?.groupId === g.id;
          const pct = rate === null ? null : Math.round(rate * 100);

          return (
            <section
              key={g.id}
              ref={(el) => {
                if (el) groupRefs.current.set(g.id, el);
                else groupRefs.current.delete(g.id);
              }}
              className={cn(
                "group relative rounded-[12px] border bg-card-alt/40 p-2 transition-[border-color,box-shadow,background-color] dur-fast",
                drops ? "border-brand/60 bg-brand-soft/25" : "border-line",
                flashId === g.id && "anim-group-flash",
              )}
            >
              {/* 组动作：常驻在组头下方，不再依赖 hover（触摸屏/键盘也能用） */}
              {(onPushGroup || onReviewGroup) ? (
                <div className="mb-1 flex justify-end gap-1">
                  {onPushGroup ? (
                    <button
                      type="button"
                      title="把本组信息（人数、整体正确率）发到组内学生端"
                      onClick={() =>
                        onPushGroup({
                          id: g.id,
                          index: gi + 1,
                          name: `第 ${gi + 1} 组`,
                          members: g.members,
                          rate,
                          count,
                        })
                      }
                      className="rounded-[6px] border border-line bg-card px-2 py-0.5 text-[10.5px] text-ink-sub transition-colors hover:border-brand/40 hover:bg-brand-soft hover:text-brand-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                    >
                      下发组信息
                    </button>
                  ) : null}
                  {onReviewGroup ? (
                    <button
                      type="button"
                      title="给本组每个学生写评价（等级 + 一句话，可下发）"
                      onClick={() =>
                        onReviewGroup({
                          id: g.id,
                          index: gi + 1,
                          name: `第 ${gi + 1} 组`,
                          members: g.members,
                          rate,
                          count,
                        })
                      }
                      className="rounded-[6px] border border-line bg-card px-2 py-0.5 text-[10.5px] text-ink-sub transition-colors hover:border-brand/40 hover:bg-brand-soft hover:text-brand-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                    >
                      评价全组
                    </button>
                  ) : null}
                </div>
              ) : null}
              {/* ---------------- 组头（压缩成两行：组名/人数/正确率 + 细进度条） ---------------- */}
              <header className="mb-1.5 rounded-[8px] bg-card px-2 py-1.5 shadow-[0_1px_2px_rgba(27,34,51,.04)]">
                <div className="flex items-baseline gap-1.5">
                  <span className="shrink-0 truncate text-[12px] font-semibold">
                    第 {gi + 1} 组
                  </span>
                  <span
                    className="tnum shrink-0 text-[11px] text-ink-faint"
                    title={`${count} 个机位${holes ? `，其中 ${holes} 个空位` : ""}`}
                  >
                    {count} 机位
                    {holes ? (
                      <b className="ml-0.5 font-normal opacity-70">空{holes}</b>
                    ) : null}
                  </span>
                  {g.manual ? (
                    <span className="shrink-0 rounded-full bg-warn-soft px-1.5 text-[11px] font-medium text-warn">
                      手动
                    </span>
                  ) : null}
                  <span className="tnum ml-auto shrink-0 text-[15px] font-semibold leading-none text-brand">
                    {scored.rankAll.get(g.id) ?? "—"}
                  </span>
                  <span className="shrink-0 text-[11px] leading-none text-ink-faint">
                    / {view.length} 综合
                  </span>
                </div>
                <div
                  className="mt-1 flex items-center gap-1 text-[11px] text-ink-faint"
                  title={`正确率第 ${scored.rankRate.get(g.id) ?? "—"} · 表现分第 ${scored.rankPerf.get(g.id) ?? "—"}`}
                >
                  <span className="tnum">正确率 {pct === null ? "—" : `${pct}%`}</span>
                  <span className="text-line-strong">·</span>
                  <span className="tnum">表现 {scored.byId.get(g.id)?.score10 ?? 10} 分</span>
                  {scored.byId.get(g.id)?.deduct ? (
                    <span className="tnum ml-auto text-danger">
                      -{scored.byId.get(g.id)?.deduct}
                    </span>
                  ) : null}
                </div>
                <div className="mt-1 h-[3px] w-full overflow-hidden rounded-full bg-line">
                  <div
                    className={cn(
                      "h-full rounded-full transition-[width] dur-data",
                      pct === null ? "bg-line" : pct >= 85 ? "bg-ok" : pct >= 60 ? "bg-brand" : "bg-warn",
                    )}
                    style={{ width: `${pct ?? 0}%` }}
                  />
                </div>
              </header>

              {/* ---------------- 成员 ---------------- */}
              <div className="flex flex-col gap-1">
                {filterActive && visibleMembers.length === 0 ? (
                  <div className="py-2 text-center text-[10.5px] text-ink-faint">本组没有匹配成员</div>
                ) : null}
                {visibleMembers.map((k, mi) => {
                  const showLine = drops && drop?.index === mi;

                  /* 空座位：只占位，不可拖、不可点、不可扣分 */
                  const holeSeat = holeSeatOf(k);
                  if (holeSeat !== null) {
                    return (
                      <div key={k} data-hole>
                        {showLine ? (
                          <div className="mb-1 h-[2px] rounded-full bg-brand shadow-[0_0_0_3px_rgba(59,130,246,.15)]" />
                        ) : null}
                        <SeatHoleCard seat={holeSeat} />
                      </div>
                    );
                  }

                  const s = byKey.get(k);
                  if (!s) return null;
                  return (
                    <div key={k} data-member className="group/card relative">
                      {showLine ? (
                        <div className="mb-1 h-[2px] rounded-full bg-brand shadow-[0_0_0_3px_rgba(59,130,246,.15)]" />
                      ) : null}
                      <div
                        onPointerDown={filterActive ? undefined : (e) => onDown(e, s, g.id)}
                        className={cn(
                          "touch-none",
                          filterActive && "cursor-default",
                          drag?.key === k && "opacity-30",
                        )}
                      >
                        <GroupMemberCard
                          s={s}
                          call={callOf.get(k)}
                          dragging={drag?.key === k}
                          manual={!!g.manual}
                        />
                      </div>
                      {onDeduct && !drag ? (
                        <button
                          type="button"
                          title="课堂扣分（全组连坐）"
                          onPointerDown={(e) => e.stopPropagation()}
                          onClick={(e) => {
                            e.stopPropagation();
                            onDeduct(s, g.id);
                          }}
                          className="absolute right-1 top-1/2 hidden h-4 w-4 -translate-y-1/2 items-center justify-center rounded-[4px] border border-danger/45 bg-card text-[11px] font-semibold leading-none text-danger group-hover/card:flex"
                        >
                          −
                        </button>
                      ) : null}
                    </div>
                  );
                })}
                {/* 拖到组尾：最后一条插入线 */}
                {drops && drop?.index === g.members.length ? (
                  <div className="h-[2px] rounded-full bg-brand shadow-[0_0_0_3px_rgba(59,130,246,.15)]" />
                ) : null}
              </div>
            </section>
          );
        })}
      </div>

      {/* 拖动浮层：跟手，松手落到组内再重排 */}
      {drag
        ? (() => {
            const s = byKey.get(drag.key);
            if (!s) return null;
            return (
              <div
                className="pointer-events-none fixed z-50"
                style={{
                  left: 0,
                  top: 0,
                  width: drag.w,
                  transform: `translate3d(${drag.x}px, ${drag.y}px, 0) rotate(-1.2deg)`,
                }}
              >
                <GroupMemberCard s={s} call={callOf.get(drag.key)} dragging />
              </div>
            );
          })()
        : null}
    </div>
  );
}

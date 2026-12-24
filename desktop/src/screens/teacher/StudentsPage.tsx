/* 学生页（定稿 T02 网格 / T03 列表 / T08 分组 / T09 手动调整）
 *
 * 三种视图共用一份数据（内核 /api/teacher/students 给一次就够）：
 *   · 网格：机位卡（左色带 + 班级/姓名/机号 + 题号/得分 + 得分率色条 + 在线/次数），
 *           按不可见槽位摆放，支持按住拖动 + 松手吸附（见 students/GridBoard）；
 *   · 列表：原来的名单表格，双击开详情（老师核对数据用，比卡片多"用时"一列）；
 *   · 分组：每组一个框体，组头是组总体正确率，支持自动分组/手动拖拽（见 students/GroupBoard）。
 *
 * 排序与"只看在线"对三种视图都生效；网格里的手动顺序会覆盖排序结果，
 * 一直到老师重新选择排序方式为止（切换排序 = 明确要重排，清掉手动顺序）。
 *
 * ★ 手动顺序与分组结果存在**内核**（flags 表的 students_layout，
 *   GET/POST /api/teacher/layout）：老师按座位摆好卡片、分好组，
 *   第二天开机、关掉界面再进来都还在。localStorage 只作内核没连上时的兜底
 *   —— 所以下面读取顺序是「内核优先，读不到用本地」。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Select, Switch, TextArea, TextInput } from "@/components/ui/kit";
import { Tooltip } from "@/components/ui/feedback";
import { useToast } from "@/components/ui/feedback";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useToggleFlag } from "@/lib/useToggleFlag";
/* ★ 7.2.0：不再 import RosterDrawer —— 名单入口已迁到「设置 → 学生名单」 */
import Modal from "@/components/Modal";
import { BellIcon } from "@/components/icons";
import type { RosterOrphan, RosterRow, TeacherDeduction } from "@/lib/apiTeacher";
import { teacherApi } from "@/lib/teacherApi";
import type { TeacherCall, TeacherStudent } from "@/lib/apiTeacher";
import { useLiveEvents } from "@/lib/live";
import GridBoard from "@/components/teacher/students/GridBoard";
import GroupBoard, { buildGroups, syncGroupsWithSeats, type Group, type GroupAction } from "@/components/teacher/students/GroupBoard";
import { assignProgressOf, callStateOf, fmtDur, isHole, keyOf, seatInfoOf, type AssignState } from "@/components/teacher/students/StuCard";
import Empty from "@/components/ui/Empty";

/* ★ 5.5.0：列表视图下线，分组视图回归本页 —— 只剩 网格 / 分组 两个视图。
   分组原本是独立页签（GroupPage 只有 31 行：<StudentsPage forceView="group" />），
   合并后 GroupBoard(897 行) 原样复用，只是换了个入口。 */
type View = "grid" | "group";
type SortKey = "seat" | "name" | "rate" | "count" | "time";
type AssignFilter = "all" | Exclude<AssignState, "none">;

const ASSIGN_FILTERS: { key: AssignFilter; label: string; active: string }[] = [
  { key: "all", label: "全部", active: "border-brand/40 bg-brand-soft text-brand-dark" },
  { key: "not_started", label: "未开始", active: "border-line-strong bg-card-alt text-ink" },
  { key: "working", label: "作答中", active: "border-brand/40 bg-brand-soft text-brand-dark" },
  { key: "all_submitted", label: "已交齐", active: "border-warn/40 bg-warn-soft text-warn" },
  { key: "full", label: "已全对", active: "border-ok/40 bg-ok-soft text-ok" },
  { key: "expired", label: "已截止", active: "border-danger/40 bg-danger-soft text-danger" },
];


const VIEWS: { key: View; label: string }[] = [
  { key: "grid", label: "网格" },
  { key: "group", label: "分组" },
];

const ORDER_KEY = "xk.stuorder.v1";
const GROUP_SIZE_KEY = "xk.groupsize.v1";
const GROUP_MODE_KEY = "xk.groupmode.v1";
const GROUP_UNDO_KEY = "xk.groupundo.v1";

function loadOrder(): string[] {
  try {
    const raw = localStorage.getItem(ORDER_KEY);
    const arr = raw ? (JSON.parse(raw) as unknown) : null;
    return Array.isArray(arr) ? (arr.filter((x) => typeof x === "string") as string[]) : [];
  } catch {
    return [];
  }
}

function saveOrder(v: string[]) {
  try {
    localStorage.setItem(ORDER_KEY, JSON.stringify(v.slice(0, 400)));
  } catch {
    /* 存储不可用就只保留内存态 */
  }
}

function loadGroupUndo(): Group[][] {
  try {
    const raw = localStorage.getItem(GROUP_UNDO_KEY);
    const arr = raw ? (JSON.parse(raw) as unknown) : null;
    if (!Array.isArray(arr)) return [];
    return arr
      .filter(Array.isArray)
      .map((snap) => (snap as unknown[])
        .filter((g): g is Group => !!g && typeof g === "object" && Array.isArray((g as Group).members))
        .map((g) => ({ id: String(g.id || ""), members: g.members.map(String), manual: !!g.manual })))
      .filter((snap) => snap.length > 0)
      .slice(-5);
  } catch {
    return [];
  }
}

function saveGroupUndo(v: Group[][]) {
  try {
    localStorage.setItem(GROUP_UNDO_KEY, JSON.stringify(v.slice(-5)));
  } catch {
    /* 存储不可用就只保留内存态 */
  }
}

function loadNumber(key: string, fallback: number): number {
  try {
    const n = Number(localStorage.getItem(key));
    return Number.isFinite(n) && n > 0 ? n : fallback;
  } catch {
    return fallback;
  }
}

/** 机号排序键：纯数字按大小，没填的排最后（同 RosterPage.seatRank）。 */
function seatRank(seat: string): number {
  const s = String(seat || "").trim();
  if (!s) return 99999;
  const n = Number(s);
  return Number.isFinite(n) ? n : 9999;
}

export default function StudentsPage({
  students,
  calls,
  loading,
  onOpenStudent,
  goal = 0,
  autoGoal = true,
  unsignedSeats = [],
  seatMax = 0,
  onGoalChange,
  /** 卡片上做完一个动作后请父级刷一次数据 */
  onRefresh,
  /** 当前班级（名单抽屉默认落到这个班） */
  klass = "",
  /** ★ 5.5.3：发礼包抽屉提升到主框架（唯一入口），这里只要回调 */
  onOpenReward,
}: {
  students: TeacherStudent[];
  calls: TeacherCall[];
  loading: boolean;
  onOpenStudent: (s: TeacherStudent) => void;
  /** ★ 4.3.3 本堂达标线（0 = 未上课，不显示达标相关控件） */
  goal?: number;
  autoGoal?: boolean;
  /** 机号范围里没签到的机位（未签到，不算未达标） */
  unsignedSeats?: number[];
  /** 本堂配置的最大机号；0 = 默认 54 个机位 */
  seatMax?: number;
  onGoalChange?: (n: number | "auto") => void;
  onRefresh?: () => void;
  klass?: string;
  onOpenReward?: () => void;
}) {
  const [view, setView] = useState<View>(() => {
    /* ?view=grid|group：回归/截图用的直达钩子（同 ?page= 的惯例） */
    try {
      const v = new URLSearchParams(window.location.search).get("view");
      if (v === "grid" || v === "group") return v;
    } catch {
      /* ignore */
    }
    return "grid";
  });
  const [sort, setSort] = useState<SortKey>("seat");
  /* ★ 7.2.2：学生页两个按钮各归各位 ——
     · 「未登记」= 花名册里有、本堂还没在学生端登记的人（看谁没来上课；数据来自 /roster 的 registered）；
     · 「名单外」= 本堂作答/在线了、但花名册里没有的人（7.2.0 错把这一批挂成了「未登记」）。
     名单维护本身仍在 设置 → 学生名单。 */
  const [missOpen, setMissOpen] = useState(false);
  const [missRows, setMissRows] = useState<RosterRow[]>([]);
  const [missTotal, setMissTotal] = useState(0);
  const [missBusy, setMissBusy] = useState(false);
  const [orphanOpen, setOrphanOpen] = useState(false);
  const [orphans, setOrphans] = useState<RosterOrphan[]>([]);
  const [orphanBusy, setOrphanBusy] = useState("");
  const [onlyOnline, setOnlyOnline] = useState(false);
  /** 4.3.3 只看本堂未达标（零作答 + 做得少），课中才有效 */
  const [onlyBelow, setOnlyBelow] = useState(false);
  /** 5.2.2 本轮下发状态筛选：与「只看在线 / 只看未达标」叠加，不互斥 */
  const [assignFilter, setAssignFilter] = useState<AssignFilter>("all");

  /* 网格手动顺序（拖动结果） */
  const [order, setOrder] = useState<string[]>(() => loadOrder());
  useEffect(() => saveOrder(order), [order]);

  /* 分组参数 */
  const [groupSize, setGroupSize] = useState<number>(() => loadNumber(GROUP_SIZE_KEY, 6));
  /* ★ 默认「按机号顺序」而不是蛇形均衡：
     机房里老师是按座位分组的（1~12 号一组、13~24 号一组…），
     默认蛇形会按正确率把人打散，组间机号区间交错 —— 老师一眼看过去像"分错了"。
     要按水平均匀分组时，工具条上切「蛇形均衡」即可。 */
  const [assignMode, setAssignMode] = useState<"sequential" | "snake">(() => {
    try {
      return localStorage.getItem(GROUP_MODE_KEY) === "snake" ? "snake" : "sequential";
    } catch {
      return "sequential";
    }
  });
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [undoStack, setUndoStack] = useState<Group[][]>(() => loadGroupUndo());
  useEffect(() => saveGroupUndo(undoStack), [undoStack]);

  /* ---------------- 课堂扣分（只扣分，一人扣分全组连坐） ---------------- */
  const [deductions, setDeductions] = useState<TeacherDeduction[]>([]);

  /* 小组竞赛（L2 开始/结束竞赛）：开着学生端右栏才出现，关掉即恢复原样。
     两个开关都走 lib/useToggleFlag（本地真源 + 乐观更新 + 回包确认 + 失败回滚），
     与宠物权限开关共用一份实现，不再各写一套。 */
  const groupModeFlag = useToggleFlag(false, (next) => teacherApi.setGroupMode(next));
  const raceFlag = useToggleFlag(false, (next) => teacherApi.setGroupRace(next));
  /* 开关的操作回执（4 秒后自动消失，不占地方） */
  const [raceMsg, setRaceMsg] = useState("");
  const [groupModeMsg, setGroupModeMsg] = useState("");
  /* 兼容旧引用：读值走 flag.on，外部同步（WS 事件 / 首次读盘）走 flag.sync */
  const groupMode = groupModeFlag.on;
  const groupModeBusy = groupModeFlag.busy;
  const setGroupMode = (v: boolean) => groupModeFlag.sync(v);
  const raceOn = raceFlag.on;
  const raceBusy = raceFlag.busy;
  const setRaceOn = (v: boolean) => raceFlag.sync(v);
  const [groupsDirty, setGroupsDirty] = useState(false);
  const [reviewGroup, setReviewGroup] = useState<GroupAction | null>(null);
  const [reviewLevel, setReviewLevel] = useState("");
  const [reviewText, setReviewText] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);
  const [deductTarget, setDeductTarget] = useState<{ s: TeacherStudent; group: string } | null>(
    null,
  );
  const [customReason, setCustomReason] = useState("");
  const [customDelta, setCustomDelta] = useState("1");
  /* ★ 审计 P0：扣分是写流水的不可逆操作，弹窗在成功前不关闭。
     没有忙碌态时连点同一预设会记多笔分，撤销也只能撤最后一笔 —— 这里做提交互斥。 */
  const [deductBusy, setDeductBusy] = useState(false);

  const loadDeductions = useCallback(async () => {
    try {
      const r = await teacherApi.deductions();
      /* 形状兜底：内核版本较旧 / 返回错误体时 items 可能不是数组，
         直接塞进去会在下面的 for...of 里抛 not iterable，整页白屏 */
      setDeductions(Array.isArray(r?.items) ? r.items : []);
    } catch {
      setDeductions([]);
    }
  }, []);

  /* 进分组视图时拉一次当堂扣分 */
  useEffect(() => {
    if (view === "group") void loadDeductions();
  }, [view, loadDeductions]);

  /* 读一次开关（竞赛 + 分组模式）：学生端靠 WS 实时同步，这里只管老师这一端的初始显示 */
  useEffect(() => {
    void (async () => {
      try {
        const [g, m] = await Promise.all([
          teacherApi.groupRace(),
          teacherApi.groupMode(),
        ]);
        setRaceOn(!!g?.on);
        setGroupMode(!!m?.on);
      } catch {
        setRaceOn(false);
        setGroupMode(false);
      }
    })();
  }, []);

  /* WS 实时同步：别的端改了开关，本端立刻跟上（自己的操作会经内核广播回来，幂等） */
  useLiveEvents((ev) => {
    if (ev.type === "group_mode") setGroupMode(!!ev.on);
    else if (ev.type === "race") setRaceOn(!!ev.on);
  });

  /* 分组模式总开关（两级语义：开模式 ≠ 开竞赛；竞赛要再点一次） */
  const toggleGroupMode = async () => {
    const r = await groupModeFlag.toggle(!groupMode);
    const msg = r.ok
      ? ((r.value as { message?: string })?.message || "")
      : "开关没生效：内核没连上";
    setGroupModeMsg(msg);
    window.setTimeout(() => setGroupModeMsg(""), 4000);
  };

  /* 开始 / 结束竞赛（只在分组模式已开时可点） */
  const toggleRace = async () => {
    const r = await raceFlag.toggle(!raceOn);
    const msg = r.ok
      ? ((r.value as { message?: string })?.message || "")
      : "竞赛开关没生效：内核没连上";
    setRaceMsg(msg);
    window.setTimeout(() => setRaceMsg(""), 4000);
  };

  /** groupId → 累计扣分（连坐：组内所有人的扣分相加） */
  const deductOf = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of Array.isArray(deductions) ? deductions : []) {
      const g = r.group || "";
      if (!g) continue;
      m.set(g, (m.get(g) ?? 0) + (r.delta || 0));
    }
    return m;
  }, [deductions]);

  const toastApi = useToast();

  /* ★ 7.2.2 本堂未登记：花名册里有、本堂还没有在学生端登记的人（没来 / 没开学生端 /
     没填班级姓名）。数据与 设置 → 学生名单 同源：/roster 里每人的 registered。
     课中 30 秒跟一次；上课 / 下课（goal 0↔n）与切换班级时立刻重拉。
     内核没连上就静默（顶栏已经有提示，不必重复打扰）。 */
  const refreshMiss = useCallback(async (showBusy = false) => {
    if (showBusy) setMissBusy(true);
    try {
      const r = await teacherApi.roster(klass || undefined);
      setMissRows(r.rows.filter((x) => x.registered === false));
      setMissTotal(r.rows.length);
    } catch {
      /* ignore */
    } finally {
      if (showBusy) setMissBusy(false);
    }
  }, [klass]);
  useEffect(() => {
    void refreshMiss();
    const t = window.setInterval(() => void refreshMiss(), 30000);
    return () => window.clearInterval(t);
  }, [refreshMiss, goal]);

  /* ★ 7.2.0 名单外：答案已上报、花名册里却没有的人。30 秒跟一次，
     内核没连上就静默（顶栏已经有提示，不必重复打扰）。 */
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const r = await teacherApi.rosterOrphans(klass || undefined);
        if (stop) return;
        setOrphans(
          r.rows.filter((x) => (klass ? x.klass === klass : true) && (x.hasRoster || !klass)),
        );
      } catch {
        /* ignore */
      }
    };
    void tick();
    const t = window.setInterval(tick, 30000);
    return () => { stop = true; window.clearInterval(t); };
  }, [klass]);

  /** 本堂未登记名单：按（全部班级时先班号）机号 → 姓名排 */
  const missSorted = useMemo(() => {
    const kk = (r: RosterRow) => (klass ? "" : (r.klass || "") + "\u0000");
    return [...missRows].sort((a, b) =>
      kk(a).localeCompare(kk(b), "zh", { numeric: true })
      || seatRank(a.seat) - seatRank(b.seat)
      || a.student.localeCompare(b.student, "zh")
      || (a.seq || 0) - (b.seq || 0));
  }, [missRows, klass]);
  /** 课中才有「未登记」可言：没上课 / 已下课归档后不亮数字（否则全班都会算未登记） */
  const inClass = goal > 0;
  const missCount = inClass ? missRows.length : 0;

  /** 把某个名单外的人补进他所在的班 */
  const adoptOrphan = useCallback(
    async (o: RosterOrphan) => {
      setOrphanBusy(o.student);
      try {
        await teacherApi.rosterAdd({ klass: o.klass, student: o.student });
        toastApi.push({ message: `已把「${o.student}」补进 ${o.klass} 班名单`, tone: "ok" });
        setOrphans((prev) =>
          prev.filter((x) => !(x.klass === o.klass && x.student === o.student)),
        );
      } catch (e) {
        toastApi.push({
          message: e instanceof ApiError ? e.message : "补进名单失败",
          tone: "danger",
        });
      } finally {
        setOrphanBusy("");
      }
    },
    [toastApi],
  );

  const submitDeduct = async (reason: string, delta: number) => {
    /* 互斥：忙碌中再点直接丢弃，杜绝连点重复扣分 */
    if (!deductTarget || deductBusy) return;
    setDeductBusy(true);
    /* 原来成功/失败都静默。现在给可撤销 Toast：撤销 = 记一笔反向分，
       两条都留在扣分流水里，老师可查。 */
    const who = deductTarget.s.student;
    const ctx = {
      klass: deductTarget.s.klass,
      student: deductTarget.s.student,
      seat: seatInfoOf(deductTarget.s).text,
      group: deductTarget.group,
    };
    try {
      await teacherApi.deduct({ ...ctx, reason, delta });
      await loadDeductions();
      setDeductTarget(null);
      setCustomReason("");
      setCustomDelta("1");
      toastApi.undo(`${who} ${delta} 分（${reason}）`, async () => {
        try {
          await teacherApi.deduct({ ...ctx, reason: `撤销：${reason}`, delta: -delta });
          await loadDeductions();
        } catch {
          toastApi.push({ message: "撤销没生效，请重试", tone: "danger" });
        }
      });
    } catch {
      toastApi.push({
        message: "扣分没记上（内核没连上？），点「记一笔」重试",
        tone: "danger",
      });
    } finally {
      setDeductBusy(false);
    }
  };

  /* ---------------------------------------------------------------
     布局持久化（内核 GET/POST /api/teacher/layout）
     进页面先问内核要上次的布局：卡片顺序、每组人数、分组方式、手动分好的组。
     读到才覆盖当前状态；读不到（内核没连上）就用上面 localStorage 的兜底。
     ★ hydrated 之前绝不往回写 —— 否则会用默认值把内核里存的那份冲掉。
     --------------------------------------------------------------- */
  const [hydrated, setHydrated] = useState(false);
  /* 从内核读到的分组先挂着：等名单到了、真的进了分组视图再套上。
     名单还没来就套，会得到一堆"名单外的人"，被下面的重建逻辑丢掉。 */
  const [pendingGroups, setPendingGroups] = useState<Group[] | null>(null);
  /* ★ 内核里「当前分组」的镜像：读布局时记下，网格/列表视图保存时原样回填。
     学生页（网格/列表）与「分组」页是同一个 StudentsPage 的两个实例、共用一条
     students_layout 记录；学生页不在分组视图时若把自己 null 的 groups 写回去，
     会把老师在分组页分好的组清空 —— 这里用镜像保住它。 */
  const storedGroupsRef = useRef<Group[]>([]);

  useEffect(() => {
    let alive = true;
    teacherApi
      .layout()
      .then((r) => {
        if (!alive) return;
        const L = r.layout;
        if (!L) return;
        if (L.order && L.order.length) setOrder(L.order);
        if (L.groupSize) setGroupSize(L.groupSize);
        if (L.assignMode) setAssignMode(L.assignMode);
        const gs = (L.groups || [])
          .filter((g) => g && Array.isArray(g.members) && g.members.length > 0)
          .map((g, i) => ({
            id: g.id || `g${i + 1}`,
            members: g.members,
            manual: !!g.manual,
          }));
        if (gs.length) setPendingGroups(gs);
        storedGroupsRef.current = gs;
        /* ?view= 显式指定的以 URL 为准（回归截图用），否则回到上次看的视图。
           ★ 5.5.0：view 现在会跨下课保留（见后端 layout.keep_pref），
             所以老师设成「分组」后，下次打开直接就是分组卡片。 */
        let q = "";
        try {
          q = new URLSearchParams(window.location.search).get("view") || "";
        } catch {
          /* ignore */
        }
        if (!q && L.view) setView(L.view === "group" ? "group" : "grid");
      })
      .catch(() => {
        /* 内核没连上：localStorage 的兜底已经在生效，不报错打扰老师 */
      })
      .finally(() => {
        if (alive) setHydrated(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  /* 布局变了就写回内核。防抖 700ms —— 拖动过程中别一路打请求 */
  useEffect(() => {
    if (!hydrated) return;
    const t = window.setTimeout(() => {
      /* ★ 分组视图才把自己这份 groups 写回；网格视图用内核镜像回填，绝不把分好的组冲掉。 */
      const outGroups = view === "group" ? (groups ?? []) : storedGroupsRef.current;
      void teacherApi
        .saveLayout({
          view,
          order,
          groupSize,
          assignMode,
          groups: outGroups.map((g) => ({
            id: g.id,
            members: g.members,
            manual: g.manual,
          })),
        })
        .then(() => {
          storedGroupsRef.current = outGroups;
        })
        .catch(() => {
          /* 存不上不影响用；同一次运行里 localStorage 还有一份 */
        });
    }, 700);
    return () => window.clearTimeout(t);
  }, [hydrated, view, order, groupSize, assignMode, groups]);

  useEffect(() => {
    try {
      localStorage.setItem(GROUP_SIZE_KEY, String(groupSize));
      localStorage.setItem(GROUP_MODE_KEY, assignMode);
    } catch {
      /* ignore */
    }
  }, [groupSize, assignMode]);

  /** ★ 5.1.3：卡片上点黄铃旁的「×」直接结束呼叫（不必点开抽屉） */
  const closeCall = useCallback(
    async (s: TeacherStudent) => {
      try {
        await teacherApi.call("close", {
          klass: s.klass, student: s.student, host: s.host,
        });
        toastApi.push({ message: `已结束 ${s.student} 的呼叫`, tone: "ok" });
        onRefresh?.();
      } catch (e) {
        toastApi.push({
          message: e instanceof ApiError ? e.message : "结束呼叫失败",
          tone: "warn",
        });
      }
    },
    [onRefresh, toastApi],
  );

  /* 每个学生当前的呼叫 */
  const callOf = useMemo(() => {
    const m = new Map<string, TeacherCall>();
    for (const c of calls) {
      if (!c.student) continue;
      m.set(`${c.klass}\u0000${c.student}`, c);
    }
    return m;
  }, [calls]);

  /* 本轮状态计数：用全班学生算，不跟着"只看在线"缩水 —— 否则按钮上的数字
     会随着另一个筛选跳来跳去，老师没法判断全班还剩多少人没交。 */
  const assignCounts = useMemo(() => {
    const m: Record<AssignFilter, number> = {
      all: students.length,
      not_started: 0,
      working: 0,
      all_submitted: 0,
      full: 0,
      expired: 0,
    };
    for (const s of students) {
      const { state } = assignProgressOf(s);
      if (state !== "none") m[state] += 1;
    }
    return m;
  }, [students]);
  const hasAssign = useMemo(
    () => students.some((s) => {
      const { total, state } = assignProgressOf(s);
      return total > 0 || state === "full";
    }),
    [students],
  );
  useEffect(() => {
    if (!hasAssign && assignFilter !== "all") setAssignFilter("all");
  }, [hasAssign, assignFilter]);

  /* 列表：排序只作用于副本，不改动父组件传进来的数组 */
  const list = useMemo(() => {
    let base = onlyOnline ? students.filter((s) => s.online) : students;
    if (onlyBelow && goal > 0) base = base.filter((s) => s.level !== "ok");
    if (assignFilter !== "all") {
      base = base.filter((s) => assignProgressOf(s).state === assignFilter);
    }
    const arr = base.slice();
    arr.sort((a, b) => {
      switch (sort) {
        case "name":
          return keyOf(a).localeCompare(keyOf(b), "zh-Hans-CN");
        case "rate":
          return b.rate - a.rate || keyOf(a).localeCompare(keyOf(b));
        case "count":
          return b.count - a.count || keyOf(a).localeCompare(keyOf(b));
        case "time":
          return (b.lastSeen || 0) - (a.lastSeen || 0);
        default: {
          /* 按机号（IP 后两位）升序：老师照着座位点名，顺序必须跟座位一致 */
          const sa = seatInfoOf(a);
          const sb = seatInfoOf(b);
          return sa.no - sb.no || keyOf(a).localeCompare(keyOf(b), "zh-Hans-CN");
        }
      }
    });
    return arr;
  }, [students, onlyOnline, onlyBelow, goal, sort, assignFilter]);

  /* ★ 7.0：题库随安装包自带，不再有「未同步」机位标记，渲染直接吃 list。 */
  const listView = list;

  /* ---------------------------------------------------------------
     新提交高亮（定稿：浅蓝底 1.6s 回到白色）
     比对上一轮的「最近题号 + 得分」，变了就是刚交的卷。
     首次加载不闪（否则一进页面整屏都在闪）。
     --------------------------------------------------------------- */
  const prevSig = useRef<Map<string, string> | null>(null);
  const [freshOf, setFreshOf] = useState<Set<string>>(new Set());

  useEffect(() => {
    const sig = new Map<string, string>();
    for (const s of students)
      sig.set(keyOf(s), `${s.lastQid ?? ""}|${s.lastScore}|${s.lastTotal}`);
    const prev = prevSig.current;
    prevSig.current = sig;
    if (!prev) return; // 首次：只记录，不闪

    const changed = new Set<string>();
    for (const [k, v] of sig) {
      const before = prev.get(k);
      if (before !== undefined && before !== v) changed.add(k);
    }
    if (changed.size === 0) return;
    setFreshOf(changed);
    const t = window.setTimeout(() => setFreshOf(new Set()), 1700);
    return () => window.clearTimeout(t);
  }, [students]);

  /* ---------------------------------------------------------------
     分组：进入分组视图时先按当前人数自动分一次
     --------------------------------------------------------------- */
  const listSig = useMemo(() => list.map(keyOf).sort().join("|"), [list]);
  const gridSeats = useMemo(
    () => Math.max(54, seatMax || 0, ...students.map((s) => {
      const no = seatInfoOf(s).no;
      return no >= 1 && no <= 99 ? no : 0;
    })),
    [students, seatMax],
  );

  /* 分组里的空座位（占位卡）不是人，做"名单是否覆盖"的校验时必须排除，
     否则 inGroups.size 永远大于人数 → 每次都判成"名单对不上" →
     老师手调的组会被自动分组冲掉。 */
  const realKeys = useCallback(
    (gs: Group[]) => new Set(gs.flatMap((g) => g.members).filter((k) => !isHole(k))),
    [],
  );

  useEffect(() => {
    if (!hydrated) return;
    if (view !== "group") return;
    /* ★ 必须等布局读完（hydrated）再分：否则名单先到、groupSize 还是
       localStorage 里的旧值，会先用旧人数分一次；等内核里的「每组 11 人」
       到位时本 effect 又不会重跑（依赖里不含 groupSize），分组就停在旧口径上。 */
    if (pendingGroups) {
      /* 内核里存着老师上次分的组：名单能对上就直接用（保住手工调整），
         对不上（换了班 / 转来了新同学）就让自动分组接手，免得有人凭空消失 */
      const pg = pendingGroups;
      setPendingGroups(null);
      const inGroups = realKeys(pg);
      const covers = list.length > 0 && list.every((s) => inGroups.has(keyOf(s)));
      setGroups(
        covers && inGroups.size === list.length
          ? pg
          : buildGroups(list, groupSize, assignMode, seatMax),
      );
      setGroupsDirty(false);
      return;
    }
    setGroups((cur) => {
      /* 已经分过、且当前小组覆盖的人和现在名单一致 → 保留老师的手动调整 */
      if (cur) {
        /* 后来上线的学生优先原地补进 hole（22 号上线 → hole(22) 变真人），
           只有补不进去时才重建，避免冲掉老师手动调过的分组。 */
        const synced = syncGroupsWithSeats(cur, list);
        if (synced !== cur) return synced;
        const inGroups = realKeys(cur);
        const all = list.every((s) => inGroups.has(keyOf(s)));
        if (all && inGroups.size === list.length) return cur;
      }
      return buildGroups(list, groupSize, assignMode, seatMax);
    });
    setGroupsDirty(false);
    /* 只在进入分组视图或名单变化时重建；人数/分配方式由"自动分组"按钮显式触发 */
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, listSig, pendingGroups, hydrated, seatMax]);

  const regroups = useCallback(() => {
    setGroups((cur) => {
      if (cur) setUndoStack((st) => [...st.slice(-19), cur]);
      return buildGroups(list, groupSize, assignMode, seatMax);
    });
    setGroupsDirty(false);
  }, [list, groupSize, assignMode, seatMax]);

  const applyGroups = useCallback((next: Group[], opts?: { manual?: boolean }) => {
    void opts;
    setGroups((cur) => {
      if (cur) setUndoStack((st) => [...st.slice(-19), cur]);
      return next;
    });
  }, []);

  const undo = useCallback(() => {
    setUndoStack((st) => {
      if (st.length === 0) return st;
      const prev = st[st.length - 1];
      /* 历史快照可能来自上一个班/上一条名单：只恢复当前名单里还存在的人，
         空座保留。这样刷新后撤销不会把别班学生带进来。 */
      const valid = new Set(list.map(keyOf));
      const safe = prev
        .map((g) => ({
          ...g,
          members: g.members.filter((k) => isHole(k) || valid.has(k)),
        }))
        .filter((g) => g.members.some((k) => !isHole(k)));
      setGroups(safe);
      return st.slice(0, -1);
    });
  }, [list]);

  /** 把组内键映射回真实学生；空座位不是人，不能发给学生端。 */
  const realMembersOf = useCallback(
    (g: GroupAction) =>
      g.members
        .filter((k) => !isHole(k))
        .map((k) => students.find((s) => keyOf(s) === k))
        .filter((s): s is TeacherStudent => !!s)
        .map((s) => ({ klass: s.klass, student: s.student })),
    [students],
  );

  const pushGroupInfo = useCallback(
    async (g: GroupAction) => {
      const members = realMembersOf(g);
      if (!members.length) {
        toastApi.push({ message: "这一组没有学生，发不出去", tone: "warn" });
        return;
      }
      try {
        const r = await teacherApi.pushGroup({
          name: g.name,
          count: members.length,
          rate: g.rate,
          members,
        });
        toastApi.push({
          message: `已发到 ${r.sent} 个学生端：${r.text}`,
          tone: r.sent > 0 ? "ok" : "warn",
        });
      } catch (e) {
        toastApi.push({
          message: e instanceof ApiError ? e.message : "组信息发送失败",
          tone: "danger",
        });
      }
    },
    [realMembersOf, toastApi],
  );

  const openGroupReview = useCallback((g: GroupAction) => {
    setReviewGroup(g);
    setReviewLevel("");
    setReviewText("");
    setReviewError("");
  }, []);

  const sendGroupReview = async () => {
    if (!reviewGroup) return;
    const members = realMembersOf(reviewGroup);
    if (!members.length) {
      setReviewError("这一组没有学生，无法评价");
      return;
    }
    if (!reviewLevel && !reviewText.trim()) {
      setReviewError("至少选择一个等级，或写一句评语");
      return;
    }
    setReviewBusy(true);
    setReviewError("");
    let sent = 0;
    try {
      for (const m of members) {
        const r = await teacherApi.review({
          klass: m.klass,
          student: m.student,
          level: reviewLevel,
          text: reviewText.trim(),
          push: true,
        });
        sent += Number(r.sent || 0);
      }
      toastApi.push({
        message: `已评价 ${members.length} 人${sent ? `，下发到 ${sent} 个学生端` : ""}`,
        tone: "ok",
      });
      setReviewGroup(null);
    } catch (e) {
      setReviewError(e instanceof ApiError ? e.message : "评价保存失败，请检查内核是否在运行");
    } finally {
      setReviewBusy(false);
    }
  };

  /* Ctrl+Z 撤销分组调整 */
  useEffect(() => {
    if (view !== "group") return;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "z") return;
      e.preventDefault();
      undo();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view, undo]);

  if (loading && students.length === 0) {
    /* ★ 5.8.3 审查修复：与 ProgressPage 等页面统一为骨架屏。
       以前这里是一行"正在读取学生名单…"，加载完成的瞬间整页从一行字变成
       几十张卡片，视觉跳变明显；骨架卡让首屏高度基本稳定（降低 CLS）。 */
    return (
      <div className="space-y-3" aria-busy="true" aria-label="正在读取学生名单">
        <div className="h-7 w-40 animate-pulse rounded-[8px] bg-card-alt" />
        <div className="h-9 animate-pulse rounded-[8px] border border-line bg-card" />
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }, (_, i) => (
            <div key={i} className="h-[120px] animate-pulse rounded-[12px] border border-line bg-card" />
          ))}
        </div>
      </div>
    );
  }

  if (students.length === 0) {
    return (
      <Empty
        title="还没有学生连上来"
        hint="学生机启动后会主动连教师端（UDP 广播探测），连上就会出现在这里"
      />
    );
  }

  const onlineCount = students.filter((s) => s.online).length;
  const belowCount = students.filter((s) => s.level === "zero" || s.level === "below").length;
  const graded = list.filter((s) => (s.count || 0) > 0);
  const avgRate =
    graded.length > 0
      ? Math.round((graded.reduce((n, s) => n + (s.rate || 0), 0) / graded.length) * 100)
      : null;

  return (
    <>
      {/* 课堂扣分面板：只扣分，一人扣分全组连坐 */}
      {deductTarget ? (
        <Modal
          title={`${seatInfoOf(deductTarget.s).text || "—"} 号 ${deductTarget.s.student} · 课堂扣分`}
          subtitle="一人扣分，全组连坐：扣分计入本组课堂表现（每组 10 分底），并记入当堂扣分清单。"
          width={520}
          onClose={() => { if (!deductBusy) setDeductTarget(null); }}
          footer={
            <>
              <span className="mr-auto text-[12px] text-ink-faint">
                本组已扣 {deductOf.get(deductTarget.group) ?? 0} 分
                {deductBusy ? " · 提交中…" : ""}
              </span>
              <Button variant="secondary" disabled={deductBusy} onClick={() => setDeductTarget(null)}>
                关闭
              </Button>
            </>
          }
        >
          <div className="space-y-2">
            <div className="text-[12px] text-ink-faint">纪律扣分</div>
            <div className="grid grid-cols-2 gap-2">
              {[
                { r: "交头接耳", d: 1 },
                { r: "随意离座", d: 1 },
                { r: "趴桌睡觉", d: 1 },
                { r: "吃零食", d: 2 },
                { r: "丢垃圾", d: 2 },
                { r: "下课未按要求整理", d: 2 },
              ].map((it) => (
                <button
                  key={it.r}
                  type="button"
                  disabled={deductBusy}
                  title={deductBusy ? "上一笔扣分正在提交，请稍候" : undefined}
                  onClick={() => void submitDeduct(it.r, it.d)}
                  className={cn(
                    "flex items-center justify-between rounded-[8px] border border-danger/25 bg-danger-soft/50 px-3 py-2 text-[13px] text-ink transition-colors dur-fast",
                    deductBusy ? "cursor-not-allowed opacity-55" : "hover:bg-danger/10",
                  )}
                >
                  {it.r}
                  <span className="tnum font-semibold text-danger">-{it.d}</span>
                </button>
              ))}
            </div>

            <div className="pt-2 text-[12px] text-ink-faint">自定义扣分</div>
            <div className="flex items-center gap-2">
              <TextInput
                value={customReason}
                onChange={setCustomReason}
                placeholder="原因（如：影响他人操作）"
                maxLength={20}
                ariaLabel="自定义扣分原因"
                className="flex-1 text-[12px]"
              />
              <TextInput
                value={customDelta}
                onChange={(v) => setCustomDelta(v.replace(/[^0-9]/g, ""))}
                placeholder="1"
                ariaLabel="扣分数（1–10）"
                inputMode="numeric"
                maxLength={2}
                className="w-14 text-center text-[12px]"
              />
              <Button
                variant="danger"
                loading={deductBusy}
                disabled={deductBusy}
                title={deductBusy ? "上一笔扣分正在提交，请稍候" : undefined}
                onClick={() => {
                  const d = Math.max(1, Math.min(10, Number(customDelta) || 1));
                  void submitDeduct(customReason.trim() || "课堂违纪", d);
                }}
              >
                记一笔
              </Button>
            </div>
          </div>
        </Modal>
      ) : null}

      {/* 组级评价：一次写入本组每位真实学生，并默认下发到学生端 */}
      {reviewGroup ? (
        <Modal
          title={`评价${reviewGroup.name}`}
          subtitle={`本组 ${realMembersOf(reviewGroup).length} 人。评价会写入每位学生，默认下发到学生端。`}
          onClose={() => { if (!reviewBusy) setReviewGroup(null); }}
          width={460}
          footer={
            <>
              <Button variant="ghost" disabled={reviewBusy} onClick={() => setReviewGroup(null)}>
                取消
              </Button>
              <Button variant="primary" className="ml-auto" loading={reviewBusy} onClick={() => void sendGroupReview()}>
                保存并下发
              </Button>
            </>
          }
        >
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <span className="w-[64px] shrink-0 text-[12px] text-ink-sub">等级</span>
              <Select
                value={reviewLevel}
                onChange={setReviewLevel}
                options={[
                  { value: "", label: "不设等级" },
                  { value: "A", label: "A · 优秀" },
                  { value: "B", label: "B · 良好" },
                  { value: "C", label: "C · 待加强" },
                  { value: "D", label: "D · 需重点帮助" },
                ]}
                className="w-[190px]"
                ariaLabel="本组评价等级"
              />
            </div>
            <div>
              <label htmlFor="group-review-text" className="mb-1.5 block text-[12px] text-ink-sub">
                评语 <span className="text-ink-faint">（可只选等级）</span>
              </label>
              <TextArea
                id="group-review-text"
                value={reviewText}
                onChange={setReviewText}
                rows={4}
                maxLength={500}
                placeholder="例如：分工清楚，遇到问题能先组内讨论，继续保持。"
                ariaLabel="本组评语"
                invalid={!!reviewError}
                ariaDescribedBy={reviewError ? "group-review-error" : undefined}
              />
              <div className="mt-1 text-right text-[11px] text-ink-faint">{reviewText.length}/500</div>
            </div>
            {reviewError ? (
              <div id="group-review-error" role="alert" className="text-[11px] text-danger">
                {reviewError}
              </div>
            ) : null}
          </div>
        </Modal>
      ) : null}

      {/* ------------------------------ 工具条 ------------------------------ */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {/* 视图切换（5.5.0：网格 / 分组；列表已下线） */}
        <div className="flex overflow-hidden rounded-[8px] border border-line bg-card-alt p-0.5">
          {VIEWS.map((v) => (
              <button
                key={v.key}
                type="button"
                onClick={() => setView(v.key)}
                className={cn(
                  "rounded-[8px] px-2.5 py-1 text-[12px] font-medium transition-[background-color,color,box-shadow] dur-fast",
                  view === v.key
                    ? "bg-card text-brand-dark shadow-[0_1px_2px_rgba(27,34,51,.10)]"
                    : "text-ink-sub hover:text-ink",
                )}
              >
                {v.label}
            </button>
          ))}
        </div>

        {view === "group" ? (
          <>
            {/* 分组模式总开关（两级语义：开模式 → 再点开始竞赛） */}
            <span className="ml-1 flex items-center gap-2 border-l border-line pl-3">
              <Switch
                on={groupMode}
                loading={groupModeBusy}
                label="分组模式"
                ariaLabel="分组模式"
                title={groupMode
                  ? "关闭后分组页收起，学生端无任何分组 / 竞赛 UI"
                  : "开启后分组布局可用（分好组、评价、下发、扣分）"}
                onChange={() => void toggleGroupMode()}
              />
              {groupMode ? (
                <button
                  type="button"
                  disabled={raceBusy || groupModeBusy}
                  onClick={() => void toggleRace()}
                  title={raceBusy ? "正在切换…" : raceOn ? "结束竞赛，学生端右栏收起" : "学生端右栏进入实时榜"}
                  className={cn(
                    "rounded-[8px] px-2 py-1 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-60",
                    raceOn ? "bg-warn text-white" : "bg-brand text-white",
                  )}
                >
                  {raceBusy ? "切换中…" : raceOn ? "结束竞赛" : "开始竞赛"}
                </button>
              ) : null}
              <span className={cn("text-[11px]", groupModeMsg ? "text-brand-dark" : "text-ink-faint")}>
                {groupModeMsg ||
                  (groupMode
                    ? raceOn
                      ? "竞赛进行中，学生端右栏可见"
                      : "分组布局可用，点「开始竞赛」让学生端进榜"
                    : "关闭时学生端与原来一致")}
              </span>
            </span>

            {groupMode ? (
              <>
                <span className="ml-1 text-[12px] text-ink-faint">每组</span>
                <Select
                  value={String(groupSize)}
                  onChange={(v) => {
                    setGroupSize(Number(v));
                    setGroupsDirty(true);
                  }}
                  /* 2~30 全可选（机房班级人数从几个到几十个都有，别只给几个预设） */
                  options={Array.from({ length: 29 }, (_, i) => i + 2).map((n) => ({
                    value: String(n),
                    label: `${n} 人`,
                  }))}
                  className="w-[92px]"
                  ariaLabel="每组人数"
                />
                <Select
                  value={assignMode}
                  onChange={(v) => {
                    setAssignMode(v as "sequential" | "snake");
                    setGroupsDirty(true);
                  }}
                  options={[
                    { value: "sequential", label: "按机号顺序" },
                    { value: "snake", label: "蛇形均衡" },
                  ]}
                  className="w-[124px]"
                  ariaLabel="分组方式"
                />
                <Button size="sm" variant="primary" onClick={regroups}>
                  自动分组
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={undoStack.length === 0}
                  title="撤销上一次分组调整（Ctrl+Z）"
                  onClick={undo}
                >
                  撤销
                </Button>
                <span className={cn("text-[12px]", groupsDirty ? "font-medium text-warn" : "text-ink-faint")}>
                  {groupsDirty
                    ? "参数已改，点「自动分组」生效"
                    : groups
                      ? `已生成 ${groups.length} 组`
                      : "尚未分组"}
                </span>
                {raceMsg ? (
                  <span className="text-[11px] text-brand-dark">{raceMsg}</span>
                ) : null}
              </>
            ) : (
              <span className="ml-1 text-[12px] text-ink-faint">
                未开启分组模式：先打开「分组模式」才能分好组、开竞赛
              </span>
            )}
          </>
        ) : (
          <>
            <span
              className="shrink-0 rounded-[8px] border border-line bg-card-alt px-2 py-1 text-[11px] text-ink-faint"
              title="网格按机号固定定位，不受排序影响"
            >
              机号固定 · 9 列
            </span>
            <button
              type="button"
              onClick={() => setOnlyOnline((v) => !v)}
              title="只看当前在线的学生"
              className={cn(
                "h-7 shrink-0 rounded-[8px] border px-2.5 text-[12px] font-medium transition-colors dur-fast",
                onlyOnline
                  ? "border-brand/40 bg-brand-soft text-brand-dark"
                  : "border-line bg-card text-ink-sub hover:border-brand/40 hover:text-ink",
              )}
            >
              只看在线
            </button>
          </>
        )}

        {/* ★ 5.7.0 方案 B：「发任务」入口已合并进讲题页的下发弹窗 —— 
            下发一批题时顺手配达标奖励，任务绑定这批题，不再有独立入口。 */}

        {/* 发礼包：原「奖励」一级页签已并入这里 */}
        <button
          type="button"
          onClick={() => onOpenReward?.()}
          title="给全班 / 某个组 / 部分学生发礼包"
          className="ml-auto h-7 shrink-0 rounded-[8px] border border-line bg-card px-2.5 text-[12px] font-medium text-ink-sub transition-colors dur-fast hover:border-brand/40 hover:text-ink"
        >
          发礼包
        </button>

        {/* ★ 7.2.0：「名单」按钮已移走 —— 名单维护统一在 设置 → 数据与归档 → 学生名单。
            学生页只留座位表 + 本堂未登记名单 + 名单外的人，上课时不会误点到学年才改一次的配置。 */}
        {/* ★ 7.2.2：「未登记」改回本义 —— 花名册里有、本堂还没在学生端登记的人（看谁没来上课）。
            课中才亮数字；没上课 / 已下课归档后只留按钮不报数（归档清空活动表后全班都会算"未登记"）。 */}
        <button
          type="button"
          onClick={() => { setMissOpen(true); void refreshMiss(true); }}
          title="花名册里有、本堂还没在学生端登记的人（没来 / 没开学生端 / 没填班级姓名）"
          className={cn(
            "h-7 shrink-0 rounded-[8px] border px-2.5 text-[12px] font-medium transition-colors dur-fast",
            missCount
              ? "border-warn/40 bg-warn/5 text-warn hover:border-warn/60"
              : "border-line bg-card text-ink-sub hover:border-brand/40 hover:text-ink",
          )}
        >
          未登记{missCount ? ` ${missCount}` : ""}
        </button>

        {/* ★ 7.2.2：原来错叫「未登记」的这批人正名回「名单外」——
            本堂作答 / 在线了、但花名册里没有（可一键补进名单）。 */}
        <button
          type="button"
          onClick={() => setOrphanOpen(true)}
          title="本堂作答或在线了、但花名册里没有的人；点开可一键补进名单"
          className={cn(
            "h-7 shrink-0 rounded-[8px] border px-2.5 text-[12px] font-medium transition-colors dur-fast",
            orphans.length
              ? "border-warn/40 bg-warn/5 text-warn hover:border-warn/60"
              : "border-line bg-card text-ink-sub hover:border-brand/40 hover:text-ink",
          )}
        >
          名单外{orphans.length ? ` ${orphans.length}` : ""}
        </button>

        {/* ★ 4.3.3 本堂达标线：默认跟随下发题数，老师可手改；
            「只看未达标」把零作答 / 做得少的人一次筛出来（分母含一题没做的人）。 */}
        {goal > 0 && onGoalChange ? (
          <>
            <span className="ml-1 flex items-center gap-1.5 border-l border-line pl-2.5">
              <span className="text-[12px] text-ink-faint">本堂达标线</span>
              <Select
                value={autoGoal ? "auto" : String(goal)}
                onChange={(v) => onGoalChange(v === "auto" ? "auto" : Number(v))}
                options={[
                  { value: "auto", label: `自动（${goal} 题）` },
                  ...Array.from({ length: 30 }, (_, i) => i + 1).map((n) => ({
                    value: String(n), label: `${n} 题`,
                  })),
                ]}
                /* ★ 5.0.8：112px 装不下「自动（12 题）」+ 下拉箭头，右边括号被裁；
                   140px 才够 1~30 题的全部组合。 */
                className="w-[140px]"
              />
            </span>
            <button
              type="button"
              onClick={() => setOnlyBelow((v) => !v)}
              title="只看本堂作答没达到达标线的人（含一题没做的）"
              className={cn(
                "h-7 shrink-0 rounded-[8px] border px-2.5 text-[12px] font-medium transition-colors dur-fast",
                onlyBelow
                  ? "border-danger/40 bg-danger-soft text-danger"
                  : "border-line bg-card text-ink-sub hover:border-danger/40 hover:text-ink",
              )}
            >
              只看未达标
              <span className="tnum ml-1">{belowCount}</span>
            </button>
          </>
        ) : null}

        {/* ★ 5.1.0：原来右端常驻 4 个图例 + 一行说明，占掉工具条三分之一宽度。
            收进一个「?」提示：要用的时候悬停就能看，不用时把位置还给筛选控件。 */}
        <span className="ml-auto flex items-center gap-2">
          <Tooltip
            text={
              <span className="block space-y-0.5 leading-5">
                <span className="block">
                  <i className="mr-1 inline-block h-[7px] w-[7px] rounded-full bg-danger align-middle" />
                  求助中　
                  <i className="mx-1 inline-block h-[7px] w-[7px] rounded-full bg-warn align-middle" />
                  已点名
                </span>
                <span className="block">
                  <i className="mr-1 inline-block h-[7px] w-[7px] rounded-full bg-ok align-middle" />
                  在线　
                  <i className="mx-1 inline-block h-[7px] w-[7px] rounded-full bg-line-strong align-middle" />
                  离线
                </span>
                {view === "grid" ? (
                  <span className="block text-ink-faint">点卡片看详情 · 槽位对齐</span>
                ) : null}
              </span>
            }
          >
            <span className="grid h-6 w-6 cursor-help place-items-center rounded-[8px] border border-line bg-card text-[11px] text-ink-faint hover:text-ink">
              ?
            </span>
          </Tooltip>
        </span>
      </div>

      {/* 本轮下发状态筛选：单行、可叠加；再点当前项取消回「全部」 */}
      {hasAssign && view !== "group" ? (
        <div
          className="mb-2 flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="按本轮下发状态筛选"
          title="计数按全班；与「只看在线」「只看未达标」叠加生效"
        >
          <span className="shrink-0 text-[11px] text-ink-faint">本轮状态</span>
          {ASSIGN_FILTERS.map((f) => {
            const n = assignCounts[f.key];
            const active = assignFilter === f.key;
            const empty = f.key !== "all" && n === 0;
            return (
              <button
                key={f.key}
                type="button"
                aria-pressed={active}
                disabled={empty && !active}
                title={
                  f.key === "all"
                    ? "显示全部学生"
                    : `${f.label} ${n} 人${empty ? "（当前没有）" : ""}；再点当前项取消`
                }
                onClick={() => {
                  if (active && f.key !== "all") setAssignFilter("all");
                  else setAssignFilter(f.key);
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
          {assignFilter !== "all" ? (
            <button
              type="button"
              onClick={() => setAssignFilter("all")}
              className="h-6 shrink-0 rounded-full px-1.5 text-[11px] text-ink-faint hover:text-brand-dark"
            >
              清除筛选
            </button>
          ) : null}
          <span className="ml-auto hidden text-[11px] text-ink-faint/80 sm:inline">
            再点一次取消
          </span>
        </div>
      ) : null}

      <div className="mb-2 flex items-center gap-2 text-[12px] text-ink-faint">
        <span>
          共 {students.length} 人 · 在线 {onlineCount} 人
          {goal > 0 ? ` · 未达标 ${belowCount} 人` : ""}
          {unsignedSeats.length > 0
            ? ` · 未签到 ${unsignedSeats.length} 机位（不计入未达标）`
            : ""}
          {onlyOnline || onlyBelow || assignFilter !== "all" ? ` · 当前显示 ${list.length} 人` : ""}
          {view === "grid" ? ` · ${gridSeats} 个固定机位` : ""}
          {view === "group" && list.length > 0
            ? ` · 平均正确率 ${avgRate === null ? "—" : `${avgRate}%`}`
            : ""}
        </span>
      </div>

      {/* ------------------------------ 内容区 ------------------------------ */}
      {view === "grid" ? (
        <div key="grid" className="anim-view-in">
          <GridBoard
            list={listView}
            callOf={callOf}
            freshOf={freshOf}
            onOpen={onOpenStudent}
            seatMax={seatMax}
            onCloseCall={(s) => void closeCall(s)}
          />
        </div>
      ) : view === "group" ? (
        <div key="group" className="anim-view-in">
          {!groupMode ? (
            <Empty
              title="分组模式还没开启"
              hint="开启后可以把全班分成若干小组，看小组表现、开小组竞赛"
              action={
                <Button size="md" variant="primary" loading={groupModeBusy} disabled={groupModeBusy} onClick={() => void toggleGroupMode()}>
                  开启分组模式
                </Button>
              }
            />
          ) : groups ? (
            <GroupBoard
              list={listView}
              callOf={callOf}
              groups={groups}
              mode={assignMode}
              onChange={applyGroups}
              onOpen={onOpenStudent}
              deductOf={deductOf}
              onDeduct={(st, groupId) => setDeductTarget({ s: st, group: groupId })}
              onPushGroup={(g) => void pushGroupInfo(g)}
              onReviewGroup={openGroupReview}
            />
          ) : (
            <div className="py-16 text-center text-[13px] text-ink-faint">正在分组…</div>
          )}
        </div>
      ) : null}
      {/* ★ 7.2.2 本堂未登记名单：花名册里有、本堂还没在学生端登记的人（看谁没来上课） */}
      {missOpen ? (
        <Modal
          title={klass ? `${klass} 班 · 本堂未登记名单` : "本堂未登记名单"}
          subtitle={
            !inClass
              ? "现在没有进行中的课堂：未登记只在「开始上课 → 下课归档」之间统计，归档清表后会清零。"
              : missRows.length === 0
                ? `名单共 ${missTotal} 人，本堂课已全部登记。`
                : `名单共 ${missTotal} 人，还有 ${missRows.length} 人本堂课没在学生端登记（没来 / 没开学生端 / 没填班级姓名）。`
          }
          width={560}
          onClose={() => setMissOpen(false)}
          footer={
            <>
              <span className="mr-auto text-[12px] text-ink-faint">
                {inClass ? `未登记 ${missRows.length} 人 / 名单 ${missTotal} 人` : ""}
              </span>
              <Button size="sm" variant="secondary" loading={missBusy} onClick={() => void refreshMiss(true)}>
                刷新
              </Button>
              <Button size="sm" variant="primary" onClick={() => setMissOpen(false)}>关闭</Button>
            </>
          }
        >
          {!inClass ? (
            <div className="py-8 text-center text-[13px] text-ink-faint">
              开始上课后，这里列出名单里还没登记的学生（谁没来上课）。
            </div>
          ) : missSorted.length === 0 ? (
            <div className="py-8 text-center text-[13px] text-ink-faint">
              {missTotal === 0
                ? "这个班还没有名单，先到 设置 → 学生名单 导入。"
                : "本堂课名单里的人都已登记。"}
            </div>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {missSorted.map((r) => (
                <span
                  key={r.id}
                  className="inline-flex items-center gap-1 rounded-full border border-warn/30 bg-warn-soft/40 px-2.5 py-0.5 text-[12px] leading-5"
                >
                  {String(r.seat || "").trim() ? (
                    <span className="tnum text-ink-faint">{String(r.seat).trim()} 号</span>
                  ) : null}
                  <span className="font-medium text-ink">{r.student}</span>
                  {!klass ? <span className="text-[11px] text-ink-faint">{r.klass} 班</span> : null}
                  {r.seq > 0 ? (
                    <span className="text-[11px] text-ink-faint">同名{r.seq + 1}</span>
                  ) : null}
                </span>
              ))}
            </div>
          )}
        </Modal>
      ) : null}
      {/* ★ 7.2.2 名单外：花名册里没有、但本堂已经作答/在线的人（一键补进名单） */}
      {orphanOpen ? (
        <Modal
          title="本堂名单外的人"
          subtitle="这些人在本堂提交过答案或在线登记了，但花名册里没有他们 —— 补进名单后座位表与学情才能对上号。"
          width={560}
          onClose={() => setOrphanOpen(false)}
          footer={
            <>
              <span className="mr-auto text-[12px] text-ink-faint">
                共 {orphans.length} 人
              </span>
              <Button variant="secondary" onClick={() => setOrphanOpen(false)}>关闭</Button>
            </>
          }
        >
          {orphans.length === 0 ? (
            <div className="py-8 text-center text-[13px] text-ink-faint">
              本堂没有名单外的人
            </div>
          ) : (
            <div className="divide-y divide-line">
              {orphans.map((o) => (
                <div key={`${o.klass}/${o.student}`} className="flex items-center gap-3 py-2">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[13px] font-medium">{o.student}</div>
                    <div className="text-[12px] text-ink-faint">
                      {o.klass} 班 · 提交 {o.count} 次
                      {o.ts ? ` · ${new Date(o.ts * 1000).toLocaleTimeString("zh-CN")}` : ""}
                    </div>
                  </div>
                  <Button
                    size="sm"
                    disabled={!!orphanBusy}
                    onClick={() => void adoptOrphan(o)}
                  >
                    {orphanBusy === o.student ? "补录中…" : "补进名单"}
                  </Button>
                </div>
              ))}
            </div>
          )}
        </Modal>
      ) : null}
    </>
  );
}


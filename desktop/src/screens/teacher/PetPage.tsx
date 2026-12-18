/* 教师端「学情 · 宠物」页（5.8.4 重构）
 * 以"人 + 这堂课"为主角：状态条 / 真聚合指标带 / 学生队列 / 学生卡 / 课堂高光。
 * 权限已从三层简化为页头一个开关：关 = 学生端点入口弹 toast 且不进页面，
 * 服务端 pet_op 也认同一开关（绕过 UI 也拦得住）。
 *
 * 断线不清空：15 秒一轮聚合请求，OFFLINE 静默保留上次数据，页头标"数据截止"。 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Badge, Button, Switch, TextInput } from "@/components/ui/kit";
import ScopeBar, { ClassGrid, type ScopeView } from "@/components/ScopeBar";
import { rarityMeta } from "@/lib/petRare";
import { klassLabel } from "@/lib/format";
import PetRulesDrawer from "@/components/teacher/pet/PetRulesDrawer";
import PetCatalogDrawer from "@/components/teacher/pet/PetCatalogDrawer";
import {
  petApi, isPetOfflineError, formatLedgerKind, petNum,
  type PetCatalogItem, type PetDashboard, type PetHighlight,
  type PetOverviewRow, type PetStudentDetail, type PetMetrics,
} from "@/lib/apiPets";
import type { TeacherFilter } from "@/lib/teacherApi";
import type { TeacherStudent } from "@/lib/apiTeacher";
import { POLL, usePolling } from "@/lib/poll";
import { useToggleFlag } from "@/lib/useToggleFlag";

type Scope = "session" | "all";
type Config = Record<string, unknown>;

/* ---------------- 小组件 ---------------- */
function Kpi({ label, value, hint, warn, onClick }: {
  label: string; value: ReactNode; hint?: string; warn?: boolean; onClick?: () => void;
}) {
  const inner = (
    <>
      <div className="flex items-center gap-1.5 text-[11px] leading-4 text-ink-faint">
        {label}{onClick ? <span className="ml-auto text-brand">›</span> : null}
      </div>
      <div className={`mt-0.5 truncate text-[20px] font-semibold leading-7 tracking-tight ${warn ? "text-warn" : "text-ink"}`}>
        {value}
      </div>
      {hint ? <div className="mt-0.5 truncate text-[10.5px] leading-4 text-ink-sub">{hint}</div> : null}
    </>
  );
  const cls = "min-w-0 rounded-[12px] border border-line bg-card px-3.5 py-2.5 text-left";
  return onClick
    ? <button type="button" onClick={onClick} className={`${cls} transition-colors hover:bg-card-alt`}>{inner}</button>
    : <div className={cls}>{inner}</div>;
}

function MiniPet({ petId, size = 17 }: { petId: string; size?: number }) {
  const p = petId ? `/pets/${petId}.png` : "";
  return p ? <img src={p} alt="" className="shrink-0 object-contain" style={{ width: size, height: size }} /> : null;
}

/** 学生卡里的一条流水：动作 → 结果 + 增减 */
function ledgerBits(r: Record<string, unknown>): { delta: number; bits: string[] } {
  const dp = Number(r.points || 0), ds = Number(r.shards || 0), de = Number(r.eggs || 0);
  const bits: string[] = [];
  if (dp) bits.push(`${dp > 0 ? "+" : ""}${dp}★`);
  if (ds) bits.push(`${ds > 0 ? "+" : ""}${ds}◆`);
  if (de) bits.push(`${de > 0 ? "+" : ""}${de}蛋`);
  return { delta: dp || ds || de, bits };
}

const FILTERS = [
  { key: "all", label: "全部" },
  { key: "idle", label: "未参与" },
  { key: "egg", label: "有蛋未孵" },
  { key: "behind", label: "星数落后" },
  { key: "collect", label: "收藏前列" },
] as const;
type FilterKey = typeof FILTERS[number]["key"];

const SORTS = [
  { key: "stars", label: "星数 ↓" },
  { key: "collect", label: "收集 ↓" },
  // 6.2.6: 原标签「最近获得 ↓」实际按 maxLevel 排序, 改名「等级 ↓」如实
  { key: "level", label: "等级 ↓" },
] as const;
type SortKey = typeof SORTS[number]["key"];

export default function PetPage({ klass, filter, inClass, classes = [] }: {
  klass: string; filter: TeacherFilter; inClass: boolean; classes?: string[];
}) {
  /* ★ 6.2.2：照抄 5.9.0 进度页 —— 「全部班级 | 本班」两段。
     「全部班级」= 班级卡片网格（点卡片进那个班），「本班」= 当前班/当前范围的宠物看板。
     课中默认单班授课班（混班时 klass 为空 = 本堂全体）+ 本堂时间，不再锁死。 */
  const [view, setView] = useState<ScopeView>(inClass ? "class" : "all");
  const [pickKlass, setPickKlass] = useState(inClass ? klass : "");
  const [scope, setScope] = useState<Scope>(inClass ? "session" : "all");
  useEffect(() => {
    if (inClass) {
      setView("class");
      setPickKlass(klass);
      setScope("session");
    } else {
      setView("all");
      setScope("all");
    }
  }, [inClass, klass]);
  const pickClass = (k: string) => {
    setPickKlass(k);
    setView("class");
    /* ★ 6.2.6：换班后旧学生卡属于别班，留着会串数据 */
    setPicked(null);
    setDetail(null);
    setKlassPick("");
    /* 课中切到别的班：时间放宽到「全部」，否则看到的是「别班本堂」= 空 */
    if (inClass && k !== klass) setScope("all");
  };
  const [dash, setDash] = useState<PetDashboard | null>(null);
  const [config, setConfig] = useState<Config>({});
  const [students, setStudents] = useState<TeacherStudent[]>([]);
  const [catalog, setCatalog] = useState<PetCatalogItem[]>([]);   // 60 只静置，只拉一次
  /* 宠物操作权限：本地真源 + 乐观更新 + 失败回滚，统一走 useToggleFlag */
  const access = useToggleFlag(true, (next) => petApi.setAccess(next));
  const [fkey, setFkey] = useState<FilterKey>("all");
  const [sort, setSort] = useState<SortKey>("stars");
  const [search, setSearch] = useState("");
  /* ★ 6.2.6：混班/本堂全体时队列里会有多个班（最多 200 人），加一层「按班筛」 */
  const [klassPick, setKlassPick] = useState("");
  const [picked, setPicked] = useState<{ klass: string; student: string; seat?: string } | null>(null);
  const [detail, setDetail] = useState<PetStudentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const detailRef = useRef<HTMLDivElement>(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    const [d, c, stu] = await Promise.allSettled([
      petApi.dashboard(pickKlass, scope), petApi.config(),
      import("@/lib/teacherApi").then((m) => m.teacherApi.students({ ...filter, klass: pickKlass })),
    ]);
    const errs: string[] = [];
    const keep = (r: PromiseSettledResult<unknown>, apply: (v: any) => void) => {
      if (r.status === "fulfilled") apply(r.value);
      else if (!isPetOfflineError(r.reason)) errs.push((r.reason as Error)?.message || "读取失败");
    };
    keep(d, (v: PetDashboard) => {
      setDash(v);
      setConfig(v.config || {});
    });
    keep(c, (v) => setConfig((prev) => Object.keys(prev).length ? prev : (v || {})));
    keep(stu, (v) => setStudents(v.items || []));
    if (errs.length) setMsg(`部分数据暂不可用：${errs[0]}`);
    else setMsg("");
  }, [pickKlass, scope, filter]);

  usePolling(load, POLL.page);

  /* 换班 / 换作用域立刻重取，不等下一轮 15 秒（首轮由 usePolling 的挂载调用负责） */
  const firstLoad = useRef(true);
  useEffect(() => {
    if (firstLoad.current) {
      firstLoad.current = false;
      return;
    }
    void load();
  }, [load]);

  /* 目录静置：只在首次进页拉一次，不进 15 秒轮询（方案 P1 要求） */
  useEffect(() => {
    void petApi.catalog()
      .then((r) => setCatalog(Array.isArray(r?.items) ? r.items : []))
      .catch(() => { /* 内核离线不打扰，名字回退到 id */ });
  }, []);

  /* 权限开关：本地 state 为真源；只在首次读到配置时采用，此后不被 15 秒轮询快照覆盖
   （规则的完整说明见 lib/useToggleFlag.ts 顶部注释） */
  const { seed: seedAccess } = access;
  useEffect(() => {
    seedAccess(config.access_enabled as boolean | undefined);
  }, [config.access_enabled, seedAccess]);

  /* 选中学生 → 拉学生卡（klass+student 双键，避免同名跨班串号）
     ★ 6.2.6：改成随 picked / scope 变化自动重取 —— 原来只在点行时取一次，
     切「本堂 / 全部」后右栏流水还是旧口径；换人也把右栏滚回顶部。 */
  const openStudent = useCallback((row: PetOverviewRow) => {
    const same = picked && picked.klass === row.klass && picked.student === row.student;
    setPicked({ klass: row.klass, student: row.student, seat: row.seat });
    if (!same) detailRef.current?.scrollTo({ top: 0 });
  }, [picked]);
  useEffect(() => {
    if (!picked) { setDetail(null); return; }
    let alive = true;
    setDetailLoading(true);
    petApi.studentDetail(picked.klass, picked.student, scope)
      .then((d) => { if (alive) setDetail(d); })
      .catch((e) => { if (alive && !isPetOfflineError(e)) setDetail(null); })
      .finally(() => { if (alive) setDetailLoading(false); });
    return () => { alive = false; };
  }, [picked, scope]);

  /* 补发后立刻刷新：指标带 / 队列 / 学生卡三处同步，不等 15 秒轮询 */
  const afterGrant = useCallback(async () => {
    await load();
    if (picked) {
      try { setDetail(await petApi.studentDetail(picked.klass, picked.student, scope)); } catch { /* 静默 */ }
    }
  }, [load, picked, scope]);

  const grant = async (kind: "points" | "shards" | "eggs", amount: number) => {
    if (!picked) return;
    try {
      await petApi.grant({ klass: picked.klass, student: picked.student, kind, amount, reason: "教师端宠物页补发" });
      await afterGrant();
    } catch (e) {
      setMsg(`补发失败：${(e as Error).message || "请重试"}`);
    }
  };

  const toggleAccess = async (next: boolean) => {
    const before = access.on;
    const r = await access.toggle(next);
    if (r.ok) {
      setConfig((c) => ({ ...c, access_enabled: next }));
      setMsg(next ? "已开放宠物操作，学生端下次轮询生效（≤8 秒）" : "已暂停宠物操作，学生端点入口将提示未解禁");
    } else if (before !== next) {
      setMsg(`开关写入失败：${(r.error as Error)?.message || "请重试"}`);
    }
  };

  const metrics: PetMetrics = dash?.metrics || {
    pointsOut: 0, receivers: 0, perCapita: 0, rosterTotal: 0, idle: 0,
    catalog: 0, rare: 0, shine: 0, newThisWeek: 0, eggs: 0, eggPeople: 0, pending: 0,
  };
  const rows = dash?.rows || [];
  const highlights = dash?.highlights || [];

  /* ★ 6.2.6：队列按班分组筛选（混班练习/本堂全体时 rows 里会混着几个班）。
     只有一个班时不显示这一行；换班/换范围后旧的选择自动作废。 */
  const rowClasses = useMemo(() => {
    const m = new Map<string, number>();
    rows.forEach((r) => m.set(r.klass, (m.get(r.klass) || 0) + 1));
    return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0], "zh", { numeric: true }));
  }, [rows]);
  const multiClass = rowClasses.length > 1;
  useEffect(() => {
    if (klassPick && !rowClasses.some(([k]) => k === klassPick)) setKlassPick("");
  }, [rowClasses, klassPick]);
  const baseRows = useMemo(
    () => (multiClass && klassPick ? rows.filter((r) => r.klass === klassPick) : rows),
    [rows, multiClass, klassPick],
  );

  /* 筛选 + 搜索 + 排序（全在前端，名单已全量返回） */
  const avg = metrics.rosterTotal ? metrics.pointsOut / metrics.rosterTotal : 0;
  /* ★ 6.2.6：「未参与」与 KPI 同口径 —— 本堂口径用后端逐行标的 sessionActive，
     没有该字段（全部口径 / 旧内核）才退回累计 points==0。以前课中 KPI 写
     「还没参与 524 人」，点一下只筛出累计 0 星的 166 人。 */
  const isIdle = (r: PetOverviewRow) => (r.sessionActive === undefined ? r.points === 0 : !r.sessionActive);
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = baseRows.filter((r) => {
      if (q && !r.student.toLowerCase().includes(q) && !(r.seat || "").includes(q)) return false;
      const behind = avg > 0 && r.points < avg * 0.5;
      switch (fkey) {
        case "idle": return isIdle(r);
        case "egg": return r.eggs > 0;
        case "behind": return behind;
        case "collect": return r.pets >= 3;
        default: return true;
      }
    });
    list.sort((a, b) => {
      if (sort === "collect") return b.pets - a.pets || b.points - a.points;
      if (sort === "level") return (b.maxLevel || 0) - (a.maxLevel || 0) || b.points - a.points;
      return b.points - a.points || b.eggs - a.eggs;
    });
    return list;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseRows, search, fkey, sort, avg]);

  const filterCounts = useMemo(() => ({
    all: baseRows.length,
    idle: baseRows.filter(isIdle).length,
    egg: baseRows.filter((r) => r.eggs > 0).length,
    behind: baseRows.filter((r) => avg > 0 && r.points < avg * 0.5).length,
    collect: baseRows.filter((r) => r.pets >= 3).length,
  }), [baseRows, avg]);
  /* 混班且没按班筛时，每行姓名下方带班名区分；单班/已筛班时只留座号 */
  const showCls = multiClass && !klassPick;

  const petOf = (id: string) => catalog.find((p) => p.id === id);
  /* 头像块显示机号（机房里老师按座号叫人，姓氏认不出是哪台机）；
     名单没排座位时才退回姓氏。 */
  const seatLabel = (seat: string | undefined | null, student: string) => {
    const digits = String(seat ?? "").replace(/\D/g, "");
    if (digits) return digits.padStart(2, "0").slice(-2);
    return String(student || "?").slice(0, 1);
  };
  const petNameNode = (id: string) => {
    if (!id) return <span className="text-ink-faint">—</span>;
    const p = petOf(id);
    const m = rarityMeta(String(p?.rarity || "normal"));
    return <span className={m.text}>{p?.name || id}</span>;
  };
  const cutoff = dash?.updatedAt
    ? new Date(dash.updatedAt * 1000).toLocaleTimeString("zh-CN", { hour12: false })
    : "—";

  /* 「全部班级」= 班级卡片网格（照 5.9.0 进度页）；点卡片进那个班的宠物看板 */
  if (view === "all") {
    return (
      <div className="space-y-3.5 text-[12px]">
        <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h2 className="text-[15px] font-semibold tracking-tight">宠物养成</h2>
          <ScopeBar
            view="all"
            klass={pickKlass}
            classes={classes}
            onView={setView}
            onPick={pickClass}
            inClass={inClass}
            sessionKlass={klass}
          />
        </header>
        <ClassGrid classes={classes} active={pickKlass} onPick={pickClass} />
      </div>
    );
  }

  /* ★ 6.2.6：整页改成「一屏工作台」—— 桌面宽屏下占满主区高度，学生队列和右侧
     学生卡各自内部滚动，KPI/筛选/右卡顶部补发按钮始终在视野里。以前表格跟着整页
     滚（52 人 = 2479px，混班 200 人 = 一万多 px），点第 30 行时右卡内容在屏外，
     看起来像「点了没反应」。窄屏（<xl）退回上下排列，列表自身限高滚动。 */
  return (
    <div className="flex flex-col gap-3.5 text-[12px] xl:h-full">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-[15px] font-semibold tracking-tight">宠物养成</h2>
        <ScopeBar
          view={view}
          klass={pickKlass}
          classes={classes}
          onView={setView}
          onPick={pickClass}
          day={scope === "session" ? "session" : ""}
          days={[]}
          onDay={(v) => setScope(v === "session" ? "session" : "all")}
          inClass={inClass}
          sessionKlass={klass}
          showDay={view === "class"}
        />
        <span className="text-[11px] text-ink-faint">数据截止 {cutoff}</span>
        <div className="ml-auto flex items-center gap-2">
          <span className="text-[11px] text-ink-sub">宠物操作</span>
          <Switch on={access.on} onChange={(v) => void toggleAccess(v)}
            loading={access.busy} ariaLabel="允许学生操作宠物" />
          <span className={`text-[11px] font-semibold ${access.on ? "text-ok" : "text-warn"}`}>
            {access.on ? "开放中" : "已暂停"}
          </span>
          <Button size="sm" variant="secondary" title="查看内置的加星/抽奖/培养规则（只读）"
            onClick={() => setRulesOpen(true)}>规则</Button>
          <Button size="sm" variant="ghost" onClick={() => setCatalogOpen(true)}>图鉴</Button>
        </div>
      </header>

      {/* ② 指标带 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi label="本堂发出" value={<>{metrics.pointsOut}<small className="ml-1 text-[11px] font-medium text-ink-sub">★</small></>}
          hint={`${metrics.receivers} / ${metrics.rosterTotal} 人获得 · 人均 ${metrics.perCapita} ★`} />
        <Kpi label="还没参与" value={<>{metrics.idle}<small className="ml-1 text-[11px] font-medium text-ink-sub">人</small></>}
          warn hint="点击筛选，课中优先提醒" onClick={() => setFkey("idle")} />
        <Kpi label="班级图鉴" value={<>{metrics.catalog}<small className="ml-1 text-[11px] font-medium text-ink-sub">/ 60 只</small></>}
          hint={`稀有 ${metrics.rare} · 闪光 ${metrics.shine} · 本周新增 ${metrics.newThisWeek}`} />
        <Kpi label="待处理" value={<>{metrics.eggs}<small className="ml-1 text-[11px] font-medium text-ink-sub">蛋</small> · {metrics.pending}<small className="ml-1 text-[11px] font-medium text-ink-sub">件</small></>}
          hint={`${metrics.eggPeople} 人有蛋未孵`} onClick={() => setFkey("egg")} />
      </div>

      {/* ③ 主分栏：宽屏下撑满剩余高度（flex-1），左右两栏各自内部滚动 */}
      <div className="grid min-h-0 grid-cols-1 gap-3 xl:min-h-[420px] xl:flex-1 xl:grid-cols-[minmax(0,1fr)_390px]">
        {/* 学生队列 */}
        <section className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-[12px] border border-line bg-card">
          <div className="flex items-center gap-2 border-b border-line px-3.5 py-2">
            <h3 className="text-[12px] font-semibold">学生队列</h3>
            <Badge tone="muted">{rows.length} 人</Badge>
            <div className="ml-auto flex items-center gap-1.5 text-[11px] text-ink-faint">
              <span>排序</span>
              {SORTS.map((s) => (
                <button key={s.key} type="button" onClick={() => setSort(s.key)}
                  className={sort === s.key ? "font-semibold text-brand" : "hover:text-ink"}>{s.label}</button>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5 border-b border-line px-3.5 py-2">
            {FILTERS.map((f) => (
              <button key={f.key} type="button" onClick={() => setFkey(f.key)}
                aria-pressed={fkey === f.key}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] ${fkey === f.key
                  ? "border-brand bg-brand-soft font-semibold text-brand-dark"
                  : "border-line bg-card text-ink-sub hover:bg-card-alt"}`}>
                {f.label} <span className="text-[10px] opacity-70">{filterCounts[f.key]}</span>
              </button>
            ))}
            <TextInput value={search} onChange={setSearch} placeholder="搜姓名 / 座号"
              ariaLabel="搜索学生" className="ml-auto w-[150px]" />
          </div>
          {/* 混班练习 / 本堂全体：队列里有几个班时才能按班筛（单行横滑，不占两行高度） */}
          {multiClass ? (
            <div className="thin-scroll flex items-center gap-1.5 overflow-x-auto whitespace-nowrap border-b border-line px-3.5 py-1.5">
              <span className="mr-0.5 shrink-0 text-[11px] text-ink-faint">班级</span>
              {[{ k: "", n: rows.length }, ...rowClasses.map(([k, n]) => ({ k, n }))].map((c) => (
                <button key={c.k || "__all"} type="button" onClick={() => setKlassPick(c.k)}
                  aria-pressed={klassPick === c.k}
                  className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] ${klassPick === c.k
                    ? "border-brand bg-brand-soft font-semibold text-brand-dark"
                    : "border-line bg-card text-ink-sub hover:bg-card-alt"}`}>
                  {c.k ? klassLabel(c.k) : "全部班"} <span className="text-[10px] opacity-70">{c.n}</span>
                </button>
              ))}
            </div>
          ) : null}
          <div className="thin-scroll min-h-0 max-h-[58vh] flex-1 overflow-auto xl:max-h-none">
            <table className="w-full table-fixed text-left">
              <colgroup>
                <col className="w-[26%]" /><col className="w-[9%]" /><col className="w-[9%]" />
                <col className="w-[9%]" /><col className="w-[10%]" /><col className="w-[28%]" /><col className="w-[9%]" />
              </colgroup>
              <thead className="sticky top-0 z-[var(--z-sticky)] bg-card text-[10.5px] text-ink-faint">
                <tr>
                  <th scope="col" className="px-3 py-1.5 font-medium">学生</th>
                  <th scope="col" className="px-1 py-1.5 text-right font-medium">星</th>
                  <th scope="col" className="px-1 py-1.5 text-right font-medium">蛋</th>
                  <th scope="col" className="px-1 py-1.5 text-right font-medium">碎片</th>
                  <th scope="col" className="px-1 py-1.5 text-right font-medium">收集</th>
                  <th scope="col" className="px-2 py-1.5 font-medium">展示宠物</th>
                  <th scope="col" className="px-2 py-1.5 text-right font-medium">详情</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => {
                  const selected = picked?.student === r.student && picked?.klass === r.klass;
                  const rarity = String(petOf(r.equippedPetId)?.rarity || "normal");
                  const m = rarityMeta(rarity);
                  /* 单班视图只留座号（班名每行重复没信息量）；混班且没按班筛时带班名 */
                  const sub = [r.seat ? `${r.seat} 号` : "", showCls ? klassLabel(r.klass) : ""]
                    .filter(Boolean).join(" · ") || (pickKlass ? "" : klassLabel(r.klass));
                  return (
                    <tr key={`${r.klass}\0${r.student}`}
                      tabIndex={0}
                      aria-selected={selected}
                      className={`cursor-pointer border-b border-line outline-none transition-colors focus-visible:bg-brand-soft/40 ${selected ? "bg-brand-soft/60" : "hover:bg-card-alt/70"}`}
                      onClick={() => openStudent(r)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openStudent(r); }
                      }}>
                      <td className="px-3 py-1">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate font-medium">{r.student}</span>
                          {r.points === 0 ? <Badge tone="muted" className="shrink-0 !px-1 !text-[9px]">未参与</Badge> : null}
                        </div>
                        {sub ? <div className="truncate text-[10px] text-ink-faint">{sub}</div> : null}
                      </td>
                      <td className="px-1 py-1 text-right font-semibold tabular-nums">{r.points}</td>
                      <td className="px-1 py-1 text-right tabular-nums">
                        {r.eggs ? <Badge tone="warn" className="!px-1.5">{r.eggs}</Badge> : "0"}
                      </td>
                      <td className="px-1 py-1 text-right tabular-nums text-ink-sub">{r.shards}</td>
                      <td className="px-1 py-1 text-right tabular-nums text-ink-sub">{r.pets || 0}</td>
                      <td className="truncate px-2 py-1">
                        {r.equippedPetId ? (
                          <span className="flex items-center gap-1.5">
                            <MiniPet petId={r.equippedPetId} />
                            <span className={`truncate ${m.text}`}>{petOf(r.equippedPetId)?.name || r.equippedPetId}</span>
                            <span className="shrink-0 text-[10px] text-ink-faint">Lv.{r.maxLevel || 1}</span>
                          </span>
                        ) : <span className="text-ink-faint">—</span>}
                      </td>
                      <td className="px-2 py-1 text-right">
                        <button type="button"
                          className="rounded px-1 text-[10.5px] text-brand hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand"
                          aria-label={`查看 ${r.student} 的详情`}
                          onClick={(e) => { e.stopPropagation(); openStudent(r); }}>
                          详情 ›
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!shown.length ? (
              <div className="px-4 py-8 text-center text-[11px] text-ink-faint">
                {rows.length ? "这个筛选下没有学生" : "暂无名单数据，导入学生名单或发放一次奖励后即可查看"}
              </div>
            ) : null}
          </div>
          <div className="flex items-center gap-2 border-t border-line px-3.5 py-1.5 text-[10.5px] text-ink-faint">
            <span>已显示 {shown.length} / {baseRows.length} 人{multiClass && klassPick ? `（${klassLabel(klassPick)}）` : ""}</span>
            <span className="ml-auto">名单与钱包同源，0 星学生也在列</span>
          </div>
        </section>

        {/* 学生卡：宽屏下与列表同高，姓名 / 补发按钮钉在顶部，只有内容区滚动 */}
        <aside className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-[12px] border border-line bg-card xl:h-full" aria-label="学生详情">
          {!picked ? (
            <div className="flex min-h-[200px] h-full flex-col items-center justify-center gap-2 px-6 py-8 text-center">
              <span className="text-[28px] text-brand/40">✦</span>
              <span className="text-[12px] font-medium">点一名学生看详情</span>
              <span className="text-[11px] text-ink-faint">钱包 / 宠物墙 / 羁绊 / 本堂流水，还能当场补星</span>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-2.5 border-b border-line px-3.5 py-2.5">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-brand-soft text-[13px] font-semibold tabular-nums text-brand-dark"
                  title={picked.seat ? `${picked.seat} 号机` : picked.student}>
                  {seatLabel(picked.seat, picked.student)}
                </span>
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-[13px] font-semibold">
                    {picked.student}
                    {detail?.owned?.length ? <Badge tone="brand" className="!px-1.5 !text-[9px]">{detail.owned.length} 只</Badge> : null}
                  </div>
                  <div className="truncate text-[10.5px] text-ink-faint">{picked.klass} · 点行切换学生</div>
                </div>
                <button type="button" className="ml-auto text-[14px] text-ink-faint hover:text-ink"
                  title="关闭详情" onClick={() => { setPicked(null); setDetail(null); }}>✕</button>
              </div>

              {/* 快捷补发：钉在详情卡顶部。原来放在流水下面，补发一次多一条流水，
                  按钮就被越顶越远；放到姓名下方后，按钮位置固定不动。 */}
              <div className="flex flex-wrap gap-1.5 border-b border-line bg-card-alt/40 px-3.5 py-2">
                <Button size="sm" variant="primary" onClick={() => void grant("points", 1)}>＋1 ★</Button>
                <Button size="sm" onClick={() => void grant("points", 5)}>＋5 ★</Button>
                <Button size="sm" onClick={() => void grant("eggs", 1)}>发蛋</Button>
                <Button size="sm" onClick={() => void grant("shards", 5)}>发碎片</Button>
              </div>

              {detailLoading ? (
                <div className="px-3.5 py-8 text-center text-[11px] text-ink-faint">读取中…</div>
              ) : (
                <div ref={detailRef} className="thin-scroll max-h-[60vh] min-h-0 flex-1 overflow-auto xl:max-h-none">
                  {/* 钱包三数 */}
                  <div className="grid grid-cols-3 divide-x divide-line border-b border-line">
                    {[
                      ["星", detail?.wallet?.points ?? 0, "★"],
                      ["碎片", detail?.wallet?.shards ?? 0, "◆"],
                      ["蛋", detail?.wallet?.eggs ?? 0, "枚"],
                    ].map(([k, v, u]) => (
                      <div key={String(k)} className="px-3 py-2">
                        <div className="text-[10.5px] text-ink-faint">{k}</div>
                        <div className="text-[15px] font-semibold tabular-nums">{v}<small className="ml-0.5 text-[10px] font-normal text-ink-sub">{u}</small></div>
                      </div>
                    ))}
                  </div>
                  {/* 距盲盒进度 */}
                  <div className="flex items-center gap-2 border-b border-line px-3.5 py-2 text-[11px] text-ink-sub">
                    <div className="h-1.5 w-16 overflow-hidden rounded bg-card-alt" role="progressbar"
                      aria-valuenow={detail?.wallet?.points ?? 0}
                      aria-valuemin={0} aria-valuemax={Math.max(1, petNum(config, "box_cost_stars"))}>
                      <div className="h-full rounded bg-brand" style={{
                        width: `${Math.min(100, (detail?.wallet?.points ?? 0) / Math.max(1, petNum(config, "box_cost_stars")) * 100)}%`,
                      }} />
                    </div>
                    <span>
                      {(detail?.wallet?.points ?? 0) >= petNum(config, "box_cost_stars")
                        ? `已够开 ${Math.floor((detail?.wallet?.points ?? 0) / petNum(config, "box_cost_stars"))} 次盲盒（${petNum(config, "box_cost_stars")}★/次）`
                        : `距盲盒还差 ${petNum(config, "box_cost_stars") - (detail?.wallet?.points ?? 0)} ★`}
                    </span>
                  </div>
                  {/* 宠物墙 */}
                  <div className="border-b border-line px-3.5 py-2">
                    <div className="mb-1.5 flex items-center text-[11px] text-ink-faint">
                      宠物墙 <span className="ml-1.5">{detail?.owned?.length || 0} 只</span>
                    </div>
                    <div className="grid grid-cols-6 gap-1.5">
                      {(detail?.owned || []).slice(0, 6).map((p) => (
                        <div key={p.petId} title={`${p.name} Lv.${p.level}`}
                          className={`flex h-14 flex-col items-center justify-center rounded-[9px] border ${p.rarity === "rare" ? "border-rarity-rare-line bg-rarity-rare-soft" : p.rarity === "shine" ? "border-rarity-shine-line bg-rarity-shine-soft" : "border-line bg-card-alt"}`}>
                          <MiniPet petId={p.petId} size={24} />
                          <span className="text-[9px] text-ink-faint">Lv.{p.level}</span>
                        </div>
                      ))}
                      {Array.from({ length: Math.max(0, 6 - (detail?.owned?.length || 0)) }).map((_, i) => (
                        <div key={`e${i}`} className="grid h-14 place-items-center rounded-[9px] border border-dashed border-line text-[10px] text-ink-faint">＋</div>
                      ))}
                    </div>
                  </div>
                  {/* 羁绊 */}
                  <div className="border-b border-line px-3.5 py-2">
                    <div className="mb-1.5 flex items-center text-[11px] text-ink-faint">
                      羁绊 <span className="ml-1.5">{detail?.bonds?.active?.length || 0} 项激活</span>
                    </div>
                    {(detail?.bonds?.active || []).length ? (
                      <div className="flex flex-wrap gap-1.5">
                        {(detail?.bonds?.active || []).map((b) => (
                          <Badge key={b.bondId} tone="ok" className="!px-1.5 !text-[10px]">{b.name}</Badge>
                        ))}
                      </div>
                    ) : <span className="text-[10.5px] text-ink-faint">暂无已激活羁绊</span>}
                  </div>
                  {/* 个人流水（本堂 / 全部，后端已按 scope 过滤） */}
                  <div className="px-3.5 py-2">
                    <div className="mb-1 text-[11px] text-ink-faint">个人流水 · {scope === "session" ? "本堂" : "全部"}</div>
                    {(detail?.ledger || []).length ? (
                      <div className="divide-y divide-line">
                        {(detail?.ledger || []).slice(0, 20).map((r) => {
                          const { delta, bits } = ledgerBits(r);
                          return (
                            <div key={String(r.id)} className="flex items-center gap-2 py-1.5 text-[11px]">
                              <span className="w-9 shrink-0 tabular-nums text-[10px] text-ink-faint">
                                {new Date(Number(r.ts || 0) * 1000).toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit" })}
                              </span>
                              <span className="min-w-0 flex-1 truncate" title={String(r.detailText || "")}>
                                {formatLedgerKind(String(r.kind || ""), r.detail)}
                              </span>
                              <span className={`shrink-0 tabular-nums ${delta > 0 ? "text-ok" : delta < 0 ? "text-danger" : "text-ink-faint"}`}>
                                {bits.join(" ") || "—"}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    ) : <span className="text-[10.5px] text-ink-faint">暂无流水</span>}
                  </div>
                </div>
              )}
              </>
          )}
        </aside>
      </div>

      {/* ④ 课堂高光：空的时候压成一行，把高度让给学生队列 */}
      <section className="rounded-[12px] border border-line bg-card px-3.5 py-2.5">
        <div className={`flex items-center text-[12px] font-semibold ${highlights.length ? "mb-2" : ""}`}>
          课堂高光 <span className="ml-1.5 text-[10.5px] font-normal text-ink-faint">最近 {highlights.length} 条 · 课后复盘用</span>
          {!highlights.length ? <span className="ml-auto text-[11px] font-normal text-ink-faint">本堂暂无高光事件</span> : null}
        </div>
        {highlights.length ? (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
            {highlights.map((h: PetHighlight) => (
              <div key={h.id} className="flex items-center gap-2 rounded-[10px] border border-line bg-card-alt px-2.5 py-2">
                <MiniPet petId={h.petId} size={28} />
                <div className="min-w-0">
                  <div className="truncate text-[11.5px] font-medium">{h.student} · {h.text || h.event}</div>
                  <div className="truncate text-[10px] text-ink-faint">
                    {h.rarity === "rare" ? "稀有" : h.rarity === "shine" ? "闪光" : "普通"}
                    {h.petName ? ` · ${h.petName}` : ""}
                  </div>
                </div>
                <span className="ml-auto shrink-0 text-[10px] tabular-nums text-ink-faint">
                  {new Date(h.ts * 1000).toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit" })}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </section>

      {msg ? (
        <div className="flex items-center gap-3 rounded-[8px] border border-danger/25 bg-danger-soft/50 px-3 py-2 text-[12px] leading-4 text-danger">
          <span className="min-w-0 flex-1">{msg}</span>
          <button type="button" onClick={() => void load()}
            className="shrink-0 rounded border border-danger/40 px-2 py-0.5 text-[11px] hover:bg-danger/10">重试</button>
        </div>
      ) : null}

      <PetRulesDrawer open={rulesOpen} onClose={() => setRulesOpen(false)} config={config} />
      <PetCatalogDrawer open={catalogOpen} onClose={() => setCatalogOpen(false)} />
    </div>
  );
}

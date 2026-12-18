/* 教师端「学情 · 宠物」页（6.2.7 学生队列重设计 · 详情抽屉版）
 *
 * 设计依据：docs/6.2.6-宠物页学生队列重设计.md + 设计稿/6.2.6-宠物页-学生队列重设计.html
 *   ① 行内高频操作：每行右侧常驻（悬停/选中显形）「＋★ / ＋🥚 / 详情 ›」，
 *      补星、发蛋不开抽屉、不移视线；
 *   ② 详情统一走右侧 560 抽屉（复用 ui/feedback 的 Drawer），抽屉顶部带
 *      「上一位 / 下一位」翻页 + 第 N / M 位，连看学生不用关了重开；
 *   ③ 重点学生减负：筛选条「全部 / 需关注 / 未参与 / 有蛋未孵」+ 搜索，
 *      需关注（未参与 OR 有蛋未孵 OR 星数落后）默认置顶。
 *
 * 权限已从三层简化为页头一个开关：关 = 学生端点入口弹 toast 且不进页面，
 * 服务端 pet_op 也认同一开关（绕过 UI 也拦得住）。
 * 断线不清空：15 秒一轮聚合请求，OFFLINE 静默保留上次数据，页头标"数据截止"。 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Badge, Button, Switch, TextInput } from "@/components/ui/kit";
import { Drawer, useToast } from "@/components/ui/feedback";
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

/* 学生队列六列：座号 / 学生 / 星 / 蛋·碎片 / 展示宠物 / 快捷操作（设计稿 1:1） */
const QUEUE_COLS =
  "grid-cols-[38px_minmax(120px,1.4fr)_90px_110px_minmax(140px,1fr)_130px]";

/* ---------------- 小组件 ---------------- */
function Kpi({ label, value, hint, hintWarn, warn, onClick }: {
  label: string; value: ReactNode; hint?: string; hintWarn?: boolean; warn?: boolean; onClick?: () => void;
}) {
  const inner = (
    <>
      <div className="flex items-center gap-1.5 text-[11px] leading-4 text-ink-faint">
        {label}{onClick ? <span className="ml-auto text-brand">›</span> : null}
      </div>
      <div className={`mt-0.5 truncate text-[20px] font-semibold leading-7 tracking-tight ${warn ? "text-warn" : "text-ink"}`}>
        {value}
      </div>
      {hint ? <div className={`mt-0.5 truncate text-[10.5px] leading-4 ${hintWarn ? "text-warn" : "text-ink-sub"}`}>{hint}</div> : null}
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

/* 设计稿筛选条只有四档：全部 / 需关注 / 未参与 / 有蛋未孵 */
const FILTERS = [
  { key: "all", label: "全部" },
  { key: "focus", label: "需关注" },
  { key: "idle", label: "未参与" },
  { key: "egg", label: "有蛋未孵" },
] as const;
type FilterKey = typeof FILTERS[number]["key"];

const rowKey = (r: { klass: string; student: string }) => `${r.klass}\u0000${r.student}`;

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
    /* 换班后旧学生详情属于别班，留着会串数据 */
    setPicked(null);
    setDetail(null);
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
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<{ klass: string; student: string; seat?: string } | null>(null);
  const [detail, setDetail] = useState<PetStudentDetail | null>(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const toast = useToast();
  const rowRefs = useRef(new Map<string, HTMLDivElement>());
  /* 抽屉打开期间冻结队列顺序（键列表）：补发后学生可能从「需关注 / 未参与」里毕业，
     若立刻重排，抽屉里的「第 N / M 位」会跳位、「下一位」会失去落点。关抽屉或换筛选时解冻重排。 */
  const orderRef = useRef<{ sig: string; keys: string[] }>({ sig: "", keys: [] });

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

  /* 选中学生 → 拉学生详情（klass+student 双键，避免同名跨班串号）。
     抽屉开关由 picked 驱动；随 picked / scope 变化自动重取（切「本堂 / 全部」后流水换口径）。 */
  const openStudent = useCallback((row: PetOverviewRow) => {
    setPicked((prev) => {
      const same = prev && prev.klass === row.klass && prev.student === row.student;
      if (!same) setDetail(null);
      return { klass: row.klass, student: row.student, seat: row.seat };
    });
  }, []);
  useEffect(() => {
    if (!picked) { setDetail(null); return; }
    let alive = true;
    petApi.studentDetail(picked.klass, picked.student, scope)
      .then((d) => { if (alive) setDetail(d); })
      .catch((e) => { if (alive && !isPetOfflineError(e)) setDetail(null); });
    return () => { alive = false; };
  }, [picked, scope]);

  /* 抽屉翻页 / 点行后：列表里选中行同步高亮并滚进可视区 */
  useEffect(() => {
    if (!picked) return;
    rowRefs.current.get(rowKey(picked))?.scrollIntoView({ block: "nearest" });
  }, [picked]);

  /* 补发后立刻刷新：指标带 / 队列 / 抽屉详情同步，不等 15 秒轮询 */
  const afterGrant = useCallback(async () => {
    await load();
    if (picked) {
      try { setDetail(await petApi.studentDetail(picked.klass, picked.student, scope)); } catch { /* 静默 */ }
    }
  }, [load, picked, scope]);

  /* 行内 ＋★ / ＋🥚 与抽屉内快捷补发共用；who 缺省 = 当前抽屉里的学生 */
  const grant = async (
    kind: "points" | "shards" | "eggs",
    amount: number,
    who?: { klass: string; student: string },
  ) => {
    const t = who || picked;
    if (!t) return;
    try {
      await petApi.grant({ klass: t.klass, student: t.student, kind, amount, reason: "教师端宠物页补发" });
      const label = kind === "points" ? `+${amount} ★` : kind === "eggs" ? `+${amount} 枚蛋` : `+${amount} ◆`;
      toast.push({ message: `已给 ${t.student} ${label}`, tone: "ok" });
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
  const baseRows = rows;
  const multiClass = useMemo(() => new Set(rows.map((r) => r.klass)).size > 1, [rows]);

  /* 筛选 + 搜索 + 排序（全在前端，名单已全量返回）。
     「未参与」与 KPI 同口径 —— 本堂口径用后端逐行标的 sessionActive，
     没有该字段（全部口径 / 旧内核）才退回累计 points==0；
     「需关注」= 未参与 OR 有蛋未孵 OR 星数落后，与「需关注学生默认置顶」同一口径。 */
  const avg = metrics.rosterTotal ? metrics.pointsOut / metrics.rosterTotal : 0;
  const isIdle = (r: PetOverviewRow) => (r.sessionActive === undefined ? r.points === 0 : !r.sessionActive);
  const isBehind = (r: PetOverviewRow) => avg > 0 && r.points < avg * 0.5;
  const isFocus = (r: PetOverviewRow) => isIdle(r) || r.eggs > 0 || isBehind(r);
  const frozen = !!picked;
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = baseRows.filter((r) => {
      if (q && !r.student.toLowerCase().includes(q) && !(r.seat || "").includes(q)) return false;
      switch (fkey) {
        case "focus": return isFocus(r);
        case "idle": return isIdle(r);
        case "egg": return r.eggs > 0;
        default: return true;
      }
    });
    /* 需关注学生自动置顶；同组内按星数 ↓（再按蛋数 ↓、姓名） */
    list.sort((a, b) => {
      const fa = isFocus(a) ? 0 : 1, fb = isFocus(b) ? 0 : 1;
      return fa - fb || b.points - a.points || b.eggs - a.eggs || a.student.localeCompare(b.student, "zh");
    });
    const sig = `${pickKlass}\u0001${scope}\u0001${fkey}\u0001${q}\u0001${frozen ? "open" : "closed"}`;
    if (frozen && orderRef.current.sig === sig) {
      const map = new Map(rows.map((r) => [rowKey(r), r]));
      const kept = orderRef.current.keys.map((k) => map.get(k)).filter((x): x is PetOverviewRow => !!x);
      if (kept.length === orderRef.current.keys.length) return kept;
    }
    orderRef.current = { sig, keys: list.map(rowKey) };
    return list;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseRows, search, fkey, avg, pickKlass, scope, frozen]);

  const filterCounts = useMemo(() => ({
    all: baseRows.length,
    focus: baseRows.filter(isFocus).length,
    idle: baseRows.filter(isIdle).length,
    egg: baseRows.filter((r) => r.eggs > 0).length,
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [baseRows, avg]);

  const petOf = (id: string) => catalog.find((p) => p.id === id);
  /* 头像块显示机号（机房里老师按座号叫人，姓氏认不出是哪台机）；
     名单没排座位时才退回姓氏。 */
  const seatLabel = (seat: string | undefined | null, student: string) => {
    const digits = String(seat ?? "").replace(/\D/g, "");
    if (digits) return digits.padStart(2, "0").slice(-2);
    return String(student || "?").slice(0, 1);
  };
  const cutoff = dash?.updatedAt
    ? new Date(dash.updatedAt * 1000).toLocaleTimeString("zh-CN", { hour12: false })
    : "—";

  /* 抽屉定位：当前 shown 列表里的位置 + 该学生的当前行（钱包未取回前先兜底） */
  const pickedRow = picked ? rows.find((r) => r.klass === picked.klass && r.student === picked.student) : undefined;
  const d = picked && detail && detail.klass === picked.klass && detail.student === picked.student ? detail : null;
  const pickedIdx = picked ? shown.findIndex((r) => r.klass === picked.klass && r.student === picked.student) : -1;
  const navTo = (dir: number) => {
    /* 极少数情况（学生被移出名单 / 过滤条件在抽屉外变化）picked 不在 shown 里：
       下一位仍可落到当前筛选的第一位，不把老师卡死在抽屉里 */
    if (pickedIdx < 0) {
      if (dir > 0 && shown.length) openStudent(shown[0]);
      return;
    }
    const next = shown[pickedIdx + dir];
    if (next) openStudent(next);
  };

  /* 「全部班级」= 班级卡片网格（照 5.9.0 进度页）；点卡片进那个班的宠物看板 */
  if (view === "all") {
    return (
      <div className="space-y-3.5 text-[12px]">
        <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h2 className="text-[16px] font-semibold tracking-tight">宠物养成</h2>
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

  /* ★ 6.2.7：列表占满主区宽度（不再左右分栏），宽屏下撑满剩余高度，
     学生队列自身内部滚动；详情统一走右侧抽屉。窄屏退回列表限高滚动。 */
  return (
    <div className="flex flex-col gap-3.5 text-[12px] xl:h-full">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-[16px] font-semibold tracking-tight">宠物养成</h2>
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

      {/* 指标带 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi label="本堂发出" value={<>{metrics.pointsOut}<small className="ml-1 text-[11px] font-medium text-ink-sub">★</small></>}
          hint={`${metrics.receivers} / ${metrics.rosterTotal} 人获得 · 人均 ${metrics.perCapita} ★`} />
        <Kpi label="还没参与" value={<>{metrics.idle}<small className="ml-1 text-[11px] font-medium text-ink-sub">人</small></>}
          warn hint="点此筛出，课中优先提醒" hintWarn onClick={() => setFkey("idle")} />
        <Kpi label="班级图鉴" value={<>{metrics.catalog}<small className="ml-1 text-[11px] font-medium text-ink-sub">/ 60 只</small></>}
          hint={`稀有 ${metrics.rare} · 闪光 ${metrics.shine} · 本周新增 ${metrics.newThisWeek}`} />
        <Kpi label="待处理" value={<>{metrics.eggs}<small className="ml-1 text-[11px] font-medium text-ink-sub">蛋</small> · {metrics.pending}<small className="ml-1 text-[11px] font-medium text-ink-sub">件</small></>}
          hint={`${metrics.eggPeople} 人有蛋未孵`} onClick={() => setFkey("egg")} />
      </div>

      {/* 学生队列：占满主区宽度与剩余高度 */}
      <section className="flex max-h-[72vh] min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-[12px] border border-line bg-card xl:max-h-none">
        <header className="flex shrink-0 items-center gap-2 border-b border-line px-3.5 py-2.5">
          <h3 className="text-[12.5px] font-semibold">学生队列</h3>
          <Badge tone="muted">{baseRows.length} 人</Badge>
          <span className="ml-auto text-[10.5px] text-ink-faint">排序 星数↓　·　点学生开详情抽屉</span>
        </header>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3.5 py-2">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" onClick={() => setFkey(f.key)}
              aria-pressed={fkey === f.key}
              className={`inline-flex h-6 items-center gap-1 rounded-full border px-2.5 text-[11px] transition-colors ${fkey === f.key
                ? "border-brand bg-brand-soft font-semibold text-brand-dark"
                : "border-line bg-card text-ink-sub hover:bg-card-alt"}`}>
              {f.label} <span className="text-[9.5px] opacity-75">{filterCounts[f.key]}</span>
            </button>
          ))}
          <TextInput value={search} onChange={setSearch} placeholder="⌕ 搜姓名 / 座号"
            ariaLabel="搜索学生" className="ml-auto w-[170px] !h-[26px] !text-[11px]" />
        </div>
        <div className={`grid ${QUEUE_COLS} shrink-0 items-center gap-x-2 border-b border-line bg-card px-3.5 py-[7px] text-[10px] text-ink-faint`}>
          <span />
          <span>学生</span>
          <span className="text-right">星</span>
          <span>蛋 · 碎片</span>
          <span>展示宠物</span>
          <span className="text-right">快捷操作</span>
        </div>
        <div className="thin-scroll relative min-h-0 flex-1 overflow-y-auto">
          {shown.map((r) => {
            const key = rowKey(r);
            const selected = picked?.klass === r.klass && picked?.student === r.student;
            const idle = isIdle(r);
            const rarity = String(petOf(r.equippedPetId)?.rarity || "normal");
            const m = rarityMeta(rarity);
            const seatTxt = r.seat ? `${seatLabel(r.seat, r.student)} 号机` : "";
            /* 设计稿副行是「XX 号机」；混班时补班名，避免同座号认错人 */
            const sub = [seatTxt, multiClass ? klassLabel(r.klass) : ""].filter(Boolean).join(" · ") || klassLabel(r.klass);
            return (
              <div key={key}
                ref={(el) => { if (el) rowRefs.current.set(key, el); else rowRefs.current.delete(key); }}
                tabIndex={0}
                aria-current={selected ? "true" : undefined}
                className={`group relative grid ${QUEUE_COLS} h-11 cursor-pointer items-center gap-x-2 border-b border-line px-3.5 outline-none transition-colors duration-150 focus-visible:bg-brand-soft/40 ${selected ? "bg-brand-soft" : "hover:bg-card-alt/50"}`}
                onClick={() => openStudent(r)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openStudent(r); }
                }}>
                {selected ? <span aria-hidden className="absolute bottom-0 left-0 top-0 w-[3px] bg-brand" /> : null}
                <span title={r.seat ? `${r.seat} 号机` : r.student}
                  className={`grid h-[27px] w-[27px] place-items-center rounded-[8px] border text-[10.5px] font-semibold tabular-nums ${selected
                    ? "border-brand bg-card text-brand-dark"
                    : "border-line bg-card-alt text-ink-sub"}`}>
                  {seatLabel(r.seat, r.student)}
                </span>
                <span className="min-w-0">
                  <span className="flex items-center gap-1.5">
                    <span className="truncate text-[12px] font-semibold">{r.student}</span>
                    {idle ? (
                      <span className="inline-flex h-[15px] shrink-0 items-center rounded-[4px] bg-card-alt px-[5px] text-[9px] font-semibold text-ink-faint">未参与</span>
                    ) : r.eggs > 0 ? (
                      <span className="inline-flex h-[15px] shrink-0 items-center rounded-[4px] bg-warn-soft px-[5px] text-[9px] font-semibold text-warn">蛋×{r.eggs}</span>
                    ) : null}
                  </span>
                  <span className="block truncate text-[9.5px] leading-4 text-ink-faint">{sub}</span>
                </span>
                <span className="text-right text-[12.5px] font-bold tabular-nums">
                  {r.points}<small className="ml-0.5 text-[9px] font-medium text-ink-faint">★</small>
                </span>
                <span className="flex items-center gap-2 text-[10.5px] tabular-nums text-ink-sub">
                  <span>🥚<span className="font-semibold text-ink">{r.eggs}</span></span>
                  <span>◆<span className="font-semibold text-ink">{r.shards}</span></span>
                </span>
                <span className="min-w-0">
                  {r.equippedPetId ? (
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-[7px] ${rarity === "rare"
                        ? "bg-rarity-rare-soft" : rarity === "shine" ? "bg-rarity-shine-soft" : "bg-card-alt"}`}>
                        <MiniPet petId={r.equippedPetId} size={20} />
                      </span>
                      <span className={`truncate text-[10.5px] ${m.text}`}>{petOf(r.equippedPetId)?.name || r.equippedPetId}</span>
                    </span>
                  ) : <span className="text-[11px] text-ink-faint">—</span>}
                </span>
                <span className={`flex justify-end gap-1 transition-opacity ${selected
                  ? "opacity-100" : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"}`}
                  onClick={(e) => e.stopPropagation()}>
                  <button type="button" title={`给 ${r.student} 补 1 星`}
                    className="inline-flex h-6 items-center gap-1 rounded-[6px] border border-line bg-card px-[7px] text-[10px] text-brand-dark transition-colors hover:border-brand hover:bg-brand-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand"
                    onClick={() => void grant("points", 1, r)}>＋★</button>
                  <button type="button" title={`给 ${r.student} 发 1 枚蛋`}
                    className="inline-flex h-6 items-center gap-1 rounded-[6px] border border-line bg-card px-[7px] text-[10px] text-warn transition-colors hover:border-warn/40 hover:bg-warn-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand"
                    onClick={() => void grant("eggs", 1, r)}>＋🥚</button>
                  <button type="button" aria-label={`查看 ${r.student} 的详情`}
                    className="inline-flex h-6 items-center gap-1 rounded-[6px] border border-line bg-card px-[7px] text-[10px] text-ink-sub transition-colors hover:bg-card-alt focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand"
                    onClick={() => openStudent(r)}>详情 ›</button>
                </span>
              </div>
            );
          })}
          {!shown.length ? (
            <div className="px-4 py-8 text-center text-[11px] text-ink-faint">
              {rows.length ? "这个筛选下没有学生" : "暂无名单数据，导入学生名单或发放一次奖励后即可查看"}
            </div>
          ) : null}
        </div>
        <div className="flex h-[30px] shrink-0 items-center gap-2 border-t border-line px-3.5 text-[10px] text-ink-faint">
          <span>已显示 {shown.length} / {baseRows.length} 人</span>
          <span className="ml-auto">需关注学生自动置顶 · 名单与钱包同源</span>
        </div>
      </section>

      {/* 课堂高光：有高光事件才占一行（正常课堂界面与设计稿一致不留空卡） */}
      {highlights.length ? (
        <section className="shrink-0 rounded-[12px] border border-line bg-card px-3.5 py-2.5">
          <div className="mb-2 flex items-center text-[12px] font-semibold">
            课堂高光 <span className="ml-1.5 text-[10.5px] font-normal text-ink-faint">最近 {highlights.length} 条 · 课后复盘用</span>
          </div>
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
        </section>
      ) : null}

      {msg ? (
        <div className="flex items-center gap-3 rounded-[8px] border border-danger/25 bg-danger-soft/50 px-3 py-2 text-[12px] leading-4 text-danger">
          <span className="min-w-0 flex-1">{msg}</span>
          <button type="button" onClick={() => void load()}
            className="shrink-0 rounded border border-danger/40 px-2 py-0.5 text-[11px] hover:bg-danger/10">重试</button>
        </div>
      ) : null}

      {/* 详情抽屉：560 宽右侧滑出，复用项目 Drawer（点蒙层不关 / ESC 可关 / 底部「关闭详情」） */}
      {picked ? (
        <Drawer
          open
          onClose={() => { setPicked(null); setDetail(null); }}
          width={560}
          footerClose="关闭详情"
          footer={<span className="text-[10px] text-ink-faint">点蒙层不关闭 · 抽屉内可翻到上一位 / 下一位</span>}
          leading={
            <span title={picked.seat ? `${picked.seat} 号机` : picked.student}
              className="grid h-9 w-9 place-items-center rounded-[9px] border border-brand/25 bg-brand-soft text-[12px] font-semibold tabular-nums text-brand-dark">
              {seatLabel(picked.seat, picked.student)}
            </span>
          }
          title={
            <span className="flex items-center gap-1.5">
              {picked.student}
              {pickedRow && isIdle(pickedRow) ? (
                <span className="inline-flex h-[15px] items-center rounded-[4px] bg-card-alt px-[5px] text-[9px] font-semibold text-ink-faint">未参与</span>
              ) : (d?.owned?.length ?? pickedRow?.pets ?? 0) > 0 ? (
                <span className="inline-flex h-[15px] items-center rounded-[4px] bg-warn-soft px-[5px] text-[9px] font-semibold text-warn">{d?.owned?.length ?? pickedRow?.pets} 只</span>
              ) : null}
            </span>
          }
          subtitle={[klassLabel(picked.klass), picked.seat ? `${seatLabel(picked.seat, picked.student)} 号机` : ""].filter(Boolean).join(" · ")}
        >
          {/* 抽屉内翻页：在当前筛选结果里定位，到头禁用；翻页同步列表高亮并滚到可见 */}
          <div className="mb-3 flex items-center gap-1.5 rounded-[9px] border border-line bg-card-alt px-2 py-1.5">
            <button type="button" disabled={pickedIdx <= 0} onClick={() => navTo(-1)}
              className="h-6 rounded-[6px] border border-line bg-card px-2 text-[10.5px] text-ink-sub transition-colors hover:border-brand hover:text-brand-dark disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-line disabled:hover:text-ink-sub">‹ 上一位</button>
            <button type="button" disabled={pickedIdx < 0 ? shown.length === 0 : pickedIdx >= shown.length - 1} onClick={() => navTo(1)}
              className="h-6 rounded-[6px] border border-line bg-card px-2 text-[10.5px] text-ink-sub transition-colors hover:border-brand hover:text-brand-dark disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-line disabled:hover:text-ink-sub">下一位 ›</button>
            <span className="ml-auto text-[10.5px] text-ink-faint">
              第 {pickedIdx >= 0 ? pickedIdx + 1 : "—"} / {shown.length} 位{fkey !== "all" ? `（${FILTERS.find((f) => f.key === fkey)?.label}）` : ""}
            </span>
          </div>

          {/* 钱包三数：详情未取回前先用行数据兜底，避免闪 0 */}
          <div className="mb-3 grid grid-cols-3 divide-x divide-line overflow-hidden rounded-[10px] border border-line">
            {([
              ["星", d?.wallet?.points ?? pickedRow?.points ?? 0, "★"],
              ["碎片", d?.wallet?.shards ?? pickedRow?.shards ?? 0, "◆"],
              ["蛋", d?.wallet?.eggs ?? pickedRow?.eggs ?? 0, "枚"],
            ] as const).map(([k, v, u]) => (
              <div key={k} className="px-3 py-2.5">
                <div className="text-[10px] text-ink-faint">{k}</div>
                <div className="text-[18px] font-semibold leading-[1.3] tabular-nums">{v}<small className="ml-0.5 text-[9.5px] font-medium text-ink-sub">{u}</small></div>
              </div>
            ))}
          </div>

          {/* 快捷补发 */}
          <div className="mb-3.5 flex flex-wrap gap-1.5">
            <Button size="sm" variant="primary" onClick={() => void grant("points", 1)}>＋1 ★</Button>
            <Button size="sm" variant="secondary" onClick={() => void grant("points", 5)}>＋5 ★</Button>
            <Button size="sm" variant="secondary" onClick={() => void grant("eggs", 1)}>发蛋</Button>
            <Button size="sm" variant="secondary" onClick={() => void grant("shards", 5)}>发碎片</Button>
          </div>

          {/* 宠物墙 */}
          <div className="mb-3.5">
            <div className="mb-1.5 flex items-center text-[11px] font-semibold text-ink-sub">
              宠物墙 <span className="ml-auto font-medium text-ink-faint">{d?.owned?.length || 0} 只</span>
            </div>
            <div className="grid grid-cols-6 gap-1.5">
              {(d?.owned || []).slice(0, 6).map((p) => (
                <div key={p.petId} title={`${p.name} Lv.${p.level}`}
                  className={`flex h-[50px] flex-col items-center justify-center gap-px rounded-[8px] border ${p.rarity === "rare" ? "border-rarity-rare-line bg-rarity-rare-soft" : p.rarity === "shine" ? "border-rarity-shine-line bg-rarity-shine-soft" : "border-line bg-card-alt"}`}>
                  <MiniPet petId={p.petId} size={24} />
                  <span className="text-[9px] leading-none text-ink-faint">Lv.{p.level}</span>
                </div>
              ))}
              {Array.from({ length: Math.max(0, 6 - (d?.owned?.length || 0)) }).map((_, i) => (
                <div key={`e${i}`} className="grid h-[50px] place-items-center rounded-[8px] border border-line bg-card-alt text-[9px] text-ink-faint">＋</div>
              ))}
            </div>
          </div>

          {/* 已激活羁绊 */}
          <div className="mb-3.5">
            <div className="mb-1.5 flex items-center text-[11px] font-semibold text-ink-sub">
              已激活羁绊 <span className="ml-auto font-medium text-ink-faint">{d?.bonds?.active?.length || 0} 项</span>
            </div>
            {(d?.bonds?.active || []).length ? (
              <div className="flex flex-wrap gap-1.5">
                {(d?.bonds?.active || []).map((b) => (
                  <span key={b.bondId}
                    className="inline-flex h-[21px] items-center rounded-[6px] bg-ok-soft px-2 text-[10px] text-ok">{b.name}</span>
                ))}
              </div>
            ) : <span className="text-[10.5px] text-ink-faint">暂无已激活羁绊</span>}
          </div>

          {/* 本堂流水（本堂 / 全部，后端已按 scope 过滤） */}
          <div>
            <div className="mb-1.5 flex items-center text-[11px] font-semibold text-ink-sub">
              {scope === "session" ? "本堂流水" : "全部流水"}
            </div>
            <div className="overflow-hidden rounded-[9px] border border-line">
              {(d?.ledger || []).length ? (
                (d?.ledger || []).slice(0, 20).map((r) => {
                  const { delta, bits } = ledgerBits(r);
                  return (
                    <div key={String(r.id)} className="flex items-center gap-2 border-b border-line px-2.5 py-[7px] text-[10.5px] last:border-b-0">
                      <span className="w-[38px] shrink-0 text-[9.5px] tabular-nums text-ink-faint">
                        {new Date(Number(r.ts || 0) * 1000).toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit" })}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-ink-sub" title={String(r.detailText || "")}>
                        {formatLedgerKind(String(r.kind || ""), r.detail)}
                      </span>
                      <span className={`shrink-0 font-semibold tabular-nums ${delta > 0 ? "text-ok" : delta < 0 ? "text-danger" : "text-ink-faint"}`}>
                        {bits.join(" ") || "—"}
                      </span>
                    </div>
                  );
                })
              ) : (
                <div className="px-2.5 py-2.5 text-[10.5px] text-ink-faint">暂无流水</div>
              )}
            </div>
          </div>
        </Drawer>
      ) : null}

      <PetRulesDrawer open={rulesOpen} onClose={() => setRulesOpen(false)} config={config} />
      <PetCatalogDrawer open={catalogOpen} onClose={() => setCatalogOpen(false)} />
    </div>
  );
}
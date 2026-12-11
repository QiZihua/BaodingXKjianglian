/* 教师端宠物页（5.8.0）：看余额 + 看积分变化明细，规则收进抽屉。
 * 上课状态由 filter.day 决定：有 day = 只看本堂学生；无 day = 全部学生。
 * 搜索支持姓名 / 机号 / 班级，选中学生后只看他的流水。 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { rarityMeta } from "@/lib/petRare";
import PetRulesDrawer from "@/components/teacher/pet/PetRulesDrawer";
import PetAccessDrawer from "@/components/teacher/pet/PetAccessDrawer";
import {
  petApi, isPetOfflineError, type PetCatalogItem, type PetOverviewRow, distanceToBox, formatLedgerKind, petNum,
} from "@/lib/apiPets";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import type { TeacherStudent } from "@/lib/apiTeacher";

type Config = Record<string, unknown>;
type LedgerRow = Record<string, unknown>;

/** 与学情页其它标签一致：15 秒一轮，课中上报后余额/流水能自己跟上。 */
const REFRESH_GAP = 15000;

/** 快照指标：同一行内等宽、等间距，靠分隔线分区而不是卡片套卡片。 */
function SnapshotCell({ label, value, hint, compact }: {
  label: string; value: ReactNode; hint?: string; compact?: boolean;
}) {
  return (
    <div className="min-w-0 px-4 py-3">
      <div className="text-[11px] leading-4 text-ink-faint">{label}</div>
      <div className={`mt-1 truncate font-semibold leading-7 tracking-tight text-ink ${compact ? "text-[15px]" : "text-[20px]"}`}>
        {value}
      </div>
      {hint ? <div className="mt-0.5 truncate text-[11px] leading-4 text-ink-sub">{hint}</div> : null}
    </div>
  );
}

export default function PetPage({ klass, filter, inClass }: {
  klass: string; filter: TeacherFilter; inClass: boolean;
}) {
  const [config, setConfig] = useState<Config>({});
  const [rows, setRows] = useState<PetOverviewRow[]>([]);
  const [ledger, setLedger] = useState<LedgerRow[]>([]);
  const [catalog, setCatalog] = useState<PetCatalogItem[]>([]);
  const [students, setStudents] = useState<TeacherStudent[]>([]);
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState("");       // 选中的学生姓名（空 = 全部）
  const [msg, setMsg] = useState("");
  const [rulesOpen, setRulesOpen] = useState(false);
  const [accessOpen, setAccessOpen] = useState(false);

  /* ★ 名单口径：课中后端 _filter 会强制本堂班级 + 上课后的时间，
     前端照常传 filter 即可；下课则拿到全部学生。名单与钱包同源，
     搜索才能按机号定位。

     ★ 5.8.3 修复（真机上课中宠物页全空 + "内核未连接"红条）：
       旧实现用 Promise.all，五个请求里只要有一次 fetch 失败（内核重启换端口、
       课中上报高峰的瞬时抖动），整体 reject → 一个 setXxx 都不执行 → 整页清空，
       还把 OFFLINE 文案当错误弹出来。改为 allSettled 逐项落地：
       · 每项成功只更新自己的区块，互不拖累；
       · OFFLINE 按项目 5.5.2 统一口径静默跳过，保留上一次的数据等下次轮询；
       · 只有真实业务错误（非 OFFLINE）才汇总一条简短提示。 */
  const load = useCallback(async (student = "") => {
    const [c, o, l, cat, stu] = await Promise.allSettled([
      petApi.config(), petApi.overview(klass),
      petApi.ledger(klass, student, student ? 200 : 100),
      petApi.catalog(), teacherApi.students(filter),
    ]);
    const errs: string[] = [];
    const keep = (r: PromiseSettledResult<unknown>, apply: (v: any) => void) => {
      if (r.status === "fulfilled") apply(r.value);
      else if (!isPetOfflineError(r.reason)) errs.push((r.reason as Error)?.message || "读取失败");
    };
    keep(c, (v) => setConfig(v));
    keep(o, (v) => setRows(v.items || []));
    keep(l, (v) => setLedger(v.items || []));
    keep(cat, (v) => setCatalog(v.items || []));
    keep(stu, (v) => setStudents(v.items || []));
    /* 全部 OFFLINE 时不清空、不弹打扰提示，静默等下一次轮询恢复 */
    setMsg(errs.length ? `部分数据暂不可用：${errs[0]}` : "");
  }, [klass, filter]);

  /* ★ 5.8.3：加上 15 秒轮询（与学情页其它标签一致）。
     旧实现只加载一次，课中首次请求若撞上内核重启/上报高峰导致 fetch 失败，
     就永久停在空态 —— 老师切来切去也不会重拉，只能重启软件。 */
  useEffect(() => {
    void load(picked);
    const t = window.setInterval(() => void load(picked), REFRESH_GAP);
    return () => window.clearInterval(t);
  }, [load, picked]);

  /* 搜索：姓名 / 机号（host）/ 班级，大小写无关 */
  const found = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return students;
    return students.filter((s) =>
      s.student.toLowerCase().includes(q) ||
      s.host.toLowerCase().includes(q) ||
      s.klass.toLowerCase().includes(q),
    );
  }, [students, search]);

  const first = rows[0];
  /* ★ 5.8.0：修复积分增减永远显示「—」的 bug —— 后端返回的是
     points / shards / eggs（见 src/teacher/db_parts/pets.py::pet_ledger），
     前端旧代码读 delta_points 等不存在的字段。 */
  const recent = ledger.slice(0, 50);
  const petOf = (id: string) => catalog.find((p) => p.id === id);
  const petName = (id: string) => petOf(id)?.name || id || "—";
  /* ★ 5.5.3：教师端也要能一眼分出稀有度 —— 否则老师看不懂学生在兴奋什么。
     名字按稀有度着色，与外框/角标同一套（lib/petRare）。 */
  const petNameNode = (id: string) => {
    const p = petOf(id);
    if (!p) return <span className="text-ink-faint">—</span>;
    const m = rarityMeta(p.rarity);
    return <span className={m.text}>{p.name}</span>;
  };

  return (
    <div className="space-y-4 text-[12px]">
      {/* 页头：标题 + 真实业务摘要；主操作稳定在右侧，规则/权限退为次级 */}
      <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2">
            <h2 className="text-[15px] font-semibold tracking-tight">宠物养成</h2>
            <Badge>{klass || "全部"} 班</Badge>
            <Badge tone={inClass ? "warn" : "muted"}>
              {inClass ? "本堂上课学生" : "全部学生（未上课）"}
            </Badge>
          </div>
          <p className="mt-1 text-[12px] leading-4 text-ink-sub">
            星数与积分同一余额 · 下方「积分变化明细」按姓名 / 机号查指定学生
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => setRulesOpen(true)}>规则</Button>
          <Button size="sm" variant="secondary" onClick={() => setAccessOpen(true)}>权限</Button>
        </div>
      </header>

      {/* 班级快照：原三张「样本学生」卡不写学生名、与表格首行重复。
          改为一条连续分区，并在标题栏标出数据取自谁，让读数可归因。 */}
      <section className="overflow-hidden rounded-[12px] border border-line bg-card" aria-label="班级快照">
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2">
          <h3 className="text-[12px] font-semibold">班级快照</h3>
          <span className="truncate text-[11px] text-ink-faint">
            取自 {first?.student || "—"} · 明细见下表
          </span>
        </div>
        <div className="grid grid-cols-3 divide-x divide-line">
          <SnapshotCell
            label="当前星数"
            value={`${first?.points ?? 0} ★`}
            hint={`距盲盒还差 ${distanceToBox(first, config)} ★`}
          />
          <SnapshotCell
            label="碎片 / 蛋"
            value={`${first?.shards ?? 0} / ${first?.eggs ?? 0}`}
            hint={first?.eggs ? `${first.eggs} 枚蛋待孵化` : "暂无待孵化"}
          />
          <SnapshotCell
            label="展示宠物"
            compact
            value={
              <span className="flex items-center gap-2">
                {first?.equippedPetId ? (
                  <img src={`/pets/${first.equippedPetId}.png`} alt="" className="h-7 w-7 shrink-0 object-contain" />
                ) : null}
                <span className="truncate">{first?.equippedPetId ? petNameNode(first.equippedPetId) : "—"}</span>
              </span>
            }
            hint={first?.equippedPetId ? `最高 Lv.${first.maxLevel || 1}` : "尚未佩戴"}
          />
        </div>
      </section>

      {/* 学生明细：表格是页面主角。数字右对齐 + 等宽数字，进度条与差值分列，
          避免原先把进度条、数字、★ 挤在同一格造成的参差。 */}
      <section className="overflow-hidden rounded-[12px] border border-line bg-card">
        <div className="flex items-center gap-2 border-b border-line px-4 py-2">
          <h3 className="text-[12px] font-semibold">本班学生</h3>
          <span className="text-[11px] text-ink-faint">{rows.length} 人</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] table-fixed text-left">
            <colgroup>
              <col className="w-[18%]" /><col className="w-[10%]" /><col className="w-[26%]" />
              <col className="w-[9%]" /><col className="w-[22%]" /><col className="w-[15%]" />
            </colgroup>
            <thead className="border-b border-line text-[11px] text-ink-faint">
              <tr>
                <th className="px-4 py-2 font-medium">学生</th>
                <th className="px-2 py-2 text-right font-medium">星</th>
                <th className="px-3 py-2 font-medium">距盲盒</th>
                <th className="px-2 py-2 text-right font-medium">蛋</th>
                <th className="px-2 py-2 text-right font-medium">收集</th>
                <th className="px-3 py-2 font-medium">展示宠物</th>
                <th className="px-3 py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.student} className="border-b border-line transition-colors dur-fast last:border-b-0 hover:bg-card-alt/70">
                  <td className="truncate px-4 py-2.5 font-medium">{r.student}</td>
                  <td className="px-2 py-2.5 text-right tabular-nums">{r.points}</td>
                  <td className="px-3 py-2.5">
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded bg-line">
                        <div className="h-full rounded bg-brand" style={{
                          width: `${Math.min(100, r.points / Math.max(1, petNum(config, "box_cost_stars")) * 100)}%`,
                        }} />
                      </div>
                      <span className="w-9 shrink-0 text-right text-[11px] tabular-nums text-ink-sub">
                        {distanceToBox(r, config)}★
                      </span>
                    </div>
                  </td>
                  <td className="px-2 py-2.5 text-right tabular-nums">{r.eggs}</td>
                  {/* ★ 5.5.3：宠物数 —— 一眼看出谁在认真收集，也是"班级宠物榜"的排序依据 */}
                  <td className="px-2 py-2.5 text-right tabular-nums text-ink-sub">{r.pets || 0}</td>
                  <td className="truncate px-3 py-2.5 text-ink-sub">
                    {r.equippedPetId ? (
                      <>{petNameNode(r.equippedPetId)}<span className="text-ink-sub"> · Lv.{r.maxLevel || 1}</span></>
                    ) : "—"}
                  </td>
                  <td className="px-3 py-2 text-right text-[11px] text-ink-faint">
                    在「学生」页发
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length ? (
          <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
            <span className="text-[12px] text-ink-sub">本班还没有宠物数据，到「学生」页发一次奖励就能开始积累。</span>
          </div>
        ) : null}
      </section>

      {/* 积分变化明细（5.8.0）：搜索姓名/机号 → 选中学生 → 只看他的流水。
          未选中时显示全部学生的近期流水（课中按 day 已锁定本堂范围）。 */}
      <section className="overflow-hidden rounded-[12px] border border-line bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
          <h3 className="text-[12px] font-semibold">积分变化明细</h3>
          <TextInput
            value={search}
            onChange={(v) => { setSearch(v); if (picked && !v.trim()) setPicked(""); }}
            placeholder="搜索姓名 / 机号（如 03 或 张三）"
            ariaLabel="搜索学生姓名或机号"
            className="ml-2 w-[230px]"
          />
          {picked ? (
            <Button size="sm" variant="ghost" onClick={() => setPicked("")}>清除筛选</Button>
          ) : null}
          <span className="ml-auto text-[11px] text-ink-faint">
            {picked ? `${picked} · ${recent.length} 条` : `全部 · 最近 ${recent.length} 条`}
          </span>
        </div>

        {/* 搜索结果：点一下就锁定该学生的明细；显示余额与机号便于核对 */}
        {search.trim() ? (
          <div className="thin-scroll max-h-[168px] overflow-y-auto border-b border-line bg-card-alt/40">
            {found.length ? found.slice(0, 12).map((s) => {
              const w = rows.find((r) => r.student === s.student && r.klass === s.klass);
              return (
                <button key={`${s.klass}\0${s.student}`} type="button"
                  onClick={() => { setPicked(s.student); setSearch(""); }}
                  className={`flex w-full items-center gap-2 px-4 py-1.5 text-left text-[12px] hover:bg-brand-soft ${picked === s.student ? "bg-brand-soft" : ""}`}>
                  <span className="font-medium text-ink">{s.student}</span>
                  <span className="tnum text-ink-faint">{s.host || "—"}</span>
                  <span className="text-ink-faint">{s.klass}</span>
                  <span className="ml-auto tnum text-brand-dark">{w?.points ?? 0}★</span>
                </button>
              );
            }) : (
              <div className="px-4 py-3 text-[11px] text-ink-faint">没有匹配的学生</div>
            )}
          </div>
        ) : null}

        {recent.length ? (
          <div className="thin-scroll max-h-[360px] divide-y divide-line overflow-y-auto">
            {recent.map((r, i) => {
              /* ★ 后端字段名：points / shards / eggs（不是 delta_*） */
              const dp = Number(r.points || 0);
              const ds = Number(r.shards || 0);
              const de = Number(r.eggs || 0);
              const delta = dp || ds || de;
              const bits: string[] = [];
              if (dp) bits.push(`${dp > 0 ? "+" : ""}${dp}★`);
              if (ds) bits.push(`${ds > 0 ? "+" : ""}${ds}◆`);
              if (de) bits.push(`${de > 0 ? "+" : ""}${de}蛋`);
              return (
                <div key={`${r.id || i}`} className="flex items-center justify-between gap-4 px-4 py-[7px] text-[12px] leading-4"
                  title={String(r.detail || "")}>
                  <span className="min-w-0 truncate">
                    <span className="font-medium text-ink">{String(r.student || "—")}</span>
                    <span className="ml-2 text-ink-sub">
                      {formatLedgerKind(String(r.kind || ""), r.detail as Record<string, unknown>)}
                    </span>
                    <span className="ml-2 text-ink-faint">
                      {new Date(Number(r.ts || 0) * 1000).toLocaleString("zh-CN", { hour12: false })}
                    </span>
                  </span>
                  <span className={`shrink-0 tabular-nums ${delta > 0 ? "text-ok" : delta < 0 ? "text-danger" : "text-ink-faint"}`}>
                    {bits.length ? bits.join(" ") : "—"}
                  </span>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="px-4 py-6 text-center text-[11px] text-ink-faint">
            {picked ? `${picked} 暂无积分变化记录` : "暂无流水，发放奖励后会显示在这里"}
          </div>
        )}
      </section>

      {msg ? (
        <div className="flex items-center gap-3 rounded-[8px] border border-danger/25 bg-danger-soft/50 px-3 py-2 text-[12px] leading-4 text-danger">
          <span className="min-w-0 flex-1">{msg}</span>
          <button type="button" onClick={() => void load(picked)}
            className="shrink-0 rounded border border-danger/40 px-2 py-0.5 text-[11px] hover:bg-danger/10">
            立即重试
          </button>
        </div>
      ) : null}

      <PetRulesDrawer open={rulesOpen} onClose={() => setRulesOpen(false)} config={config}
        onSaved={(c) => { setConfig(c); void load(picked); }} />
      <PetAccessDrawer open={accessOpen} onClose={() => setAccessOpen(false)} config={config}
        onSaved={(c) => { setConfig(c); void load(picked); }} />
    </div>
  );
}

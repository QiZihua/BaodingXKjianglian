/* 教师端宠物页（5.3.2）：默认只看「看一眼 + 发一次」，规则收进抽屉。 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Badge, Button } from "@/components/ui/kit";
import { rarityMeta } from "@/lib/petRare";
import PetRulesDrawer from "@/components/teacher/pet/PetRulesDrawer";
import PetAccessDrawer from "@/components/teacher/pet/PetAccessDrawer";
import {
  petApi, type PetCatalogItem, type PetOverviewRow, distanceToBox, formatLedgerKind, petNum,
} from "@/lib/apiPets";

type Config = Record<string, unknown>;
type LedgerRow = Record<string, unknown>;

/** 快照指标：同一行内等宽、等间距，靠分隔线分区而不是卡片套卡片。 */
function SnapshotCell({ label, value, hint, compact }: {
  label: string; value: ReactNode; hint?: string; compact?: boolean;
}) {
  return (
    <div className="min-w-0 px-4 py-3">
      <div className="text-[11px] leading-4 text-ink-faint">{label}</div>
      <div className={`mt-1 truncate font-semibold leading-7 tracking-tight text-ink ${compact ? "text-[15px]" : "text-[19px]"}`}>
        {value}
      </div>
      {hint ? <div className="mt-0.5 truncate text-[11px] leading-4 text-ink-sub">{hint}</div> : null}
    </div>
  );
}

export default function PetPage({
  klass, students = [], onOpenGrant,
}: {
  klass: string;
  students?: string[];
  onOpenGrant: (student?: string) => void;
}) {
  const [config, setConfig] = useState<Config>({});
  const [rows, setRows] = useState<PetOverviewRow[]>([]);
  const [ledger, setLedger] = useState<LedgerRow[]>([]);
  const [catalog, setCatalog] = useState<PetCatalogItem[]>([]);
  const [msg, setMsg] = useState("");
  const [rulesOpen, setRulesOpen] = useState(false);
  const [accessOpen, setAccessOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const [c, o, l, cat] = await Promise.all([
        petApi.config(), petApi.overview(klass), petApi.ledger(klass), petApi.catalog(),
      ]);
      setConfig(c); setRows(o.items); setLedger(l.items); setCatalog(cat.items || []);
    } catch (e) { setMsg((e as Error).message); }
  }, [klass]);

  useEffect(() => { void load(); }, [load]);

  const first = rows[0];
  const recent = ledger.slice(0, 8);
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
            <h2 className="text-[16px] font-semibold tracking-tight">宠物养成</h2>
            <Badge>{klass || "全部"} 班</Badge>
          </div>
          <p className="mt-1 text-[11.5px] leading-4 text-ink-sub">
            {rows.length ? `${rows.length} 名学生 · 星数与积分同一余额 · 规则改动学生端 ≤8 秒生效` : "本班暂无宠物数据"}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => setRulesOpen(true)}>规则</Button>
          <Button size="sm" variant="secondary" onClick={() => setAccessOpen(true)}>权限</Button>
          <Button size="sm" variant="primary" onClick={() => onOpenGrant()}>＋ 发奖励</Button>
        </div>
      </header>

      {/* 班级快照：原三张「样本学生」卡不写学生名、与表格首行重复。
          改为一条连续分区，并在标题栏标出数据取自谁，让读数可归因。 */}
      <section className="overflow-hidden rounded-[10px] border border-line bg-card" aria-label="班级快照">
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
      <section className="overflow-hidden rounded-[10px] border border-line bg-card">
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
                  <td className="px-3 py-2 text-right">
                    <Button size="sm" onClick={() => onOpenGrant(r.student)}>发奖励</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length ? (
          <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
            <span className="text-[12px] text-ink-sub">本班还没有宠物数据，发一次奖励就能开始积累。</span>
            <Button size="sm" variant="outline" onClick={() => onOpenGrant()}>发奖励</Button>
          </div>
        ) : null}
      </section>

      {/* 最近记录：从 Badge 文字墙改成逐行列表，学生 / 动作 / 增减三栏对齐。 */}
      <section className="overflow-hidden rounded-[10px] border border-line bg-card">
        <div className="flex items-center gap-2 border-b border-line px-4 py-2">
          <h3 className="text-[12px] font-semibold">最近记录</h3>
          <span className="text-[11px] text-ink-faint">最近 {recent.length} 条</span>
        </div>
        {recent.length ? (
          <div className="divide-y divide-line">
            {recent.map((r, i) => {
              /* ★ 5.5.3：原来只显示星的变化 —— 发碎片/蛋（现在都能从「发礼包」发）
                 在这里显示成「—」，让人误以为没发出去。三类增量一起显示。 */
              const dp = Number(r.delta_points || 0);
              const ds = Number(r.delta_shards || 0);
              const de = Number(r.delta_eggs || 0);
              const delta = dp || ds || de;
              const bits: string[] = [];
              if (dp) bits.push(`${dp > 0 ? "+" : ""}${dp}★`);
              if (ds) bits.push(`${ds > 0 ? "+" : ""}${ds}◆`);
              if (de) bits.push(`${de > 0 ? "+" : ""}${de}蛋`);
              return (
                <div key={i} className="flex items-center justify-between gap-4 px-4 py-[7px] text-[11.5px] leading-4"
                  title={String(r.detail || "")}>
                  <span className="min-w-0 truncate">
                    <span className="font-medium text-ink">{String(r.student || "—")}</span>
                    <span className="ml-2 text-ink-sub">
                      {formatLedgerKind(String(r.kind || ""), r.detail as Record<string, unknown>)}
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
          <div className="px-4 py-6 text-center text-[11px] text-ink-faint">暂无流水，发放奖励后会显示在这里</div>
        )}
      </section>

      {msg ? (
        <div className="rounded-[8px] border border-danger/25 bg-danger-soft/50 px-3 py-2 text-[11.5px] leading-4 text-danger">
          {msg}
        </div>
      ) : null}

      <PetRulesDrawer open={rulesOpen} onClose={() => setRulesOpen(false)} config={config}
        onSaved={(c) => { setConfig(c); void load(); }} />
      <PetAccessDrawer open={accessOpen} onClose={() => setAccessOpen(false)} config={config}
        onSaved={(c) => { setConfig(c); void load(); }} />
    </div>
  );
}

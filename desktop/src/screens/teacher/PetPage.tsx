/* 教师端宠物页（5.3.2）：默认只看「看一眼 + 发一次」，规则收进抽屉。 */
import { useCallback, useEffect, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import PetRulesDrawer from "@/components/teacher/pet/PetRulesDrawer";
import PetAccessDrawer from "@/components/teacher/pet/PetAccessDrawer";
import {
  petApi, type PetCatalogItem, type PetOverviewRow, distanceToBox, formatLedgerKind,
} from "@/lib/apiPets";

type Config = Record<string, unknown>;
type LedgerRow = Record<string, unknown>;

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
  const petName = (id: string) => catalog.find((p) => p.id === id)?.name || id || "—";

  return (
    <div className="space-y-3 text-[12px]">
      <div className="flex items-center gap-2">
        <h2 className="text-[15px] font-semibold">宠物 · {klass || "全部"} 班</h2>
        <span className="text-ink-sub">默认只做两件事：看一眼 + 发一次</span>
        <div className="ml-auto flex gap-2">
          <Button size="sm" variant="secondary" onClick={() => setRulesOpen(true)}>规则</Button>
          <Button size="sm" variant="secondary" onClick={() => setAccessOpen(true)}>权限</Button>
          <Button size="sm" variant="primary" onClick={() => onOpenGrant()}>＋ 发奖励</Button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <div className="rounded-[10px] border border-line bg-card p-3">
          <div className="text-ink-sub">样本学生</div>
          <div className="text-[20px] font-semibold">{first?.points ?? 0} ★</div>
          <div className="text-[11px] text-ink-sub">距盲盒 {distanceToBox(first, config)} ★</div>
        </div>
        <div className="rounded-[10px] border border-line bg-card p-3">
          <div className="text-ink-sub">碎片 / 蛋</div>
          <div className="text-[20px] font-semibold">{first?.shards ?? 0} / {first?.eggs ?? 0}</div>
          <div className="text-[11px] text-ink-sub">{first?.eggs ? `${first.eggs} 枚蛋待孵化` : "暂无待孵化"}</div>
        </div>
        <div className="rounded-[10px] border border-line bg-card p-3">
          <div className="text-ink-sub">展示宠物</div>
          <div className="mt-1 flex items-center gap-2 font-medium">
            {first?.equippedPetId ? (
              <img src={`/pets/${first.equippedPetId}.png`} alt="" className="h-8 w-8 object-contain" />
            ) : null}
            {first?.equippedPetId ? petName(first.equippedPetId) : "—"}
          </div>
        </div>
      </div>

      <div className="rounded-[10px] border border-line bg-card p-3">
        <div className="mb-2 flex items-center gap-2">
          <b>本班学生</b><span className="text-[11px] text-ink-sub">{rows.length} 人</span>
        </div>
        <table className="w-full text-left">
          <thead className="text-[11px] text-ink-sub">
            <tr><th>学生</th><th>星</th><th>距盲盒</th><th>蛋</th><th>展示宠物</th><th></th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.student} className="border-t border-line">
                <td>{r.student}</td>
                <td>{r.points}</td>
                <td>
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 w-20 overflow-hidden rounded bg-line">
                      <div className="h-full bg-brand" style={{
                        width: `${Math.min(100, r.points / Math.max(1, Number(config.box_cost_stars || 10)) * 100)}%`,
                      }} />
                    </div>
                    {distanceToBox(r, config)} ★
                  </div>
                </td>
                <td>{r.eggs}</td>
                <td>{r.equippedPetId ? petName(r.equippedPetId) : "—"} · Lv.{r.maxLevel || 1}</td>
                <td><Button size="sm" onClick={() => onOpenGrant(r.student)}>发奖励</Button></td>
              </tr>
            ))}
            {!rows.length ? <tr><td colSpan={6} className="py-3 text-center text-ink-sub">暂无宠物数据</td></tr> : null}
          </tbody>
        </table>
      </div>

      <div className="rounded-[10px] border border-line bg-card p-3">
        <div className="mb-2 flex items-center gap-2"><b>最近记录</b><span className="text-[11px] text-ink-sub">{ledger.length} 条</span></div>
        <div className="flex flex-wrap gap-1.5">
          {recent.map((r, i) => (
            <Badge key={i} title={String(r.detail || "")}>
              {String(r.student || "")} · {formatLedgerKind(String(r.kind || ""), r.detail as Record<string, unknown>)}
              {Number(r.delta_points || 0) ? ` ${Number(r.delta_points) > 0 ? "+" : ""}${r.delta_points}★` : ""}
            </Badge>
          ))}
          {!recent.length ? <span className="text-ink-sub">暂无流水</span> : null}
        </div>
      </div>

      {msg ? <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-sub">{msg}</div> : null}
      <PetRulesDrawer open={rulesOpen} onClose={() => setRulesOpen(false)} config={config}
        onSaved={(c) => { setConfig(c); void load(); }} />
      <PetAccessDrawer open={accessOpen} onClose={() => setAccessOpen(false)} config={config}
        onSaved={(c) => { setConfig(c); void load(); }} />
    </div>
  );
}

/* 教师端「宠物规则说明」抽屉（5.8.8 起只读）。
 *
 * 5.8.7 及以前这里能改经济参数 / 商品 / 羁绊，结果各班数值不一样，
 * 出了问题无法复现，也出现过"某班抽一次只要 4 星"的错配。
 * 5.8.8 起全部数值写死在内核 `src/pet_rules.py`，本抽屉只做展示：
 * 老师看得到每条规则怎么算、当前生效的数值是多少，但改不了。
 * 要调数值只能发新版本 —— 界面上直说，不留下按钮再报错。
 */
import { Badge } from "@/components/ui/kit";
import { Drawer } from "@/components/ui/feedback";
import type { PetCatalogItem } from "@/lib/apiPets";
import { petNum } from "@/lib/apiPets";
import type { TeacherBondRule, TeacherShopItem } from "@/lib/apiTeacher";
import { useEffect, useState } from "react";
import { petApi, PET_DUPLICATE_DEFAULTS, PET_RARITY_DEFAULTS } from "@/lib/apiPets";
import { teacherApi } from "@/lib/teacherApi";

type Config = Record<string, unknown>;

const RARITY_LABEL: Record<string, string> = { normal: "普通", rare: "稀有", shine: "闪光" };
const KIND_LABEL: Record<string, string> = {
  draw_ticket: "直兑盲盒", stars: "钱包星", egg: "宠物蛋", pet: "指定宠物",
};

function Row({ k, v, note }: { k: string; v: string; note?: string }) {
  return (
    <div className="flex items-baseline gap-2 border-b border-line/60 py-1.5 last:border-0">
      <span className="w-[132px] shrink-0 text-[12px] text-ink-sub">{k}</span>
      <span className="text-[12.5px] font-medium tnum text-ink">{v}</span>
      {note ? <span className="ml-auto shrink-0 text-[10.5px] text-ink-faint">{note}</span> : null}
    </div>
  );
}

function Section({ title, hint, children }: {
  title: string; hint?: string; children: React.ReactNode;
}) {
  return (
    <section className="rounded-[12px] border border-line bg-card p-3">
      <div className="mb-1 flex items-center gap-2">
        <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
        {hint ? <span className="text-[10.5px] text-ink-faint">{hint}</span> : null}
      </div>
      {children}
    </section>
  );
}

export default function PetRulesDrawer({
  open, onClose, config,
}: {
  open: boolean;
  onClose: () => void;
  config: Config;
  onSaved?: (c: Config) => void;
}) {
  const [shop, setShop] = useState<TeacherShopItem[]>([]);
  const [bonds, setBonds] = useState<TeacherBondRule[]>([]);
  const [catalog, setCatalog] = useState<PetCatalogItem[]>([]);

  useEffect(() => {
    if (!open) return;
    void teacherApi.shop().then((r) => setShop(Array.isArray(r?.items) ? r.items : [])).catch(() => {});
    void teacherApi.bonds().then((r) => setBonds(Array.isArray(r?.items) ? r.items : [])).catch(() => {});
    void petApi.catalog().then((r) => setCatalog(Array.isArray(r?.items) ? r.items : [])).catch(() => {});
  }, [open]);

  const cost = petNum(config, "box_cost_stars");
  const eggRate = Math.round(petNum(config, "box_egg_rate") * 100);
  const pity = petNum(config, "pity_draws");
  const perQ = petNum(config, "points_per_question");
  const rr = (config.rarity_rates || {}) as Record<string, number>;
  const rarity = {
    normal: Math.round((rr.normal ?? PET_RARITY_DEFAULTS.normal) * 100),
    rare: Math.round((rr.rare ?? PET_RARITY_DEFAULTS.rare) * 100),
    shine: Math.round((rr.shine ?? PET_RARITY_DEFAULTS.shine) * 100),
  };
  const nameOf = (id: string) => catalog.find((c) => c.id === id)?.name || id;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="宠物规则（内置）"
      subtitle="数值随版本固定，这里是说明，不可修改"
      width={560}
      footer={<Badge tone="ok">内置规则 · 教师端只读</Badge>}
    >
      <div className="space-y-2.5">
        <div className="rounded-[10px] border border-brand/20 bg-brand-soft/40 px-3 py-2 text-[11.5px] leading-5 text-ink-sub">
          以前的数值可以在各班单独改，导致同一个年级不同班抽一次的价格都不一样，出了问题也复不出来。
          现在所有数值统一写在内核里，<b className="text-ink">每个班完全一致</b>；要调整只能升级版本。
        </div>

        <Section title="一、星怎么来" hint="单题彩蛋 + 课堂任务是叠加的">
          <Row k="单题满分" v={`+${perQ} ★`} note="且用时 ≤ 120 秒（必须出彩蛋）" />
          <Row k="没出彩蛋" v="+0 ★" note="只是做对了，不算彩蛋" />
          <Row k="课堂任务" v="按完成比例发星" note="下发时老师定本轮总星数" />
          <Row k="任务没做完" v="总星 × 完成比例" note="向下取整，截止/下课时结算" />
        </Section>

        <Section title="二、抽盲盒" hint="每抽的期望出蛋约 60.6%">
          {/* ★ 7.0.5：原来这里写「新号首抽免费」，但代码里从没实现过首抽免费
              （FIRST_DRAW_FREE 是个没人读的常量）—— 老师照着跟学生说，学生
              抽一次发现扣了星。文案改成事实，别对课堂做没兑现的承诺。 */}
          <Row k="单抽消耗" v={`${cost} ★`} note="用星或 16 碎片付，新号也一样" />
          <Row k="出蛋概率" v={`${eggRate}%`} />
          <Row k="保底" v={`${pity} 抽必出`} note="连续空手到第 N 抽强制出蛋" />
          <Row k="没出蛋补偿" v={`${petNum(config, "box_shard_min")}–${petNum(config, "box_shard_max")} 碎片`} />
          <Row k="碎片换盲盒" v={`${petNum(config, "box_shard_cost")} 碎片 = 1 抽`} note="碎片主出口" />
          <Row k="重复宠物" v={`普通 ${PET_DUPLICATE_DEFAULTS.normal} / 稀有 ${PET_DUPLICATE_DEFAULTS.rare} / 闪光 ${PET_DUPLICATE_DEFAULTS.shine} 碎片`} />
          <Row k="稀有度" v={`普通 ${rarity.normal}% · 稀有 ${rarity.rare}% · 闪光 ${rarity.shine}%`} />
        </Section>

        <Section title="三、培养与进化">
          <Row k="指定培养" v={`${petNum(config, "train_cost_specific")} ★`} note="属性必 +1" />
          <Row k="随机培养" v={`${petNum(config, "train_cost_random")} ★`} note={`${Math.round(petNum(config, "train_random_rate") * 100)}% 成功率`} />
          <Row k="进化（必成）" v={`${petNum(config, "upgrade_cost_sure")} ★`} />
          <Row k="进化（祈愿）" v={`${petNum(config, "upgrade_cost_chance")} ★`} note={`${Math.round(petNum(config, "upgrade_chance_rate") * 100)}% 成功率`} />
          <Row k="等级上限" v={`Lv ${petNum(config, "level_max")}`} />
        </Section>

        <Section title="四、碎片商店（内置 4 件）" hint="价格与限购固定">
          {shop.length === 0 ? (
            <div className="py-2 text-[11.5px] text-ink-faint">读取中…</div>
          ) : (
            <div className="space-y-1.5">
              {shop.map((it) => (
                <div key={it.sku} className="flex items-center gap-2 rounded-[8px] bg-card-alt px-2.5 py-1.5">
                  <div className="min-w-0">
                    <div className="truncate text-[12px] font-medium text-ink">{it.name}</div>
                    <div className="text-[10.5px] text-ink-faint">
                      {KIND_LABEL[String(it.kind)] || String(it.kind)} · {it.limitPer || "不限购"}
                    </div>
                  </div>
                  <div className="ml-auto shrink-0 text-right">
                    <div className="text-[12.5px] font-semibold tnum text-ink">{it.priceShards} 碎片</div>
                    <div className="text-[10.5px] text-ink-faint">{it.enabled ? "已上架" : "未上架"}</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Section>

        <Section title="五、羁绊（内置 5 条）" hint="凑齐即在学生端自动生效">
          {bonds.length === 0 ? (
            <div className="py-2 text-[11.5px] text-ink-faint">读取中…</div>
          ) : (
            <div className="space-y-1.5">
              {bonds.map((b) => {
                const req = (b.requirement && typeof b.requirement === "object") ? b.requirement as Record<string, unknown> : {};
                const eff = b.effect || {};
                const need = Array.isArray(req.pets) && (req.pets as string[]).length
                  ? (req.pets as string[]).map(nameOf).join(" + ")
                  : `任意${RARITY_LABEL[String(req.rarity)] || String(req.rarity)} ${Number(req.count) || 1} 只`;
                const gains: string[] = [];
                if (Number(eff.shards)) gains.push(`碎片 +${Number(eff.shards)}`);
                if (Number(eff.egg_rate)) gains.push(`出蛋 +${Math.round(Number(eff.egg_rate) * 100)}%`);
                if (Number(eff.pity)) gains.push(`保底 ${Number(eff.pity)}`);
                return (
                  <div key={b.bondId} className="rounded-[8px] bg-card-alt px-2.5 py-1.5">
                    <div className="flex items-center gap-2">
                      <span className="text-[12px] font-medium text-ink">{b.name}</span>
                      {b.enabled ? null : <Badge tone="warn">未启用</Badge>}
                      <span className="ml-auto shrink-0 text-[11px] tnum text-ok">{gains.join(" · ")}</span>
                    </div>
                    <div className="mt-0.5 text-[10.5px] text-ink-faint">需要：{need}</div>
                  </div>
                );
              })}
            </div>
          )}
          <div className="mt-1.5 text-[10.5px] leading-4 text-ink-faint">
            同类效果相加有上限（碎片 ≤ +3、出蛋 ≤ +15%、保底 ≥ 2），不会滚到失衡。
          </div>
        </Section>
      </div>
    </Drawer>
  );
}

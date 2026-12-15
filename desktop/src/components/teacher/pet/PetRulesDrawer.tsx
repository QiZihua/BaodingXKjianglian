/* 教师端规则抽屉（5.3.2 → 5.6.0）：
 * 「基础规则」保持原样，新增「商品管理」「羁绊配置」两个页签。
 * 商品与羁绊都走整表保存（内核 shop_set / bond_set 会做护栏校验）。
 */
import { useCallback, useEffect, useState } from "react";
import {
  Badge, Button, Checkbox, Field, Select, Skeleton, Tabs, TextInput,
} from "@/components/ui/kit";
import { Drawer } from "@/components/ui/feedback";
import { ApiError } from "@/lib/api";
import { petApi, PET_DEFAULTS, type PetConfigLogItem } from "@/lib/apiPets";
import type { PetCatalogItem } from "@/lib/apiPets";
import { teacherApi } from "@/lib/teacherApi";
import type { TeacherBondRule, TeacherShopItem } from "@/lib/apiTeacher";

type Config = Record<string, unknown>;

/* ★ 5.5.3：概率字段一律用**百分比**输入。 */
type FieldDef = { key: string; label: string; unit: string; pct?: boolean };

const MAIN: FieldDef[] = [
  { key: "points_per_question", label: "每题全对星", unit: "★/题" },
  { key: "box_cost_stars", label: "盲盒消耗", unit: "★" },
  { key: "box_egg_rate", label: "出蛋概率", unit: "%", pct: true },
  { key: "pity_draws", label: "保底抽数", unit: "抽" },
];

const RARITY_FIELDS: FieldDef[] = [
  { key: "rarity_normal", label: "普通", unit: "%" },
  { key: "rarity_rare", label: "稀有", unit: "%" },
  { key: "rarity_shine", label: "闪光", unit: "%" },
];

const ADVANCED: FieldDef[] = [
  { key: "box_shard_min", label: "碎片下限", unit: "个" },
  { key: "box_shard_max", label: "碎片上限", unit: "个" },
  { key: "box_shard_cost", label: "碎片换盲盒", unit: "碎片" },
  { key: "train_cost_specific", label: "指定培养", unit: "★" },
  { key: "train_cost_random", label: "随机培养", unit: "★" },
  { key: "train_random_rate", label: "随机成功率", unit: "%", pct: true },
  { key: "upgrade_cost_sure", label: "进化必成", unit: "★" },
  { key: "upgrade_cost_chance", label: "进化祈愿", unit: "★" },
  { key: "upgrade_chance_rate", label: "祈愿成功率", unit: "%", pct: true },
  { key: "level_max", label: "等级上限", unit: "级" },
  { key: "celebrate_seconds", label: "祝贺时长", unit: "秒" },
];

const DEFAULT_SHOP: TeacherShopItem[] = [
  { sku: "draw_ticket_16", name: "盲盒兑换券", kind: "draw_ticket", priceShards: 16, limitPer: "3/day", stock: -1, enabled: true, payload: { count: 1 } },
  { sku: "stars_10", name: "星尘礼包", kind: "stars", priceShards: 10, limitPer: "2/day", stock: -1, enabled: true, payload: { points: 10 } },
  { sku: "egg_rare", name: "稀有宠物蛋", kind: "egg", priceShards: 48, limitPer: "1/week", stock: 20, enabled: true, payload: { count: 1 } },
  { sku: "pet_shine", name: "指定稀有宠物", kind: "pet", priceShards: 120, limitPer: "1/user", stock: 5, enabled: false, payload: { petId: "" } },
];

const KIND_OPTIONS = [
  { value: "draw_ticket", label: "直兑盲盒" },
  { value: "stars", label: "钱包星" },
  { value: "egg", label: "宠物蛋" },
  { value: "pet", label: "指定宠物" },
];

function asNum(v: unknown, fallback = 0): number {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

export default function PetRulesDrawer({
  open, onClose, config, onSaved,
}: {
  open: boolean;
  onClose: () => void;
  config: Config;
  onSaved: (c: Config) => void;
}) {
  const [tab, setTab] = useState("rules");
  const [draft, setDraft] = useState<Config>(config);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const [shopItems, setShopItems] = useState<TeacherShopItem[]>([]);
  const [bondRules, setBondRules] = useState<TeacherBondRule[]>([]);
  const [shopLoading, setShopLoading] = useState(false);
  const [bondLoading, setBondLoading] = useState(false);
  const [shopError, setShopError] = useState("");
  const [bondError, setBondError] = useState("");
  /* ★ 5.6.0：羁绊的「所需宠物」不再让老师手敲 animal_01，改成可视化选。
     这里缓存宠物目录（60 只，一次拉取整抽屉共用）+ 当前展开选择器的羁绊下标。 */
  const [catalog, setCatalog] = useState<PetCatalogItem[]>([]);
  const [pickerFor, setPickerFor] = useState<number | null>(null);
  /* 5.8.4：预设 / 变更记录 / 学生人数（推演用） */
  const [preset, setPreset] = useState<"light" | "standard" | "strict" | "custom">("custom");
  const [logs, setLogs] = useState<PetConfigLogItem[]>([]);
  const [rosterSize, setRosterSize] = useState(0);

  const loadShop = useCallback(async () => {
    setShopLoading(true);
    try {
      const r = await teacherApi.shop();
      setShopItems(Array.isArray(r?.items) ? r.items : []);
      setShopError("");
    } catch (e) {
      // 内核没连上就静默：保留上一次读到的数据，不打扰老师。
      if (!(e instanceof ApiError && e.code === "OFFLINE")) {
        setShopError((e as Error).message || "商品读取失败，请重试");
      }
    } finally {
      setShopLoading(false);
    }
  }, []);

  const loadBonds = useCallback(async () => {
    setBondLoading(true);
    try {
      const r = await teacherApi.bonds();
      setBondRules(Array.isArray(r?.items) ? r.items : []);
      setBondError("");
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "OFFLINE")) {
        setBondError((e as Error).message || "羁绊读取失败，请重试");
      }
    } finally {
      setBondLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    const rr = (config.rarity_rates || {}) as Record<string, number>;
    setDraft({
      ...config,
      rarity_normal: String(Math.round((rr.normal ?? 0.6) * 100)),
      rarity_rare: String(Math.round((rr.rare ?? 0.3) * 100)),
      rarity_shine: String(Math.round((rr.shine ?? 0.1) * 100)),
    });
    setMsg("");
    setShowAdvanced(false);
    setTab("rules");
    void loadShop();
    void loadBonds();
    // 宠物目录：选羁绊所需宠物用（一次拉取，失败不影响商品/规则页）
    void petApi.catalog()
      .then((r) => setCatalog(Array.isArray(r?.items) ? r.items : []))
      .catch(() => { /* 目录拉不到时选择器显示"目录加载失败"，不阻断配置 */ });
    // 变更记录 + 名单人数（推演分母），失败静默，不影响规则编辑
    void petApi.configLog(5).then((r) => setLogs(Array.isArray(r?.items) ? r.items : [])).catch(() => {});
    void teacherApi.students({}).then((r) => setRosterSize(Array.isArray(r?.items) ? r.items.length : 0)).catch(() => {});
  }, [open, config, loadShop, loadBonds]);

  const ruleField = (f: FieldDef) => {    const raw = draft[f.key];
    const shown = f.pct ? String(Math.round(Number(raw ?? 0) * 100)) : String(raw ?? "");
    return (
      <label key={f.key} className="block">
        <span className="mb-0.5 block text-[11px] text-ink-sub">{f.label} · {f.unit}</span>
        <TextInput
          value={shown}
          onChange={(v) => {
            const n = Number(v);
            setDraft({ ...draft, [f.key]: f.pct ? (Number.isFinite(n) ? n / 100 : 0) : v });
          }}
        />
      </label>
    );
  };
  const rarityField = (f: FieldDef) => (
    <label key={f.key} className="block">
      <span className="mb-0.5 block text-[11px] text-ink-sub">{f.label} · %</span>
      <TextInput value={String(draft[f.key] ?? "")}
        onChange={(v) => setDraft({ ...draft, [f.key]: v })} />
    </label>
  );

  /* ★ 5.6.0：羁绊「所需宠物」可视化选择。
     以前让老师手敲 `animal_01, animal_02` —— 根本不知道填什么。
     现在：已选的显示成宠物名 chip（可点 × 移除），「＋选宠物」展开按分类分组的
     目录（60 只），点一下就加入。稀有度用 5.5.3 的紫/金色标。 */
  const RARITY_LABEL: Record<string, string> = { normal: "普通", rare: "稀有", shine: "闪光" };
  const CATEGORY_ORDER = ["动物", "植物", "机甲", "文具", "武器"];
  const nameOf = (id: string) => catalog.find((c) => c.id === id)?.name || id;

  const petPicker = (idx: number, req: Record<string, unknown>) => {
    const picked = Array.isArray(req.pets) ? (req.pets as string[]) : [];
    const useRarity = !!req.rarity;
    if (useRarity) {
      return (
        <div className="mt-1.5 flex items-center gap-2">
          <span className="rounded-[8px] bg-rarity-shine-soft px-2 py-1 text-[11px] font-medium text-rarity-shine">
            任意{RARITY_LABEL[String(req.rarity)] || String(req.rarity)} × {Number(req.count) || 1} 只
          </span>
          <button type="button" className="text-[11px] text-brand-dark underline"
            onClick={() => patchBond(idx, { requirement: { pets: [] } })}>
            改成指定宠物组合
          </button>
        </div>
      );
    }
    const toggle = (id: string) => {
      const next = picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id];
      patchBond(idx, { requirement: { ...req, pets: next } });
    };
    const open = pickerFor === idx;
    return (
      <div className="mt-1.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {picked.length === 0 ? (
            <span className="text-[11px] text-ink-faint">还没选宠物 —— 学生凑齐后自动生效</span>
          ) : picked.map((id) => (
            <span key={id} className="inline-flex items-center gap-1 rounded-[8px] bg-card border border-line px-2 py-0.5 text-[11px]">
              {nameOf(id)}
              <button type="button" aria-label={`移除 ${nameOf(id)}`} title="移除"
                className="text-ink-faint hover:text-danger"
                onClick={() => toggle(id)}>×</button>
            </span>
          ))}
          <button type="button"
            className="rounded-[8px] border border-line-strong px-2 py-0.5 text-[11px] text-ink-sub hover:text-ink"
            onClick={() => setPickerFor(open ? null : idx)}>
            {open ? "收起" : "＋ 选宠物"}
          </button>
        </div>
        {open ? (
          <div className="mt-1.5 max-h-[190px] overflow-y-auto rounded-[8px] border border-line bg-card p-2">
            {catalog.length === 0 ? (
              <div className="py-3 text-center text-[11px] text-ink-faint">宠物目录加载中…</div>
            ) : CATEGORY_ORDER.map((cat) => {
              const items = catalog.filter((c) => c.category === cat);
              if (!items.length) return null;
              return (
                <div key={cat} className="mb-1.5 last:mb-0">
                  <div className="mb-1 text-[11px] text-ink-faint">{cat}</div>
                  <div className="flex flex-wrap gap-1">
                    {items.map((c) => {
                      const on = picked.includes(c.id);
                      const tone = c.rarity === "shine" ? "text-rarity-shine"
                        : c.rarity === "rare" ? "text-rarity-rare" : "text-ink-sub";
                      return (
                        <button key={c.id} type="button" title={`${c.name}（${RARITY_LABEL[c.rarity] || c.rarity}）`}
                          onClick={() => toggle(c.id)}
                          className={`rounded-[8px] border px-1.5 py-0.5 text-[11px] transition-colors ${tone} ${
                            on ? "border-brand bg-brand-soft font-medium" : "border-line hover:border-line-strong"}`}>
                          {c.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        ) : null}
      </div>
    );
  };


  /* 5.8.4：三档预设沿用已验证口径，只打包不新建数值 */
  const PRESETS: Record<string, Partial<Config>> = {
    light: { points_per_question: 1, box_cost_stars: 4, box_egg_rate: 0.70, pity_draws: 2 },
    standard: {
      points_per_question: PET_DEFAULTS.points_per_question,
      box_cost_stars: PET_DEFAULTS.box_cost_stars,
      box_egg_rate: PET_DEFAULTS.box_egg_rate,
      pity_draws: PET_DEFAULTS.pity_draws,
    },
    strict: { points_per_question: 1, box_cost_stars: 6, box_egg_rate: 0.45, pity_draws: 3 },
  };
  const applyPreset = (key: "light" | "standard" | "strict") => {
    setPreset(key);
    setDraft((d) => ({ ...d, ...PRESETS[key] }));
  };

  /* 影响推演：按本班人数 × 6 题，把百分比翻译成"这堂课大概几只蛋" */
  const sim = (() => {
    const n = rosterSize || 46;
    const questions = 6;
    const perQ = Math.max(0, asNum(draft.points_per_question, 1));
    const cost = Math.max(1, asNum(draft.box_cost_stars, 4));
    const rate = Math.max(0, Math.min(1, asNum(draft.box_egg_rate, 0.6)));
    const stars = n * questions * perQ;
    const draws = Math.floor(stars / cost);
    const eggs = Math.round(draws * rate);
    return { n, questions, stars, draws, eggs };
  })();
  /* 保存前 diff：只列真正改了的主参数 */
  const diffs = [...MAIN].filter((f) => {
    const a = asNum(draft[f.key]), b = asNum(config[f.key]);
    return Math.abs(a - b) > 1e-9;
  }).map((f) => ({ label: f.label, old: asNum(config[f.key]), next: asNum(draft[f.key]) }));

  const saveRules = async () => {
    const values: Config = {};
    [...MAIN, ...ADVANCED].forEach((f) => {
      const n = Number(draft[f.key]);
      if (Number.isFinite(n)) values[f.key] = n;
    });
    const rn = Number(draft.rarity_normal);
    const rr = Number(draft.rarity_rare);
    const rs = Number(draft.rarity_shine);
    if (![rn, rr, rs].every(Number.isFinite) || Math.abs(rn + rr + rs - 100) > 0.5) {
      setMsg("稀有度三档之和必须是 100%（现在是 " + (rn + rr + rs) + "%）");
      return;
    }
    values.rarity_rates = { normal: rn / 100, rare: rr / 100, shine: rs / 100 };
    setBusy(true); setMsg("");
    try {
      onSaved(await petApi.setConfig(values));
      setMsg("已保存并立即生效；学生端下次轮询（≤8 秒）显示新值。");
    } catch (e) {
      setMsg((e as Error).message || "保存失败");
    } finally {
      setBusy(false);
    }
  };

  const patchShop = (i: number, patch: Partial<TeacherShopItem>) =>
    setShopItems((cur) => cur.map((it, idx) => idx === i ? { ...it, ...patch } : it));

  const saveShop = async (items = shopItems) => {
    setBusy(true); setMsg("");
    const clean: TeacherShopItem[] = items.map((it) => ({
      ...it,
      sku: String(it.sku || "").trim(),
      name: String(it.name || "").trim(),
      kind: String(it.kind || "draw_ticket"),
      priceShards: Math.max(0, Math.round(asNum(it.priceShards ?? it.price_shards))),
      limitPer: String(it.limitPer ?? it.limit_per ?? "").trim(),
      stock: Math.round(asNum(it.stock, -1)),
      payload: (it.payload && typeof it.payload === "object") ? it.payload : {},
    }));
    if (clean.some((x) => !x.sku || !x.name)) {
      setMsg("每件商品都要有 SKU 和名称；SKU 不能重复。");
      setBusy(false);
      return;
    }
    if (clean.some((x) => x.kind === "pet" && !String((x.payload || {}).petId || ""))) {
      setMsg("「指定宠物」类商品要在 payload 里填 petId。");
      setBusy(false);
      return;
    }
    try {
      const r = await teacherApi.shopSet(clean);
      setShopItems(Array.isArray(r?.items) ? r.items : clean);
      setMsg("商品已保存，学生端下次轮询生效；16 碎片直兑盲盒仍是经济锚点。");
    } catch (e) {
      setMsg((e as Error).message || "商品保存失败，请检查 SKU / 价格 / 库存");
    } finally {
      setBusy(false);
    }
  };

  const patchBond = (i: number, patch: Partial<TeacherBondRule>) =>
    setBondRules((cur) => cur.map((it, idx) => idx === i ? { ...it, ...patch } : it));

  const saveBonds = async () => {
    setBusy(true); setMsg("");
    const clean: TeacherBondRule[] = bondRules.map((it) => ({
      ...it,
      bondId: String(it.bondId || "").trim(),
      name: String(it.name || "").trim(),
      requirement: (it.requirement && typeof it.requirement === "object") ? it.requirement : {},
      effect: (it.effect && typeof it.effect === "object") ? it.effect : {},
      enabled: !!it.enabled,
    }));
    if (clean.some((x) => !x.bondId || !x.name)) {
      setMsg("每条羁绊都要有 ID 和名称；ID 不能重复。");
      setBusy(false);
      return;
    }
    try {
      const r = await teacherApi.bondSet(clean);
      setBondRules(Array.isArray(r?.items) ? r.items : clean);
      setMsg("羁绊已保存；同类效果相加有上限（碎片 ≤+3、蛋率 ≤+15%、保底 ≥2）。");
    } catch (e) {
      setMsg((e as Error).message || "羁绊保存失败，请检查 ID / 需求 / 效果");
    } finally {
      setBusy(false);
    }
  };

  const saveActive = () => {
    if (tab === "shop") void saveShop();
    else if (tab === "bonds") void saveBonds();
    else void saveRules();
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="宠物规则"
      subtitle="先用预设，再看推演；改完 8 秒内下发到学生端"
      width={620}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>关闭</Button>
          <Button variant="primary" className="ml-auto" loading={busy} disabled={busy}
            title={busy ? "正在保存，请稍候" : undefined} onClick={saveActive}>
            {busy ? "保存中…" : tab === "rules" ? "保存规则" : tab === "shop" ? "保存商品" : "保存羁绊"}
          </Button>
        </>
      }
    >
      <Tabs
        className="mb-3"
        active={tab}
        onChange={setTab}
        tabs={[
          { key: "rules", label: "基础规则" },
          { key: "shop", label: "商品管理" },
          { key: "bonds", label: "羁绊配置" },
        ]}
      />

      {tab === "rules" ? (
        <div className="space-y-3">
          {/* ① 课堂开关说明（真正的开关在页头状态条，这里只提示，避免两处能改同一值） */}
          <div className="rounded-[10px] border border-line bg-card-alt px-3 py-2 text-[11px] leading-5 text-ink-sub">
            <b className="text-ink">课堂开关在页头</b>：一处点击即暂停/开放，已获得的星与宠物不清空。
            本页只管"规则怎么算"，开关请回宠物页顶部操作。
          </div>

          {/* ② 经济参数：三档预设 + 4 主参数 + 推演 */}
          <div className="rounded-[10px] border border-line bg-card-alt p-2.5">
            <div className="mb-2 flex items-center gap-2">
              <span className="text-[12px] font-semibold">经济参数</span>
              <span className="text-[10.5px] text-ink-faint">先用预设，再微调</span>
              <div className="ml-auto flex gap-1 rounded-[8px] bg-card p-0.5">
                {([["light", "轻"], ["standard", "标准"], ["strict", "严格"]] as const).map(([k, label]) => (
                  <button key={k} type="button" onClick={() => applyPreset(k)}
                    className={`rounded-[6px] px-2 py-0.5 text-[11px] ${preset === k ? "bg-brand-soft font-semibold text-brand-dark" : "text-ink-sub hover:text-ink"}`}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">{MAIN.map((f) => {
              const el = ruleField(f);
              return <span key={f.key} onClick={() => setPreset("custom")}>{el}</span>;
            })}</div>
            <div className="mt-2 rounded-[8px] border border-brand/20 bg-brand-soft/40 px-2.5 py-2 text-[11px] leading-5 text-[#235a9e]">
              按本班 <b>{sim.n} 人 × {sim.questions} 题</b> 估算：约 <b>{sim.stars} ★</b> → <b>{sim.draws} 次</b>抽奖 →
              期望 <b>{sim.eggs} 枚</b>蛋。
            </div>
            {diffs.length ? (
              <div className="mt-2 space-y-0.5">
                <div className="text-[10.5px] text-ink-faint">本次改动</div>
                {diffs.map((d) => (
                  <div key={d.label} className="text-[11px] text-ink-sub">
                    {d.label}：<s className="text-ink-faint">{d.old}</s> → <b className="text-warn">{d.next}</b>
                  </div>
                ))}
              </div>
            ) : null}
            <button type="button" onClick={() => setShowAdvanced((v) => !v)}
              className="mt-2 rounded-[8px] border border-line bg-card px-3 py-1 text-[11px] text-ink-sub hover:text-ink">
              {showAdvanced ? "收起高级参数（11 项）" : "展开高级参数（11 项）"}
            </button>
            {showAdvanced ? (
              <div className="mt-2 space-y-2">
                <div className="grid grid-cols-2 gap-2">{ADVANCED.map(ruleField)}</div>
                <div className="rounded-[8px] border border-line bg-card p-2.5">
                  <div className="mb-1.5 flex items-center gap-2">
                    <span className="text-[12px] font-medium text-ink-sub">开蛋稀有度</span>
                    <span className="text-[11px] text-ink-faint">三档之和需为 100%</span>
                    <span className="ml-auto text-[11px] tnum text-ink-faint">
                      合计 {Number(draft.rarity_normal || 0) + Number(draft.rarity_rare || 0) + Number(draft.rarity_shine || 0)}%
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2">{RARITY_FIELDS.map(rarityField)}</div>
                  <div className="mt-1.5 text-[11px] leading-4 text-ink-faint">
                    单只闪光概率 = 闪光档 ÷ 该档宠物数（5 只）。10% 时约 50 个蛋出一只指定闪光。
                  </div>
                </div>
              </div>
            ) : null}
          </div>

          {/* ③ 商品与羁绊：摘要 + 进入编辑（编辑仍是原页签，不新增万能抽屉） */}
          <div className="rounded-[10px] border border-line bg-card-alt p-2.5">
            <div className="mb-1.5 flex items-center text-[12px] font-semibold">
              商品与羁绊
              <button type="button" className="ml-auto text-[11px] font-normal text-brand-dark underline"
                onClick={() => setTab("shop")}>进入编辑 ›</button>
            </div>
            <div className="text-[11px] text-ink-sub">商品 {shopItems.length} 件 · 羁绊 {bondRules.length} 条，内核会做价格与效果护栏。</div>
          </div>

          {/* ④ 变更记录 */}
          <div className="rounded-[10px] border border-line p-2.5">
            <div className="mb-1.5 text-[12px] font-semibold">变更记录 <span className="text-[10.5px] font-normal text-ink-faint">最近 5 次</span></div>
            {logs.length ? logs.filter((l) => l.key !== "access_updated_at").slice(0, 5).map((l, i) => (
              <div key={i} className="flex items-center gap-1.5 py-0.5 text-[11px] text-ink-sub">
                <span className="shrink-0 tabular-nums text-ink-faint">
                  {new Date(l.ts * 1000).toLocaleString("zh-CN", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}
                </span>
                <span className="truncate">{l.key}</span>
                <span className="ml-auto shrink-0 truncate text-ink-faint">{l.oldValue} → {l.newValue}</span>
              </div>
            )) : <div className="text-[11px] text-ink-faint">暂无变更记录</div>}
          </div>
          <Badge tone="warn">待生效 · 学生轮询 ≤8s</Badge>
        </div>
      ) : null}

      {tab === "shop" ? (
        <div>
          <div className="mb-2 flex items-center gap-2">
            <span className="text-[13px] font-semibold">商品上架</span>
            <Badge tone="brand">{shopItems.length} 件</Badge>
            <Button size="sm" variant="secondary" className="ml-auto"
              title="按 5.5.3 已验证经济参数恢复默认商品"
              onClick={() => void saveShop(DEFAULT_SHOP)}>
              恢复默认商品
            </Button>
          </div>
          <div className="mb-2 rounded-[8px] border border-brand/20 bg-brand-soft/40 px-2.5 py-1.5 text-[11px] leading-4 text-ink-sub">
            价格护栏：16 碎片直兑盲盒是 5.5.3 已验证的锚点，默认不涨价；保存时内核会校验 SKU、价格与库存。
          </div>

          {shopLoading && shopItems.length === 0 ? (
            <Skeleton lines={5} />
          ) : shopItems.length === 0 ? (
            <div className="rounded-[8px] border border-dashed border-line px-3 py-8 text-center text-[12px] leading-5 text-ink-faint">
              还没有上架商品。点「恢复默认商品」即可一键上架 4 件常用商品。
            </div>
          ) : (
            <div className="space-y-2">
              <div className="grid grid-cols-[1fr_90px_64px_72px_56px_56px] gap-1.5 px-1 text-[11px] text-ink-faint">
                <span>商品</span><span>类型</span><span className="text-right">价格</span>
                <span>限购</span><span className="text-right">库存</span><span>上架</span>
              </div>
              {shopItems.map((it, i) => (
                <div key={it.sku || i} className="grid grid-cols-[1fr_90px_64px_72px_56px_56px] items-center gap-1.5 rounded-[8px] border border-line bg-card-alt p-1.5">
                  <div className="min-w-0">
                    <TextInput value={it.name} ariaLabel={`商品 ${i + 1} 名称`}
                      onChange={(v) => patchShop(i, { name: v })} className="h-7 text-[12px]" />
                    <div className="mt-0.5 truncate px-1 text-[11px] text-ink-faint" title={it.sku}>{it.sku}</div>
                  </div>
                  <Select value={it.kind} onChange={(v) => patchShop(i, { kind: v })}
                    options={KIND_OPTIONS} className="w-[90px]" ariaLabel={`商品 ${i + 1} 类型`} />
                  <TextInput value={String(it.priceShards ?? it.price_shards ?? 0)}
                    onChange={(v) => patchShop(i, { priceShards: Math.max(0, Number(v.replace(/[^0-9]/g, "")) || 0) })}
                    inputMode="numeric" className="h-7 w-[64px] px-1.5 text-right text-[12px]"
                    ariaLabel={`${it.name} 碎片价格`} />
                  <TextInput value={String(it.limitPer ?? it.limit_per ?? "")}
                    onChange={(v) => patchShop(i, { limitPer: v })}
                    className="h-7 w-[72px] px-1.5 text-[11px]" placeholder="不限"
                    ariaLabel={`${it.name} 限购`} />
                  <TextInput value={String(it.stock ?? -1)}
                    onChange={(v) => patchShop(i, { stock: Number(v.replace(/[^0-9-]/g, "")) || -1 })}
                    className="h-7 w-[56px] px-1 text-right text-[12px]"
                    ariaLabel={`${it.name} 库存，-1 为不限`} title="-1 = 不限库存" />
                  <Checkbox checked={!!it.enabled} compact ariaLabel={`${it.name} 上架`}
                    onChange={(v) => patchShop(i, { enabled: v })} />
                </div>
              ))}
            </div>
          )}

          {shopError ? (
            <div className="mt-2 rounded-[8px] border border-danger/25 bg-danger-soft/40 px-2.5 py-1.5 text-[11px] text-danger">
              {shopError}<button type="button" className="ml-2 underline" onClick={() => void loadShop()}>重试</button>
            </div>
          ) : null}
          {msg && tab === "shop" ? <div className="mt-2 text-[11px] text-ink-sub">{msg}</div> : null}
        </div>
      ) : null}

      {tab === "bonds" ? (
        <div>
          <div className="mb-2 flex items-center gap-2">
            <span className="text-[13px] font-semibold">羁绊规则</span>
            <Badge tone="brand">{bondRules.length} 条</Badge>
            <Button size="sm" variant="secondary" className="ml-auto"
              title="新建一条停用状态的羁绊，填好后再启用"
              onClick={() => setBondRules((cur) => [...cur, {
                bondId: `bond_${Date.now().toString(36)}`,
                name: "新羁绊", requirement: { pets: [] },
                effect: { shards: 0, egg_rate: 0, pity: 0 }, enabled: false,
              }])}>
              新建羁绊
            </Button>
          </div>
          <div className="mb-2 rounded-[8px] border border-warn/25 bg-warn-soft/40 px-2.5 py-1.5 text-[11px] leading-4 text-ink-sub">
            公平边界：羁绊只改学生侧数值，不进成绩与排名；同类效果相加并设上限（碎片 ≤+3、蛋率 ≤+15%、保底 ≥2）。
          </div>

          {bondLoading && bondRules.length === 0 ? (
            <Skeleton lines={4} />
          ) : bondRules.length === 0 ? (
            <div className="rounded-[8px] border border-dashed border-line px-3 py-8 text-center text-[12px] leading-5 text-ink-faint">
              还没有羁绊规则。点「新建羁绊」配置第一条，学生凑齐宠物即自动生效。
            </div>
          ) : (
            <div className="space-y-2">
              {bondRules.map((it, i) => {
                const req = (it.requirement && typeof it.requirement === "object") ? it.requirement : {};
                const eff = it.effect || {};
                return (
                  <div key={it.bondId || i} className="rounded-[12px] border border-line bg-card-alt p-2.5">
                    <div className="flex items-center gap-2">
                      <TextInput value={it.name} ariaLabel={`羁绊 ${i + 1} 名称`}
                        onChange={(v) => patchBond(i, { name: v })} className="h-7 flex-1 text-[12px]" />
                      <span className="truncate text-[11px] text-ink-faint" title={it.bondId}>{it.bondId}</span>
                      <Checkbox checked={!!it.enabled} compact ariaLabel={`${it.name} 启用`}
                        onChange={(v) => patchBond(i, { enabled: v })} />
                    </div>
                    <div className="mt-1.5">
                      <div className="mb-0.5 text-[11px] text-ink-sub">所需宠物</div>
                      {petPicker(i, req)}
                    </div>
                    <div className="mt-1.5 grid grid-cols-3 gap-1.5">
                      <Field label="碎片加成">
                        <TextInput value={String(eff.shards ?? 0)}
                          onChange={(v) => patchBond(i, { effect: { ...eff, shards: asNum(v) } })}
                          className="h-7 px-1.5 text-center text-[12px]" ariaLabel={`${it.name} 碎片加成`} />
                      </Field>
                      <Field label="蛋率加成（%）">
                        <TextInput value={String(Math.round(asNum(eff.egg_rate) * 100))}
                          onChange={(v) => patchBond(i, {
                            effect: { ...eff, egg_rate: asNum(v) / 100 },
                          })}
                          className="h-7 px-1.5 text-center text-[12px]" ariaLabel={`${it.name} 蛋率加成`} />
                      </Field>
                      <Field label="保底变化">
                        <TextInput value={String(eff.pity ?? 0)}
                          onChange={(v) => patchBond(i, { effect: { ...eff, pity: asNum(v) } })}
                          className="h-7 px-1.5 text-center text-[12px]" ariaLabel={`${it.name} 保底变化`} />
                      </Field>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {bondError ? (
            <div className="mt-2 rounded-[8px] border border-danger/25 bg-danger-soft/40 px-2.5 py-1.5 text-[11px] text-danger">
              {bondError}<button type="button" className="ml-2 underline" onClick={() => void loadBonds()}>重试</button>
            </div>
          ) : null}
          {msg && tab === "bonds" ? <div className="mt-2 text-[11px] text-ink-sub">{msg}</div> : null}
        </div>
      ) : null}

      {msg && tab === "rules" ? (
        <div className="mt-3 rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[12px] text-ink-sub">{msg}</div>
      ) : null}
    </Drawer>
  );
}

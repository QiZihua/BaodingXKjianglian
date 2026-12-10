/* 教师端规则抽屉（5.3.2）：4 个常用参数常驻，其余折叠；保存后显示待生效。 */
import { useEffect, useState } from "react";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { Drawer } from "@/components/ui/feedback";
import { petApi } from "@/lib/apiPets";

type Config = Record<string, unknown>;

/* ★ 5.5.3：概率字段一律用**百分比**输入。
   原来单位写"0–1"，老师得自己把 45% 换算成 0.45 —— 写错了不会报错，
   只是概率悄悄变成 0.45% 或 45 倍。内部仍存小数，界面只换单位。 */
type Field = { key: string; label: string; unit: string; pct?: boolean };

const MAIN: Field[] = [
  { key: "points_per_question", label: "每题全对星", unit: "★/题" },
  { key: "box_cost_stars", label: "盲盒消耗", unit: "★" },
  { key: "box_egg_rate", label: "出蛋概率", unit: "%", pct: true },
  { key: "pity_draws", label: "保底抽数", unit: "抽" },
];

/** 稀有度三档（百分比，总和应为 100） */
const RARITY_FIELDS: Field[] = [
  { key: "rarity_normal", label: "普通", unit: "%" },
  { key: "rarity_rare", label: "稀有", unit: "%" },
  { key: "rarity_shine", label: "闪光", unit: "%" },
];

const ADVANCED: Field[] = [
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

export default function PetRulesDrawer({
  open, onClose, config, onSaved,
}: {
  open: boolean;
  onClose: () => void;
  config: Config;
  onSaved: (c: Config) => void;
}) {
  const [draft, setDraft] = useState<Config>(config);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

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
  }, [open, config]);

  const field = (f: Field) => {
    const raw = draft[f.key];
    const shown = f.pct ? String(Math.round(Number(raw ?? 0) * 100)) : String(raw ?? "");
    return (
      <label key={f.key} className="block">
        <span className="mb-0.5 block text-[11px] text-ink-sub">{f.label} · {f.unit}</span>
        <TextInput
          value={shown}
          onChange={(v) => {
            // pct 字段：输入 45 → 存 0.45
            const n = Number(v);
            const next = f.pct ? (Number.isFinite(n) ? n / 100 : 0) : v;
            setDraft({ ...draft, [f.key]: next });
          }}
        />
      </label>
    );
  };
  const rarityField = (f: Field) => (
    <label key={f.key} className="block">
      <span className="mb-0.5 block text-[11px] text-ink-sub">{f.label} · %</span>
      <TextInput value={String(draft[f.key] ?? "")}
        onChange={(v) => setDraft({ ...draft, [f.key]: v })} />
    </label>
  );

  const save = async () => {
    setBusy(true); setMsg("");
    const values: Config = {};
    [...MAIN, ...ADVANCED].forEach((f) => {
      const n = Number(draft[f.key]);
      if (Number.isFinite(n)) values[f.key] = n;
    });
    /* 稀有度三档：百分比 → 小数，且必须凑满 100 */
    const rn = Number(draft.rarity_normal);
    const rr = Number(draft.rarity_rare);
    const rs = Number(draft.rarity_shine);
    if (![rn, rr, rs].every(Number.isFinite) || Math.abs(rn + rr + rs - 100) > 0.5) {
      setMsg("稀有度三档之和必须是 100%（现在是 " + (rn + rr + rs) + "%）");
      setBusy(false);
      return;
    }
    values.rarity_rates = { normal: rn / 100, rare: rr / 100, shine: rs / 100 };
    try {
      onSaved(await petApi.setConfig(values));
      setMsg("已保存并立即生效；已打开的学生端下次轮询（≤8 秒）显示新值。");
    } catch (e) {
      setMsg((e as Error).message || "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer open={open} onClose={onClose} title="宠物规则" subtitle="常用参数直接改，高级参数按需展开"
      width={520} footer={<>
        <Button variant="ghost" onClick={onClose}>关闭</Button>
        <Button variant="primary" className="ml-auto" disabled={busy} onClick={() => void save()}>
          {busy ? "保存中…" : "保存"}
        </Button>
      </>}>
      <div className="mb-3 flex items-center gap-2">
        <Badge tone="warn">待生效 · 学生轮询 ≤8s</Badge>
        <span className="text-[11px] text-ink-sub">星就是积分，同一余额</span>
      </div>
      <div className="grid grid-cols-2 gap-2">{MAIN.map(field)}</div>
        <div className="mt-3 rounded-[8px] border border-line bg-card-alt p-2.5">
          <div className="mb-1.5 flex items-center gap-2">
            <span className="text-[11.5px] font-medium text-ink-sub">开蛋稀有度</span>
            <span className="text-[10.5px] text-ink-faint">三档之和需为 100%</span>
            <span className="ml-auto text-[10.5px] tnum text-ink-faint">
              合计 {Number(draft.rarity_normal || 0) + Number(draft.rarity_rare || 0) + Number(draft.rarity_shine || 0)}%
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {RARITY_FIELDS.map(rarityField)}
          </div>
          <div className="mt-1.5 text-[10.5px] leading-4 text-ink-faint">
            单只闪光的概率 = 闪光档 ÷ 该档宠物数（5 只）。10% 时约 50 个蛋出一只指定闪光。
          </div>
        </div>
      <button type="button" onClick={() => setShowAdvanced((v) => !v)}
        className="mt-3 rounded-[8px] border border-line px-3 py-1.5 text-[12px] text-ink-sub hover:text-ink">
        {showAdvanced ? "收起高级规则" : "展开高级规则（含稀有度概率）"}
      </button>
      {showAdvanced ? (
        <div className="mt-2 grid grid-cols-2 gap-2">{ADVANCED.map(field)}</div>
      ) : null}
      {msg ? <div className="mt-3 rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-sub">{msg}</div> : null}
    </Drawer>
  );
}

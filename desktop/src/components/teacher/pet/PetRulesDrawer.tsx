/* 教师端规则抽屉（5.3.2）：4 个常用参数常驻，其余折叠；保存后显示待生效。 */
import { useEffect, useState } from "react";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { Drawer } from "@/components/ui/feedback";
import { petApi } from "@/lib/apiPets";

type Config = Record<string, unknown>;

const MAIN: { key: string; label: string; unit: string }[] = [
  { key: "points_per_question", label: "每题全对星", unit: "★/题" },
  { key: "box_cost_stars", label: "盲盒消耗", unit: "★" },
  { key: "box_egg_rate", label: "出蛋概率", unit: "0–1" },
  { key: "pity_draws", label: "保底抽数", unit: "抽" },
];

const ADVANCED: { key: string; label: string; unit: string }[] = [
  { key: "box_shard_min", label: "碎片下限", unit: "个" },
  { key: "box_shard_max", label: "碎片上限", unit: "个" },
  { key: "box_shard_cost", label: "碎片换盲盒", unit: "碎片" },
  { key: "train_cost_specific", label: "指定培养", unit: "★" },
  { key: "train_cost_random", label: "随机培养", unit: "★" },
  { key: "train_random_rate", label: "随机成功率", unit: "0–1" },
  { key: "upgrade_cost_sure", label: "进化必成", unit: "★" },
  { key: "upgrade_cost_chance", label: "进化祈愿", unit: "★" },
  { key: "upgrade_chance_rate", label: "祈愿成功率", unit: "0–1" },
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
    if (open) { setDraft(config); setMsg(""); setShowAdvanced(false); }
  }, [open, config]);

  const field = (f: { key: string; label: string; unit: string }) => (
    <label key={f.key} className="block">
      <span className="mb-0.5 block text-[11px] text-ink-sub">{f.label} · {f.unit}</span>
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
      <button type="button" onClick={() => setShowAdvanced((v) => !v)}
        className="mt-3 rounded-[8px] border border-line px-3 py-1.5 text-[12px] text-ink-sub hover:text-ink">
        {showAdvanced ? "收起高级规则" : "展开高级规则（11 项）"}
      </button>
      {showAdvanced ? (
        <div className="mt-2 grid grid-cols-2 gap-2">{ADVANCED.map(field)}</div>
      ) : null}
      {msg ? <div className="mt-3 rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-sub">{msg}</div> : null}
    </Drawer>
  );
}

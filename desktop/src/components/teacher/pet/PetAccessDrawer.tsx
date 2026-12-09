/* 教师端宠物权限抽屉（5.3.3）：总开关 / 开放时段 / 单项操作权限。 */
import { useEffect, useState } from "react";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { Drawer } from "@/components/ui/feedback";
import { petApi } from "@/lib/apiPets";

type Config = Record<string, unknown>;
type Window = { start: string; end: string };
const OPS = [
  { key: "draw", label: "抽卡" },
  { key: "hatch", label: "孵化" },
  { key: "train", label: "训练" },
  { key: "evolve", label: "进化" },
  { key: "inherit", label: "继承" },
  { key: "equip", label: "佩戴" },
];
const DEFAULT_OPS: Record<string, boolean> = {
  draw: true, hatch: true, train: true, evolve: true, inherit: true, equip: true,
};

export default function PetAccessDrawer({
  open, onClose, config, onSaved,
}: {
  open: boolean;
  onClose: () => void;
  config: Config;
  onSaved: (c: Config) => void;
}) {
  const [enabled, setEnabled] = useState(true);
  const [mode, setMode] = useState<"always" | "windows" | "manual">("always");
  const [windows, setWindows] = useState<Window[]>([{ start: "08:00", end: "08:45" }]);
  const [ops, setOps] = useState<Record<string, boolean>>(DEFAULT_OPS);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    if (!open) return;
    setEnabled(config.access_enabled !== false);
    const m = String(config.access_mode || "always");
    setMode(m === "windows" || m === "manual" ? m : "always");
    const w = config.access_windows;
    setWindows(Array.isArray(w) && w.length ? (w as Window[]) : [{ start: "08:00", end: "08:45" }]);
    const o = config.access_ops;
    setOps({ ...DEFAULT_OPS, ...(o && typeof o === "object" ? (o as Record<string, boolean>) : {}) });
    setMsg("");
  }, [open, config]);

  const save = async () => {
    setBusy(true); setMsg("");
    try {
      const next = await petApi.setConfig({
        access_enabled: enabled,
        access_mode: mode,
        access_windows: windows.filter((w) => w.start && w.end),
        access_ops: ops,
      });
      onSaved(next);
      setMsg("已保存，学生端下次轮询生效（≤8 秒）。");
    } catch (e) {
      setMsg((e as Error).message || "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer open={open} onClose={onClose} title="宠物操作权限" subtitle="总开关 > 开放时段 > 单项操作"
      width={520} footer={<>
        <Button variant="ghost" onClick={onClose}>关闭</Button>
        <Button variant="primary" className="ml-auto" disabled={busy} onClick={() => void save()}>
          {busy ? "保存中…" : "保存权限"}
        </Button>
      </>}>
      <div className="flex items-center justify-between rounded-[10px] border border-line bg-card-alt px-3 py-2">
        <div>
          <div className="text-[12px] font-medium">允许学生操作宠物</div>
          <div className="text-[11px] text-ink-sub">关闭时，所有操作立即锁定</div>
        </div>
        <button type="button" role="switch" aria-checked={enabled}
          onClick={() => setEnabled((v) => !v)}
          className={`relative h-6 w-11 rounded-full border transition-colors ${enabled ? "border-brand bg-brand" : "border-line bg-line"}`}>
          <span className={`absolute top-[2px] h-[18px] w-[18px] rounded-full border border-line bg-card transition-transform ${enabled ? "translate-x-[18px]" : "translate-x-[2px]"}`} />
        </button>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        {(["always", "windows", "manual"] as const).map((m) => (
          <button key={m} onClick={() => setMode(m)}
            className={`rounded-[9px] border px-3 py-1.5 text-[12px] ${mode === m
              ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-sub"}`}>
            {m === "always" ? "全天开放" : m === "windows" ? "仅指定时段" : "手动暂停"}
          </button>
        ))}
      </div>

      {mode === "windows" ? (
        <div className="mt-3">
          {windows.map((w, i) => (
            <div key={i} className="mt-2 grid grid-cols-[1fr_auto_1fr_auto] items-center gap-2 rounded-[9px] border border-line bg-card-alt p-2">
              <TextInput value={w.start} onChange={(v) => setWindows((list) => list.map((x, j) => j === i ? { ...x, start: v } : x))} />
              <span className="text-[11px] text-ink-sub">至</span>
              <TextInput value={w.end} onChange={(v) => setWindows((list) => list.map((x, j) => j === i ? { ...x, end: v } : x))} />
              <Button size="sm" disabled={windows.length <= 1} onClick={() => setWindows((list) => list.filter((_, j) => j !== i))}>删除</Button>
            </div>
          ))}
          <Button size="sm" className="mt-2" onClick={() => setWindows((list) => [...list, { start: "14:00", end: "14:45" }])}>
            ＋ 添加时段
          </Button>
          <div className="mt-1 text-[11px] text-ink-faint">多段取并集；首版不支持跨零点，结束须晚于开始。</div>
        </div>
      ) : null}

      <h3 className="mt-4">允许的操作</h3>
      <div className="flex flex-wrap gap-1.5">
        {OPS.map((op) => (
          <button key={op.key} onClick={() => setOps((o) => ({ ...o, [op.key]: !o[op.key] }))}
            className={`rounded-full border px-2.5 py-1 text-[11.5px] ${ops[op.key]
              ? "border-ok bg-ok-soft text-ok" : "border-line text-ink-sub opacity-60"}`}>
            {op.label}
          </button>
        ))}
      </div>

      <div className="mt-4 flex items-center gap-2">
        <Badge tone="warn">待生效 · 学生轮询 ≤8s</Badge>
        <span className="text-[11px] text-ink-sub">优先级：总开关 &gt; 时段 &gt; 单项操作</span>
      </div>
      {msg ? <div className="mt-3 rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-sub">{msg}</div> : null}
    </Drawer>
  );
}

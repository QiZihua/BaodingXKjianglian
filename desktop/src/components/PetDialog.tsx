/* 学生端宠物面板（5.3.2）：抽卡 / 养成两页壳，共用同一份星余额。 */
import { useCallback, useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { Badge } from "@/components/ui/kit";
import PetDrawPage from "@/components/pet/PetDrawPage";
import PetTrainPage from "@/components/pet/PetTrainPage";
import PetToastStack, { usePetToasts, type PetToastTone } from "@/components/pet/PetToast";
import { petApi, petNum, type PetResult, type PetState } from "@/lib/apiPets";

type Tab = "draw" | "train";
const OP_LABELS: Record<string, string> = {
  draw: "抽卡", hatch: "孵化", train: "训练", evolve: "进化", inherit: "继承", equip: "佩戴",
};

function successToast(kind: string, r: PetResult, fallback: string, shardCost: number, trainRand: number): {
  message: string; detail?: string; tone: PetToastTone;
} {
  if (kind === "draw") {
    if (r.forced) return { message: "保底触发：抽到宠物蛋！", detail: "去养成页孵化新伙伴", tone: "ok" };
    if (r.egg) return { message: "抽到宠物蛋！", detail: "去养成页孵化新伙伴", tone: "ok" };
    if (r.shards) return { message: `碎片 +${r.shards}，已存入钱包`, detail: `可用于 ${shardCost} 碎片换盲盒`, tone: "ok" };
  }
  if (kind === "hatch") {
    if (r.duplicate) return { message: `重复的${r.name || "宠物"}已转碎片 +${r.shards || 0}`, tone: "info" };
    if (r.petId) return { message: `获得 ${r.name || r.petId}！`, detail: r.celebrate?.text || "已加入图鉴", tone: "ok" };
  }
  if (kind === "train" && r.success === false) {
    return { message: "随机培养未成功，属性不变", detail: `本次消耗 ${trainRand}★`, tone: "warn" };
  }
  if (kind === "upgrade" && r.success === false) {
    return { message: "进化未成功，等级不变", detail: "本次消耗已扣除", tone: "warn" };
  }
  if (kind === "upgrade" && r.celebrate) {
    return { message: "进化成功！", detail: r.celebrate.text, tone: "ok" };
  }
  return { message: fallback, tone: "ok" };
}

export default function PetDialog({
  onClose,
  initialTab = "draw",
}: {
  onClose: () => void;
  initialTab?: Tab;
}) {
  const [tab, setTab] = useState<Tab>(initialTab);
  const [state, setState] = useState<PetState | null>(null);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<PetResult | null>(null);
  const toasts = usePetToasts();

  const refresh = useCallback(async () => {
    try {
      const s = await petApi.state();
      setState(s);
      setSelected((cur) => cur || s.owned[0]?.petId || "");
    } catch (e) {
      toasts.push({ message: "读取宠物数据失败", detail: (e as Error).message, tone: "danger" });
    }
  }, [toasts.push]);

  useEffect(() => { void refresh(); }, [refresh]);

  const run = async (kind: string, fn: () => Promise<PetResult>, fallback: string) => {
    setBusy(true); setResult(null);
    try {
      const r = await fn();
      setResult(r);
      if (r.ok) {
        /* ★ 5.5.3：碎片换盲盒、随机培养的价格由规则页决定，写死会误导学生 */
        const cfg = (state?.config || {}) as Record<string, unknown>;
        const t = successToast(kind, r, fallback,
          petNum(cfg, "box_shard_cost"), petNum(cfg, "train_cost_random"));
        toasts.push(t);
      } else {
        toasts.push({
          message: r.reason || (r.error || "操作未完成"),
          detail: r.error === "LOCKED" ? "老师已限制这项操作" : undefined,
          tone: r.error === "LOCKED" ? "danger" : "warn",
        });
      }
      await refresh();
    } catch (e) {
      const err = e as { code?: string; message?: string };
      toasts.push({
        message: err.message || "操作失败",
        tone: err.code === "LOCKED" ? "danger" : "warn",
      });
    } finally {
      setBusy(false);
    }
  };

  const w = state?.wallet;
  const pity = petNum((state?.config || {}) as Record<string, unknown>, "pity_draws");
  const access = state?.access;
  const closedOps = access && !access.locked
    ? Object.entries(access.ops || {}).filter(([, v]) => !v).map(([k]) => OP_LABELS[k] || k)
    : [];

  return (
    <Modal title="我的宠物" subtitle="抽卡与养成共用星 · 先养当前伙伴，再考虑新伙伴" width={900} onClose={onClose}>
      <PetToastStack items={toasts.items} onRemove={toasts.remove} />

      <div className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-card-alt px-3 py-2 text-[12px]">
        <Badge tone="brand">★ {w?.points ?? 0}</Badge>
        <Badge>碎片 {w?.shards ?? 0}</Badge>
        <Badge tone="ok">蛋 {w?.eggs ?? 0}</Badge>
        <Badge tone="warn">保底 {w?.pityCount ?? 0}/{pity}</Badge>
        <span className="ml-auto text-ink-sub">图鉴 {state?.owned.length ?? 0}/{state?.catalog.length ?? 0}</span>
      </div>

      {access?.locked ? (
        <div className="mt-3 rounded-[10px] border border-warn bg-warn-soft px-3 py-2 text-[12px]">
          <b>{access.reason || "老师已暂停宠物操作"}</b>
          <div className="text-[11px] text-ink-sub">
            你仍可查看钱包、图鉴和成长记录；恢复操作后会收到提示。
            {access.nextOpenText ? ` 下次开放 ${access.nextOpenText}。` : ""}
          </div>
        </div>
      ) : null}

      {closedOps.length ? (
        <div className="mt-3 rounded-[10px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-sub">
          老师已关闭部分操作：{closedOps.join("、")}。其余操作不受影响。
        </div>
      ) : null}

      <div className="mt-3 flex gap-1.5">
        <button type="button" onClick={() => setTab("draw")}
          className={`rounded-[8px] border px-3 py-1.5 text-[12px] ${tab === "draw"
            ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-sub"}`}>
          抽卡 · 召集伙伴
        </button>
        <button type="button" onClick={() => setTab("train")}
          className={`rounded-[8px] border px-3 py-1.5 text-[12px] ${tab === "train"
            ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-sub"}`}>
          养成 · 培养当前伙伴
        </button>
      </div>

      <div className="mt-3">
        {tab === "draw" ? (
          <PetDrawPage
            state={state} busy={busy} result={result} access={access}
            onDraw={(pay) => void run("draw", () => petApi.draw(pay), "抽奖完成")}
            onOpenEgg={() => void run("hatch", () => petApi.openEgg(), "开蛋完成")}
            onGoTrain={(petId) => { setSelected(petId); setTab("train"); }}
          />
        ) : (
          <PetTrainPage
            state={state} selected={selected} onSelect={setSelected}
            busy={busy} result={result} access={access}
            onTrain={(petId, mode, attr) => void run(
              "train", () => petApi.train(petId, mode, attr),
              mode === "random" ? "随机培养完成" : "培养完成")}
            onUpgrade={(petId, mode) => void run(
              "upgrade", () => petApi.upgrade(petId, mode),
              mode === "sure" ? "进化成功" : "进化结算完成")}
            onEquip={(petId) => void run("equip", () => petApi.equip(petId), "展示宠物已更新")}
            onInherit={(fromPetId, toPetId) => void run(
              "inherit", () => petApi.inherit(fromPetId, toPetId), "培养已按 80% 继承")}
            onGoDraw={() => setTab("draw")}
          />
        )}
      </div>

    </Modal>
  );
}

/* 学生端宠物面板（5.6.0）：抽卡 / 养成 / 任务 / 商店 / 羁绊共用星与碎片。 */
import { useCallback, useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { BoltIcon, BondLinkIcon, PawIcon, StoreIcon, TaskTargetIcon } from "@/components/icons";
import PetDrawPage from "@/components/pet/PetDrawPage";
import PetTrainPage from "@/components/pet/PetTrainPage";
import PetTaskPage, { PetWalletBar } from "@/components/pet/PetTaskPage";
import PetShopPage from "@/components/pet/PetShopPage";
import PetBondPage from "@/components/pet/PetBondPage";
import PetToastStack, { usePetToasts, type PetToastTone } from "@/components/pet/PetToast";
import {
  isPetOfflineError, petApi, petNum, type PetOpResult, type PetResult, type PetState,
} from "@/lib/apiPets";

type Tab = "draw" | "train" | "task" | "shop" | "bond";
const TAB_ITEMS: { key: Tab; label: string; hint: string }[] = [
  { key: "draw", label: "抽奖", hint: "召集新伙伴" },
  { key: "train", label: "养成", hint: "培养当前伙伴" },
  { key: "task", label: "任务", hint: "课堂任务与奖励" },
  { key: "shop", label: "商店", hint: "碎片兑换" },
  { key: "bond", label: "羁绊", hint: "收集进度与激活效果" },
];
const OP_LABELS: Record<string, string> = {
  draw: "抽卡", hatch: "孵化", train: "训练", evolve: "进化", inherit: "继承", equip: "佩戴",
  claim_task: "领取任务", buy: "碎片兑换",
};

function TabIcon({ tab, className }: { tab: Tab; className?: string }) {
  if (tab === "draw") return <BoltIcon className={className} />;
  if (tab === "train") return <PawIcon className={className} />;
  if (tab === "task") return <TaskTargetIcon className={className} />;
  if (tab === "shop") return <StoreIcon className={className} />;
  return <BondLinkIcon className={className} />;
}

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
      /* 5.5.2：内核重启期间所有请求都会失败，静默等下一次轮询恢复 */
      if (isPetOfflineError(e)) return;
      const err = e as { code?: string; message?: string };
      const badConfig = err.code === "BAD_CONFIG";
      toasts.push({
        message: badConfig ? "老师配置有误，请稍后再试" : "读取宠物数据失败",
        detail: badConfig ? "已保留当前余额，可联系老师调整配置" : err.message,
        tone: "danger",
      });
    }
  }, [toasts.push]);

  useEffect(() => {
    void refresh();
    /* ★ 5.8.0：老师发来的钱包奖励（积分/碎片/蛋/宠物）直接写教师端账，
       学生端靠 5 秒轮询才能看到"真到账" —— 否则开着面板时数字不动，
       明明收到 Toast 却以为没发到手。 */
    const t = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(t);
  }, [refresh]);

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
      const badConfig = err.code === "BAD_CONFIG";
      toasts.push({
        message: badConfig ? "老师配置有误，请稍后再试" : err.message || "操作失败",
        detail: badConfig ? "已保留当前余额，可联系老师调整配置"
          : err.code === "LOCKED" ? "老师已限制这项操作" : undefined,
        tone: err.code === "LOCKED" ? "danger" : "warn",
      });
    } finally {
      setBusy(false);
    }
  };

  /** 5.6.0：领任务 / 买商品走同一 op 通道；返回是否成功，供二次确认框决定是否关闭 */
  const runPetOp = useCallback(async (
    kind: "claim_task" | "buy" | "use", fn: () => Promise<PetOpResult>, fallback: string,
  ): Promise<boolean> => {
    setBusy(true);
    try {
      const r = await fn();
      if (r.ok === false) {
        toasts.push({
          message: r.reason || r.error || "操作未完成",
          detail: r.error === "BAD_CONFIG" ? "老师配置有误，请联系老师调整" : undefined,
          tone: r.error === "LOCKED" ? "danger" : "warn",
        });
        return false;
      }
      toasts.push({
        message: r.message || fallback,
        detail: r.wallet ? `当前碎片 ${r.wallet.shards}` : undefined,
        tone: "ok",
      });
      await refresh();
      return true;
    } catch (e) {
      if (!isPetOfflineError(e)) {
        const err = e as { code?: string; message?: string };
        const badConfig = err.code === "BAD_CONFIG";
        toasts.push({
          message: badConfig ? "老师配置有误，请稍后再试" : err.message || "操作失败",
          detail: badConfig ? "已保留当前余额，可联系老师调整配置" : undefined,
          tone: err.code === "LOCKED" ? "danger" : "warn",
        });
      }
      return false;
    } finally {
      setBusy(false);
    }
  }, [refresh, toasts.push]);

  const access = state?.access;
  const closedOps = access && !access.locked
    ? Object.entries(access.ops || {}).filter(([, v]) => !v).map(([k]) => OP_LABELS[k] || k)
    : [];

  return (
    <Modal title="我的宠物" subtitle="抽奖 / 养成 / 任务 / 商店 / 羁绊共用星与碎片" width="min(1180px, 92vw)" onClose={onClose}>
      <PetToastStack items={toasts.items} onRemove={toasts.remove} />

      <PetWalletBar state={state} />

      {access?.locked ? (
        <div className="mt-3 rounded-[12px] border border-warn bg-warn-soft px-3 py-2 text-[12px]">
          <b>{access.reason || "老师已暂停宠物操作"}</b>
          <div className="text-[11px] text-ink-sub">
            你仍可查看钱包、图鉴和成长记录；恢复操作后会收到提示。
            {access.nextOpenText ? ` 下次开放 ${access.nextOpenText}。` : ""}
          </div>
        </div>
      ) : null}

      {closedOps.length ? (
        <div className="mt-3 rounded-[12px] border border-line bg-card-alt px-3 py-2 text-[12px] text-ink-sub">
          老师已关闭部分操作：{closedOps.join("、")}。其余操作不受影响。
        </div>
      ) : null}

      <div className="mt-3 flex gap-1.5 overflow-x-auto border-b border-line pb-1.5">
        {TAB_ITEMS.map((t) => (
          <button
            key={t.key} type="button" title={t.hint}
            onClick={() => setTab(t.key)}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-[8px] border px-3 py-1.5 text-[12px] ${
              tab === t.key
                ? "border-brand bg-brand-soft text-brand"
                : "border-transparent text-ink-sub hover:bg-card-alt"
            }`}
          >
            <TabIcon tab={t.key} className="h-3.5 w-3.5" />
            {t.label}
          </button>
        ))}
      </div>

      <div className="mt-3">
        {tab === "draw" ? (
          <PetDrawPage
            state={state} busy={busy} result={result} access={access}
            onDraw={(pay) => void run("draw", () => petApi.draw(pay), "抽奖完成")}
            onOpenEgg={() => void run("hatch", () => petApi.openEgg(), "开蛋完成")}
            onGoTrain={(petId) => { setSelected(petId); setTab("train"); }}
          />
        ) : tab === "train" ? (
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
        ) : tab === "task" ? (
          <PetTaskPage
            state={state} access={access} busy={busy} showWallet={false}
            onClaim={(taskId) => runPetOp("claim_task", () => petApi.claimTask(taskId), "奖励已领取")}
          />
        ) : tab === "shop" ? (
          <PetShopPage
            state={state} busy={busy}
            onBuy={(sku) => runPetOp("buy", () => petApi.buy(sku), "已兑换！到下方「我的兑换」点使用领取")}
            onUse={(id) => runPetOp("use", () => petApi.useItem(id), "已到账")}
          />
        ) : (
          <PetBondPage state={state} />
        )}
      </div>

    </Modal>
  );
}

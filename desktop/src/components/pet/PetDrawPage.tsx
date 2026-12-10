/* 学生端宠物 · 抽卡页（5.3.3）：盲盒舞台 + 原地结果反馈。 */
import { useEffect, useMemo, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import {
  type PetAccessState, type PetCatalogItem, type PetOwned, type PetResult, type PetState,
  distanceToBox, insufficientText, petLockReason, petOpAllowed,
} from "@/lib/apiPets";

const RARITY = { normal: "普通", rare: "稀有", shine: "闪光" } as const;

type Props = {
  state: PetState | null;
  busy: boolean;
  result: PetResult | null;
  access?: PetAccessState;
  onDraw: (pay: "stars" | "shards") => void;
  onOpenEgg: () => void;
  onGoTrain: (petId: string) => void;
};

export default function PetDrawPage({ state, busy, result, access, onDraw, onOpenEgg, onGoTrain }: Props) {
  const w = state?.wallet;
  const cost = Number(state?.config?.box_cost_stars || 10);
  const shardCost = Number(state?.config?.box_shard_cost || 68);
  const pity = Number(state?.config?.pity_draws || 10);
  const pityCount = Number(w?.pityCount || 0);
  const drawLocked = !petOpAllowed(access, "draw");
  const hatchLocked = !petOpAllowed(access, "hatch");
  const owned = useMemo(() => {
    const m: Record<string, PetOwned> = {};
    (state?.owned || []).forEach((p) => { m[p.petId] = p; });
    return m;
  }, [state]);

  const showPet = !!result?.petId;
  const showEgg = !!result?.egg;
  const hasResult = !!result && (showPet || showEgg || result?.duplicate || result?.shards);
  const [phase, setPhase] = useState<"idle" | "charge" | "shake" | "reveal">("idle");
  const resultName = result?.name || state?.catalog.find((p) => p.id === result?.petId)?.name || "";

  useEffect(() => {
    if (!busy) return;
    setPhase("charge");
    const t = window.setTimeout(() => setPhase("shake"), 120);
    return () => window.clearTimeout(t);
  }, [busy]);

  useEffect(() => {
    if (!result) return;
    setPhase("reveal");
    const t = window.setTimeout(() => setPhase("idle"), 1200);
    return () => window.clearTimeout(t);
  }, [result]);

  return (
    <div>
      <div className="grid grid-cols-[1fr_300px] gap-3">
        <div className="pet2-stage relative flex min-h-[320px] items-center justify-center rounded-[14px] border border-line bg-card-alt">
          <div className="pet-stage-ring" aria-hidden />
          {!hasResult ? (
            <div className={`pet-box ${phase === "charge" ? "pet2-charge" : phase === "shake" ? "pet2-shake" : ""}`} aria-hidden>
              <div className="pet-box__bow" />
              <div className="pet-box__lid" />
              <div className="pet-box__ribbon" />
              <div className="pet-box__body" />
            </div>
          ) : (
            <div className="pet2-result show" key={String(result?.petId || result?.egg || result?.shards || "r")}>
              <span className="pet2-beam" aria-hidden />
              <span className="pet2-halo" aria-hidden />
              <i className="pet2-particle" aria-hidden /><i className="pet2-particle" aria-hidden />
              <i className="pet2-particle" aria-hidden /><i className="pet2-particle" aria-hidden />
              <i className="pet2-particle" aria-hidden /><i className="pet2-particle" aria-hidden />
              {showPet || result?.duplicate ? (
                <img src={`/pets/${result?.petId}.png`} alt="" />
              ) : showEgg ? (
                <div className="pet2-egg">宠物蛋</div>
              ) : (
                <div className="rounded-[12px] border-2 border-warn bg-warn-soft px-5 py-4 text-[14px] font-semibold text-warn">
                  碎片 +{result?.shards ?? 0}
                </div>
              )}
              {resultName ? (
                <div className="absolute bottom-6 rounded-full border border-line bg-card/90 px-3 py-0.5 text-[11px]">
                  {resultName}
                </div>
              ) : null}
            </div>
          )}
          {result?.forced ? <div className="pet2-pity" key="pity">保底触发</div> : null}
          {busy ? (
            <div className="absolute bottom-3 rounded-full border border-line bg-card px-3 py-1 text-[11px] text-ink-sub">
              正在召集伙伴…
            </div>
          ) : null}
        </div>

        <div>
          <div className="rounded-[10px] border border-line bg-card-alt p-3">
            <div className="flex items-center gap-2">
              <b className="text-[13px]">召集新伙伴</b>
              <Badge tone="brand">蛋 30% / 碎片 70%</Badge>
            </div>
            <p className="mt-1 text-[11px] leading-5 text-ink-sub">
              10 ★ 或 {shardCost} 碎片抽一次；每 {pity} 抽必出蛋。
              距下次盲盒：{distanceToBox(w, state?.config)} ★。
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button size="sm" variant="warn" disabled={busy || drawLocked || (w?.points ?? 0) < cost}
                title={petLockReason(access, "draw") || insufficientText(cost, w?.points ?? 0)}
                onClick={() => onDraw("stars")}>
                {cost} ★ 抽一次
              </Button>
              <Button size="sm" disabled={busy || drawLocked || (w?.shards ?? 0) < shardCost}
                title={petLockReason(access, "draw") || insufficientText(shardCost, w?.shards ?? 0, "碎片")}
                onClick={() => onDraw("shards")}>
                {shardCost} 碎片抽一次
              </Button>
              <Button size="sm" variant="ok" disabled={busy || hatchLocked || (w?.eggs ?? 0) < 1}
                title={petLockReason(access, "hatch")}
                onClick={onOpenEgg}>
                孵化（{w?.eggs ?? 0}）
              </Button>
            </div>
          </div>

          <div className="mt-3 rounded-[10px] border border-line bg-card-alt p-3">
            <div className="flex items-center gap-2">
              <b className="text-[12px]">保底进度</b>
              <span className="ml-auto text-[11px] text-ink-sub">{pityCount}/{pity}</span>
            </div>
            <div className="pet-slots mt-2">
              {Array.from({ length: pity }).map((_, i) => (
                <i key={i} className={i < pityCount ? "on" : ""} />
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="mt-3 rounded-[10px] border border-line bg-card-alt p-3">
        <div className="flex items-center gap-2">
          <b className="text-[13px]">图鉴</b>
          <span className="text-[11px] text-ink-sub">{state?.owned.length ?? 0}/{state?.catalog.length ?? 0}</span>
        </div>
        <div className="thin-scroll mt-2 grid max-h-[210px] grid-cols-6 gap-1.5 overflow-y-auto">
          {(state?.catalog || []).map((p: PetCatalogItem) => {
            const own = owned[p.id];
            return (
              <button type="button" key={p.id} disabled={!own}
                onClick={() => own && onGoTrain(p.id)}
                title={`${p.name} · ${RARITY[p.rarity as keyof typeof RARITY] || "普通"}${own ? "（去养成）" : "（未拥有）"}`}
                className={`rounded-[8px] border px-1 py-1 text-center ${own
                  ? "cursor-pointer border-line bg-card hover:border-brand/50"
                  : "cursor-default border-line bg-card opacity-25 grayscale"}`}
              >
                <span className="mx-auto block h-11 w-11">
                  <img src={`/pets/${p.id}.png`} alt="" className="h-full w-full object-contain" />
                </span>
                <span className="block truncate text-[10px]">{p.name}</span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

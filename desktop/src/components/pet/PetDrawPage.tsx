/* 学生端宠物 · 抽卡页（5.3.3）：盲盒舞台 + 原地结果反馈。 */
import { useEffect, useMemo, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import {
  type PetAccessState, type PetCatalogItem, type PetOwned, type PetResult, type PetState,
  distanceToBox, insufficientText, petLockReason, petOpAllowed, petNum,
} from "@/lib/apiPets";

import { rarityMeta } from "@/lib/petRare";

/* 稀有度标签与配色统一由 lib/petRare 提供（普通-白/无彩、稀有-紫、闪光-金） */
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
  /* ★ 5.5.3：全部从服务端 config 读，缺省回落到 PET_DEFAULTS（6 题口径）。
     老师在规则页改完，学生端下次轮询（≤8s）就会显示新数字，不会残留旧值。 */
  const cfg = (state?.config || {}) as Record<string, unknown>;
  const cost = petNum(cfg, "box_cost_stars");
  const shardCost = petNum(cfg, "box_shard_cost");
  const pity = petNum(cfg, "pity_draws");
  /** 出蛋率也读配置：调了规则这个徽标要跟着变，不能写死 */
  const eggRate = petNum(cfg, "box_egg_rate");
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
              {resultName ? (() => {
                const m = rarityMeta(result?.rarity);
                const special = (result?.rarity || "normal") !== "normal";
                return (
                  <div className={`absolute bottom-6 rounded-full px-3 py-0.5 text-[11px] font-medium ${
                    special ? `${m.soft} ${m.text}` : "bg-card/90 text-ink"
                  }`}>
                    {resultName}
                    {special ? ` · ${m.label}` : ""}
                  </div>
                );
              })() : null}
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
              <Badge tone="brand">{`蛋 ${Math.round(eggRate * 100)}% / 碎片 ${Math.round((1 - eggRate) * 100)}%`}</Badge>
            </div>
            <p className="mt-1 text-[11px] leading-5 text-ink-sub">
              {cost} ★ 或 {shardCost} 碎片抽一次；每 {pity} 抽必出蛋。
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
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <b className="text-[13px]">图鉴</b>
          <span className="text-[11px] text-ink-sub">{state?.owned.length ?? 0}/{state?.catalog.length ?? 0}</span>
          {/* ★ 5.5.3：按稀有度分组计数 —— 只给总分的话，学生不知道"还差几只闪光"，
              收集就没有目标感。数字用各自稀有度的颜色，扫一眼就知道缺哪档。 */}
          <span className="flex items-center gap-2 text-[10.5px]">
            {(["normal", "rare", "shine"] as const).map((r) => {
              const meta = rarityMeta(r);
              const all = (state?.catalog || []).filter((x) => (x.rarity || "normal") === r);
              const got = all.filter((x) => owned[x.id]).length;
              const done = all.length > 0 && got === all.length;
              return (
                <span key={r} className={done ? meta.text : "text-ink-faint"} title={`${meta.label} ${got}/${all.length}`}>
                  {meta.label} <span className="tnum">{got}/{all.length}</span>
                  {done ? " ✓" : ""}
                </span>
              );
            })}
          </span>
        </div>
        <div className="thin-scroll mt-2 grid max-h-[210px] grid-cols-6 gap-1.5 overflow-y-auto">
          {(state?.catalog || []).map((p: PetCatalogItem) => {
            const own = owned[p.id];
            return (
              (() => {
                const meta = rarityMeta(p.rarity);
                const shine = p.rarity === "shine";
                return (
                  <button type="button" key={p.id} disabled={!own}
                    onClick={() => own && onGoTrain(p.id)}
                    title={`${p.name} · ${meta.label}${own ? "（去养成）" : "（未拥有）"}`}
                    className={`relative rounded-[8px] border px-1 py-1 text-center transition-colors dur-fast ${
                      own
                        ? `cursor-pointer bg-card hover:border-brand/50 ${meta.border}${shine ? " " + meta.aura : ""}`
                        : "cursor-default border-line bg-card opacity-30 grayscale"
                    }`}
                  >
                    {/* 稀有度角标：让"这只不一样"在一眼扫过时就成立 */}
                    {own && p.rarity !== "normal" ? (
                      <span className={`absolute right-0.5 top-0.5 rounded-[3px] px-1 text-[9px] leading-[14px] ${meta.soft} ${meta.text}`}>
                        {meta.label}
                      </span>
                    ) : null}
                    <span className="mx-auto block h-11 w-11">
                      <img src={`/pets/${p.id}.png`} alt="" className="h-full w-full object-contain" />
                    </span>
                    <span className={`block truncate text-[10px] ${own ? meta.text : ""}`}>{p.name}</span>
                  </button>
                );
              })()
            );
          })}
        </div>
      </div>
    </div>
  );
}

/* 学生端宠物 · 养成页（5.3.3）：成长台 + 原地训练/进化/继承反馈。 */
import { useMemo, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import {
  type PetAccessState, type PetOwned, type PetResult, type PetState,
  canEvolve, insufficientText, petLockReason, petNum, petOpAllowed, targetInheritValue,
} from "@/lib/apiPets";

const RARITY = { normal: "普通", rare: "稀有", shine: "闪光" } as const;
const ATTRS: { key: "attrInt" | "attrSta" | "attrAgi"; label: string; api: string }[] = [
  { key: "attrInt", label: "智力", api: "attr_int" },
  { key: "attrSta", label: "体力", api: "attr_sta" },
  { key: "attrAgi", label: "敏捷", api: "attr_agi" },
];

type Props = {
  state: PetState | null;
  selected: string;
  onSelect: (petId: string) => void;
  busy: boolean;
  result: PetResult | null;
  access?: PetAccessState;
  onTrain: (petId: string, mode: "specific" | "random", attr?: string) => void;
  onUpgrade: (petId: string, mode: "sure" | "chance") => void;
  onEquip: (petId: string) => void;
  onInherit: (fromPetId: string, toPetId: string) => void;
  onGoDraw: () => void;
};

export default function PetTrainPage({
  state, selected, onSelect, busy, result, access,
  onTrain, onUpgrade, onEquip, onInherit, onGoDraw,
}: Props) {
  const [target, setTarget] = useState("");
  const [flash, setFlash] = useState("");
  const w = state?.wallet;
  const owned = useMemo(() => state?.owned || [], [state]);
  /* ★ 5.5.3：这几个数字**必须**跟着规则页走，缺省回落到 PET_DEFAULTS。
     以前写死「10★ 进化必成 / 5★ 概率 30%」，老师把进化改便宜了，
     学生端还在说 10★ —— 学生会以为规则没生效。顺带把按钮的禁用阈值也一起改成动态：
     只改文案不改阈值的话，规则改便宜了、学生有钱却点不动，比不显示还糟。 */
  const cfg = (state?.config || {}) as Record<string, unknown>;
  const evoSure = petNum(cfg, "upgrade_cost_sure");
  const evoChance = petNum(cfg, "upgrade_cost_chance");
  const evoRate = Math.round(petNum(cfg, "upgrade_chance_rate") * 100);
  const boxCost = petNum(cfg, "box_cost_stars");
  const trainSure = petNum(cfg, "train_cost_specific");
  const trainRand = petNum(cfg, "train_cost_random");
  const trainRate = Math.round(petNum(cfg, "train_random_rate") * 100);
  const cur: PetOwned | undefined = owned.find((p) => p.petId === selected) || owned[0];
  const others = owned.filter((p) => p.petId !== cur?.petId);
  const to = others.find((p) => p.petId === target) || others[0];
  const hasProgress = !!cur && ATTRS.some((a) => cur[a.key] > 1);
  const evolved = !!cur && canEvolve(cur);
  const trainLocked = !petOpAllowed(access, "train");
  const evolveLocked = !petOpAllowed(access, "evolve");
  const inheritLocked = !petOpAllowed(access, "inherit");
  const equipLocked = !petOpAllowed(access, "equip");

  const act = (tag: string, fn: () => void) => { setFlash(tag); fn(); };

  return (
    <div>
      <div className="flex flex-wrap gap-1.5">
        {owned.map((p) => (
          <button type="button" key={p.petId} onClick={() => onSelect(p.petId)}
            className={`rounded-full border px-2.5 py-1 text-[11.5px] ${cur?.petId === p.petId
              ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-sub"}`}>
            {p.name} Lv.{p.level}
          </button>
        ))}
        {!owned.length ? (
          <button type="button" onClick={onGoDraw} className="rounded-full border border-warn px-2.5 py-1 text-[11.5px] text-warn">
            还没有宠物，去抽卡
          </button>
        ) : null}
      </div>

      {cur ? (
        <div className="mt-3 grid grid-cols-[240px_1fr] gap-3">
          <div className={`pet-grow relative rounded-[14px] border border-line bg-card-alt p-3 text-center ${evolved ? "pet-evolved" : ""}`}>
            {flash.startsWith("train") ? (
              <span className="pet-float" key={flash} style={{ left: "50%" }} aria-hidden>+1</span>
            ) : null}
            {flash.startsWith("evolve") ? (
              <span className="pet-float" key={flash} style={{ left: "50%" }} aria-hidden>进化成功</span>
            ) : null}
            <img src={`/pets/${cur.petId}.png`} alt="" className="mx-auto" />
            <h3 className="mt-1 text-[13px] font-semibold">{cur.name}</h3>
            <div className="text-[11px] text-ink-sub">
              {RARITY[cur.rarity as keyof typeof RARITY] || "普通"} · Lv.{cur.level}
              {w?.equippedPetId === cur.petId ? " · 展示中" : ""}
            </div>
            <Button size="sm" variant="secondary" className="mt-2 w-full"
              disabled={busy || equipLocked || w?.equippedPetId === cur.petId}
              title={petLockReason(access, "equip")}
              onClick={() => onEquip(cur.petId)}>
              设为展示宠物
            </Button>
          </div>

          <div>
            <div className="rounded-[10px] border border-line bg-card-alt p-3">
              {ATTRS.map((a) => (
                <div key={a.key} className="mb-2">
                  <div className="flex justify-between text-[11px]">
                    <span>{a.label}</span><span className="tnum">{cur[a.key]} / {cur.attrCap}</span>
                  </div>
                  <div className="pet-slots mt-1">
                    {Array.from({ length: cur.attrCap }).map((_, i) => (
                      <i key={i} className={i < cur[a.key] ? "on" : ""} />
                    ))}
                  </div>
                </div>
              ))}
              <div className="mt-2 flex flex-wrap gap-1.5">
                {ATTRS.map((a) => (
                  <Button key={a.key} size="sm" disabled={busy || trainLocked || (w?.points ?? 0) < trainSure || cur[a.key] >= cur.attrCap}
                    title={petLockReason(access, "train") || (cur[a.key] >= cur.attrCap ? `${a.label}已满 ${cur.attrCap}/${cur.attrCap}` : insufficientText(trainSure, w?.points ?? 0))}
                    onClick={() => act(`train-${a.key}`, () => onTrain(cur.petId, "specific", a.api))}>
                    {a.label} +1（{trainSure}★）
                  </Button>
                ))}
                <Button size="sm" disabled={busy || trainLocked || (w?.points ?? 0) < trainRand}
                  title={petLockReason(access, "train") || insufficientText(trainRand, w?.points ?? 0)}
                  onClick={() => act("train-random", () => onTrain(cur.petId, "random"))}>
                  随机 +1（{trainRand}★ · {trainRate}%）
                </Button>
                <Button size="sm" variant="ok" className={evolved ? "pet-pulse-sure" : ""}
                  disabled={busy || evolveLocked || !evolved || (w?.points ?? 0) < evoSure}
                  title={petLockReason(access, "evolve") || (!evolved ? "三属性满才能进化" : insufficientText(evoSure, w?.points ?? 0))}
                  onClick={() => act("evolve-sure", () => onUpgrade(cur.petId, "sure"))}>
                  {evoSure}★ 进化必成
                </Button>
                <Button size="sm" disabled={busy || evolveLocked || !evolved || (w?.points ?? 0) < evoChance}
                  title={petLockReason(access, "evolve") || (!evolved ? "三属性满才能进化" : insufficientText(evoChance, w?.points ?? 0))}
                  onClick={() => act("evolve-chance", () => onUpgrade(cur.petId, "chance"))}>
                  {evoChance}★ 概率 {evoRate}%
                </Button>
              </div>
            </div>
            {result?.celebrate ? (
              <div className="mt-2 rounded-[8px] border border-warn bg-warn-soft px-2 py-1.5 text-[11.5px]">
                {result.celebrate.text}（全班祝贺 10 秒）
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="mt-3 rounded-[10px] border border-line bg-card-alt p-6 text-center text-[12px] text-ink-sub">
          还没有宠物。完成全对题目攒够 {boxCost} ★，去抽卡页换一个盲盒吧！
        </div>
      )}

      {cur && others.length ? (
        <div className="mt-3 rounded-[10px] border border-warn bg-warn-soft p-3">
          <div className="flex items-center gap-2">
            <b className="text-[12px]">化成刚抽到的 {to?.name}</b>
            <Badge tone="warn">80% 继承</Badge>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {others.map((p) => (
              <button type="button" key={p.petId} onClick={() => setTarget(p.petId)}
                className={`rounded-full border px-2.5 py-1 text-[11.5px] ${to?.petId === p.petId
                  ? "border-warn bg-card text-warn" : "border-line text-ink-sub"}`}>
                {p.name}
              </button>
            ))}
          </div>
          <div className="mt-2 grid grid-cols-[1fr_70px_1fr] items-center gap-2 text-center">
            <div>
              <img src={`/pets/${cur.petId}.png`} alt="" className="mx-auto h-12 w-12 object-contain" />
              <div className="text-[10.5px]">{ATTRS.map((a) => cur[a.key]).join("/")}</div>
            </div>
            <div className={`pet-inherit-flow ${flash === "inherit" ? "" : ""}`} key={flash === "inherit" ? flash : "idle"} aria-hidden />
            <div>
              <img src={`/pets/${to?.petId}.png`} alt="" className="mx-auto h-12 w-12 object-contain" />
              <div className="text-[10.5px]">
                {to ? ATTRS.map((a) => targetInheritValue(to[a.key], cur[a.key], to.attrCap)).join("/") : "—"}
              </div>
            </div>
          </div>
          <div className="mt-1 text-center text-[11px] text-ink-sub">
            等级不继承，源宠物属性回 1/1/1。
          </div>
          <Button size="sm" variant="primary" className="mt-2"
            disabled={busy || inheritLocked || !to || !hasProgress}
            title={petLockReason(access, "inherit") || (!hasProgress ? "源宠物还没有可继承的培养值" : "免费继承，不消耗星")}
            onClick={() => act("inherit", () => to && onInherit(cur.petId, to.petId))}>
            继承到 {to?.name}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

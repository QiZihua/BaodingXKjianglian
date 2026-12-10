/* 宠物功能 API（5.3.1）：学生端钱包/操作 + 教师端配置与统计。 */
import { post, request } from "./api";

export type PetWallet = {
  points: number; shards: number; eggs: number; drawCount: number;
  pityCount: number; equippedPetId: string; updatedAt?: number;
};
export type PetOwned = {
  petId: string; name: string; rarity: string; level: number;
  attrInt: number; attrSta: number; attrAgi: number; attrCap: number;
  source?: string; obtainedAt?: number;
};
export type PetCatalogItem = {
  id: string; name: string; category: string; rarity: string;
};
export type PetCelebration = {
  id: number; student: string; seatNo: number; petId: string; petName: string;
  rarity: string; event: string; text: string; ts: number; duration: number;
};
export type PetAccessState = {
  enabled: boolean;
  mode: "always" | "windows" | "manual";
  locked: boolean;
  reason: string;
  ops: Record<string, boolean>;
  windows: { start: string; end: string }[];
  nextOpenAt: number;
  nextOpenText: string;
  updatedAt: number;
};
export type PetState = {
  wallet: PetWallet; owned: PetOwned[]; catalog: PetCatalogItem[];
  config: Record<string, unknown>; celebrations: PetCelebration[];
  access?: PetAccessState;
};
export type PetResult = {
  ok: boolean; error?: string; reason?: string; need?: number; egg?: boolean; forced?: boolean;
  shards?: number; duplicate?: boolean; success?: boolean; petId?: string;
  name?: string; rarity?: string; celebrate?: PetCelebration; wallet?: PetWallet;
  from?: string; to?: string; rate?: number;
  fromAttrs?: Record<string, number>; inherited?: Record<string, number>;
  toAttrs?: Record<string, number>; pet?: PetOwned;
};
export type PetOverviewRow = {
  klass: string; student: string; points: number; shards: number; eggs: number;
  equippedPetId: string; pets: number; maxLevel: number;
};

export const petApi = {
  state: () => request<PetState>("/api/student/pet"),
  catalog: () => request<{ items: PetCatalogItem[] }>("/api/student/pet/catalog"),
  draw: (pay: "stars" | "shards" = "stars") =>
    post<PetResult>("/api/student/pet/draw", { pay }),
  openEgg: () => post<PetResult>("/api/student/pet/open-egg", {}),
  train: (petId: string, mode: "specific" | "random", attr = "attr_int") =>
    post<PetResult>("/api/student/pet/train", { petId, mode, attr }),
  upgrade: (petId: string, mode: "sure" | "chance") =>
    post<PetResult>("/api/student/pet/upgrade", { petId, mode }),
  equip: (petId: string) => post<PetResult>("/api/student/pet/equip", { petId }),
  /** 5.3.2：把当前培养值按 80% 继承给另一只宠物 */
  inherit: (fromPetId: string, toPetId: string) =>
    post<PetResult>("/api/student/pet/inherit", { fromPetId, toPetId }),

  overview: (klass: string) =>
    request<{ items: PetOverviewRow[] }>(
      `/api/teacher/pet/overview?klass=${encodeURIComponent(klass)}`),
  ledger: (klass: string, student = "") =>
    request<{ items: Record<string, unknown>[] }>(
      `/api/teacher/pet/ledger?klass=${encodeURIComponent(klass)}&student=${encodeURIComponent(student)}`),
  config: () => request<Record<string, unknown>>("/api/teacher/pet/config"),
  setConfig: (values: Record<string, unknown>) =>
    request<Record<string, unknown>>("/api/teacher/pet/config", {
      method: "PUT", body: JSON.stringify(values),
    }),
  grant: (body: { klass: string; student: string; kind: string; amount?: number; petId?: string; reason?: string }) =>
    post<PetResult>("/api/teacher/pet/grant", body),
};

/* ------------------------------------------------------------------
   5.5.3：宠物规则默认值 —— 前端唯一真源（6 题/课口径）
   ★ 改这里必须同步 src/teacher/db_parts/pets.py 的 DEFAULTS（一端 Python 内核、
     一端 TS 前端，语言不同所以各存一份）。以前每个页面各写各的
     `|| 10` / `|| 68` / `?? 0.30`，改了规则后学生端照样显示旧数字 ——
     现在所有 fallback 一律走 petNum()，规则页「恢复默认」也用这份。
   ------------------------------------------------------------------ */
export const PET_DEFAULTS = {
  points_per_question: 1,
  box_cost_stars: 4,
  box_egg_rate: 0.5,
  box_shard_min: 4,
  box_shard_max: 8,
  box_shard_cost: 16,
  pity_draws: 4,
  train_cost_specific: 3,
  train_cost_random: 1,
  train_random_rate: 0.2,
  upgrade_cost_sure: 10,
  upgrade_cost_chance: 5,
  upgrade_chance_rate: 0.3,
  level_max: 10,
  celebrate_seconds: 10,
} as const;

export const PET_RARITY_DEFAULTS = { normal: 0.55, rare: 0.33, shine: 0.12 };
export const PET_DUPLICATE_DEFAULTS = { normal: 8, rare: 16, shine: 32 };

export type PetNumKey = keyof typeof PET_DEFAULTS;

/** 读配置数值：配置缺失/非法时回落到唯一真源，页面不再各写一份默认值 */
export function petNum(cfg: Record<string, unknown> | undefined, key: PetNumKey): number {
  const raw = cfg?.[key];
  if (raw === undefined || raw === null || raw === "") return PET_DEFAULTS[key];
  const n = Number(raw);
  return Number.isFinite(n) ? n : PET_DEFAULTS[key];
}

/* ------------------------------------------------------------------
   纯派生值（两端共用同一口径；不落库、不改 API 契约）
   ------------------------------------------------------------------ */
export function distanceToBox(wallet: { points?: number } | undefined, config: Record<string, unknown> | undefined): number {
  const cost = petNum(config, "box_cost_stars");
  return Math.max(0, cost - Number(wallet?.points ?? 0));
}

export function canEvolve(pet: PetOwned | undefined): boolean {
  if (!pet) return false;
  return pet.attrInt >= pet.attrCap && pet.attrSta >= pet.attrCap && pet.attrAgi >= pet.attrCap;
}

export function inheritValue(src: number): number {
  return Math.max(1, Math.floor(Number(src || 1) * 0.8));
}

export function targetInheritValue(current: number, src: number, cap: number): number {
  return Math.min(cap, Math.max(Number(current || 1), inheritValue(src)));
}

export function insufficientText(need: number, have: number, unit = "星"): string {
  const gap = Math.max(0, Math.ceil(Number(need || 0)) - Math.ceil(Number(have || 0)));
  return gap > 0 ? `还差 ${gap} ${unit}` : "";
}

/** 5.3.3：按服务端派生权限判断某个操作是否允许（旧内核无 access 时默认允许） */
export function petOpAllowed(access: PetAccessState | undefined, op: string): boolean {
  if (!access) return true;
  if (access.locked || access.enabled === false) return false;
  return access.ops?.[op] !== false;
}

/** 禁用原因：优先服务端 reason，再退回单项关闭说明 */
export function petLockReason(access: PetAccessState | undefined, op: string): string {
  if (!access) return "";
  if (access.locked || access.enabled === false) {
    return access.reason || "老师已暂停宠物操作";
  }
  if (access.ops?.[op] === false) return "老师已关闭这项操作";
  return "";
}

/** 教师端流水 kind → 老师看得懂的动作 */
export function formatLedgerKind(kind: string, detail?: Record<string, unknown>): string {
  const d = detail || {};
  switch (kind) {
    case "points_in": return "全对得星";
    case "draw": return d.egg ? "抽到宠物蛋" : "抽奖得碎片";
    case "open_egg": return d.petId ? `开蛋 → ${String(d.petId)}` : "开蛋";
    case "train": return "培养属性 +1";
    case "upgrade": return d.success ? "进化成功" : "进化未成功";
    case "exchange": return d.petId ? "碎片兑换宠物" : "碎片换盲盒";
    case "inherit": return "培养继承（80%）";
    case "grant": return "教师发放";
    default: return kind || "其他";
  }
}

/* 宠物功能 API（5.3.1）：学生端钱包/操作 + 教师端配置与统计。 */
import { ApiError, post, request } from "./api";

/** ★ 5.8.4（S9）：一次点击一个请求号。教师端按 ref 幂等，同号重发不再重复扣星/碎片。 */
const rid = () =>
  (globalThis.crypto?.randomUUID?.() ?? `r${Date.now()}${Math.random().toString(16).slice(2)}`);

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
/** 5.8.4：权限彻底简化为一个开关。旧字段mode/windows/ops已下线，
 * 保留可选声明只为兼容旧内核回包，新页面不再读它们。 */
export type PetAccessState = {
  enabled: boolean;
  locked: boolean;
  reason: string;
  updatedAt: number;
  mode?: "always" | "windows" | "manual";
  ops?: Record<string, boolean>;
  windows?: { start: string; end: string }[];
  nextOpenAt?: number;
  nextOpenText?: string;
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
  klass: string; student: string; seat?: string; points: number; shards: number; eggs: number;
  equippedPetId: string; pets: number; maxLevel: number;
  /* 6.2.6：本堂口径（since>0）才下发；false = 本堂还没任何流水 */
  sessionPoints?: number; sessionActive?: boolean;
};

/* ------------------------------------------------------------------
   5.8.4 教师端宠物页：真聚合 dashboard / 学生卡 / 高光
   ------------------------------------------------------------------ */
export type PetMetrics = {
  pointsOut: number; receivers: number; perCapita: number; rosterTotal: number;
  idle: number; catalog: number; rare: number; shine: number; newThisWeek: number;
  eggs: number; eggPeople: number; pending: number;
};
export type PetHighlight = {
  id: number; student: string; petId: string; petName: string;
  rarity: string; event: string; text: string; ts: number;
};
export type PetDashboard = {
  metrics: PetMetrics; rows: PetOverviewRow[];
  highlights: PetHighlight[];
  config: Record<string, unknown>;
  updatedAt: number; catalogVersion: number;
};
export type PetStudentDetail = {
  student: string; klass: string; wallet: PetWallet;
  owned: PetOwned[];
  bonds: { ok?: boolean; active?: { bondId: string; name: string; effect: Record<string, unknown> }[] } & Record<string, unknown>;
  ledger: Record<string, unknown>[];
};
export type PetConfigLogItem = {
  key: string; oldValue: string; newValue: string; operator: string; ts: number;
};

/* ------------------------------------------------------------------
   5.6.0 学生端：课堂任务 / 碎片商店 / 宠物羁绊
   ★ 后端 op 通道只有 "claim_task" / "buy" 两个写操作；这里把内核返回
     归一成前端固定字段，页面不猜字段名。缺字段一律回落到安全值，
     避免新接口某次漏字段就把整块面板打回空态。
   ------------------------------------------------------------------ */
export type PetTaskStatus = "ready" | "active" | "done";
export type PetTask = {
  id: string;
  title: string;
  status: PetTaskStatus;
  progress: number;
  target: number;
  rewardStars: number;
  rewardShards: number;
  rewardEggs: number;
  /** 可领取时显示达成时间；否则显示截止说明 */
  whenText: string;
  hint: string;
};
export type PetShopIcon = "box" | "star" | "egg" | "paw" | "gem" | "lock";
export type PetShopItem = {
  id: string;
  sku: string;
  name: string;
  desc: string;
  price: number;
  limitText: string;
  /** 剩余可兑次数；undefined = 不限购 */
  remaining?: number;
  icon: PetShopIcon;
  rarity: "normal" | "rare" | "shine";
  enabled: boolean;
};
export type PetBondPet = {
  petId: string;
  label: string;
  rarity: string;
  owned: boolean;
  /** 任意闪光：用星形占位，不绑定具体 petId */
  anyShine?: boolean;
};
export type PetBond = {
  id: string;
  title: string;
  status: "active" | "progress" | "locked";
  effectText: string;
  needText: string;
  ownedCount: number;
  requiredCount: number;
  pets: PetBondPet[];
};
export type PetTasksData = { items: PetTask[] };
/**
 * ★ 5.8.7 本轮任务结算结果（教师端算好、学生端只播报）。
 * `allDone=true` 走"恭喜完成"，否则走"鼓励 + 按比例拿到的星"。
 */
export type TaskSettleItem = {
  id: number;
  taskId: string;
  stars: number;
  done: number;
  total: number;
  allDone: boolean;
  reason: "complete" | "deadline" | "endclass" | "manual" | string;
};
export type PetShopData = { items: PetShopItem[] };
export type PetBondsData = { items: PetBond[] };
/** ★ 5.8.1：已兑换未使用 —— 学生在商店页「我的兑换」里点「使用」才到账 */
export type PetPendingItem = {
  id: number;
  sku: string;
  name: string;
  kind: string;
  ts: number;
  /** 使用后将到账的内容（5.8.4：draws=当场兑现一次抽奖） */
  granted: { points?: number; eggs?: number; draws?: number; petId?: string };
};
export type PetOpResult = PetResult & { message?: string };

type RawRec = Record<string, unknown>;

const rawObject = (v: unknown): RawRec =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as RawRec) : {};
const rawArray = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const rawNum = (v: unknown, fallback = 0): number => {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
};
const rawText = (v: unknown, fallback = ""): string =>
  typeof v === "string" ? v : v === undefined || v === null ? fallback : String(v);
const pick = (o: RawRec, keys: string[]): unknown => {
  for (const k of keys) if (o[k] !== undefined && o[k] !== null && o[k] !== "") return o[k];
  return undefined;
};
/** GET 响应有时是裸数组，有时包在 items/tasks/list 里，都收进来 */
const rawItems = (v: unknown): unknown[] => {
  if (Array.isArray(v)) return v;
  const o = rawObject(v);
  for (const k of ["items", "tasks", "list", "shop", "bonds"]) {
    const arr = rawArray(o[k]);
    if (arr.length) return arr;
  }
  return [];
};
/** 内核时间是秒/毫秒时间戳；只给界面看时分，不暴露原始数字 */
const timeTextOf = (v: unknown): string => {
  if (typeof v === "string") return v;
  const n = rawNum(v, 0);
  if (!n) return "";
  const ms = n > 1e12 ? n : n > 1e9 ? n * 1000 : 0;
  if (!ms) return "";
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
/** 教师端限购写作 "3/day" / "1/week" / "1/user"，这里翻成学生看得懂的角标 */
const limitTextOf = (v: unknown): string => {
  const s = rawText(v);
  const m = /^(\d+)\/(day|week|user)$/.exec(s);
  if (!m) return s;
  return m[2] === "day" ? `每日 ${m[1]} 次` : m[2] === "week" ? `每周 ${m[1]} 次` : `每人 ${m[1]} 次`;
};
const effectTextOf = (v: unknown): string => {
  const o = rawObject(v);
  const parts: string[] = [];
  const sign = (n: number) => `${n >= 0 ? "+" : ""}${n}`;
  if (o.shards !== undefined) parts.push(`碎片 ${sign(rawNum(o.shards, 0))}`);
  if (o.eggRate !== undefined || o.egg_rate !== undefined) {
    const n = rawNum(o.eggRate ?? o.egg_rate, 0) * 100;
    parts.push(`出蛋率 ${sign(Math.round(n))}%`);
  }
  if (o.pity !== undefined) parts.push(`保底抽数 ${sign(rawNum(o.pity, 0))}`);
  if (o.points !== undefined) parts.push(`星 ${sign(rawNum(o.points, 0))}`);
  return parts.join(" · ");
};

function normalizeTask(v: unknown, i: number): PetTask {
  const o = rawObject(v);
  const reward = rawObject(pick(o, ["reward", "rewards"]));
  const target = Math.max(1, Math.round(rawNum(pick(o, ["target", "goal", "need", "total", "required"]), 1)));
  const ratio = pick(o, ["ratio", "progressRatio", "percent"]);
  const progress = ratio !== undefined
    ? Math.min(target, Math.max(0, Math.round(rawNum(ratio) * target)))
    : Math.max(0, Math.round(rawNum(pick(o, ["progress", "done", "current", "value", "count"]), 0)));
  const claimedRaw = pick(o, ["claimed", "received"]);
  const readyRaw = pick(o, ["claimable", "ready", "achieved"]);
  const flagClaimed = claimedRaw === true || Number(claimedRaw) === 1;
  const flagReady = readyRaw === true || Number(readyRaw) === 1;
  const st = rawText(pick(o, ["status", "state"])).toLowerCase();
  const status: PetTaskStatus = flagClaimed || ["claimed", "done", "completed", "received"].includes(st)
    ? "done"
    : flagReady || ["ready", "claimable", "achieved", "can_claim"].includes(st) || progress >= target
      ? "ready"
      : "active";
  return {
    id: rawText(pick(o, ["id", "taskId", "key"]), String(i)),
    title: rawText(pick(o, ["title", "name", "label"]), "课堂任务"),
    status,
    progress,
    target,
    rewardStars: Math.max(0, Math.round(rawNum(pick(o, ["rewardStars", "rewardPoints", "stars", "points"]) ?? pick(reward, ["stars", "points", "score"]), 0))),
    rewardShards: Math.max(0, Math.round(rawNum(pick(o, ["rewardShards", "shards"]) ?? pick(reward, ["shards", "gem"]), 0))),
    rewardEggs: Math.max(0, Math.round(rawNum(pick(o, ["rewardEggs", "eggs"]) ?? pick(reward, ["eggs"]), 0))),
    whenText: timeTextOf(pick(o, ["whenText", "achievedAtText", "achievedAt", "timeText"]))
      || rawText(pick(o, ["deadlineText", "deadline"])),
    hint: rawText(pick(o, ["hint", "note", "desc", "description"])),
  };
}

function normalizeShopItem(v: unknown, i: number): PetShopItem {
  const o = rawObject(v);
  const payload = rawObject(pick(o, ["payload"]));
  const rarityRaw = rawText(pick(o, ["rarity", "tier"]) ?? pick(payload, ["rarity", "tier"])).toLowerCase();
  const kindRaw = rawText(pick(o, ["icon", "kind", "type"])).toLowerCase();
  const iconRaw = rawText(pick(payload, ["icon"]), kindRaw).toLowerCase();
  const iconMap: Record<string, PetShopIcon> = {
    draw_ticket: "box", ticket: "box", box: "box", stars: "star", star: "star", egg: "egg", pet: "paw",
  };
  const icon: PetShopIcon = (["box", "star", "egg", "paw", "gem", "lock"] as const)
    .includes(iconRaw as PetShopIcon) ? (iconRaw as PetShopIcon) : (iconMap[iconRaw] || "box");
  const daily = rawNum(pick(o, ["limitPerDay", "dailyLimit", "perDay"]), 0);
  const weekly = rawNum(pick(o, ["limitPerWeek", "weeklyLimit", "perWeek"]), 0);
  const once = rawNum(pick(o, ["limitPerStudent", "perStudent"]), 0);
  const limitText = limitTextOf(pick(o, ["limitText", "limitPer", "limit_per", "limit", "limitDesc"]))
    || (daily ? `每日 ${daily} 次` : weekly ? `每周 ${weekly} 次` : once ? `每人 ${once} 次` : "");
  const stock = pick(o, ["stock", "remain", "quantity"]);
  const available = pick(o, ["enabled", "onSale", "available"]);
  const status = rawText(pick(o, ["status", "state"])).toLowerCase();
  return {
    id: rawText(pick(o, ["id", "skuId"]), String(i)),
    sku: rawText(pick(o, ["sku", "code", "itemId"]), rawText(o.id, String(i))),
    name: rawText(pick(o, ["name", "title"]), "商品"),
    desc: rawText(pick(o, ["desc", "description", "detail"]) ?? pick(payload, ["desc", "description"]), "兑换后可立即使用"),
    price: Math.max(0, Math.round(rawNum(pick(o, ["price", "cost", "priceShards", "price_shards", "shardCost"]), 0))),
    limitText,
    remaining: (() => {
      const left = pick(o, ["remaining", "remainToday", "left", "leftToday"]);
      return left === undefined ? undefined : Math.max(0, Math.round(rawNum(left, 0)));
    })(),
    icon,
    rarity: rarityRaw === "rare" || rarityRaw === "shine" ? rarityRaw : "normal",
    enabled: available !== false && status !== "off" && status !== "offline" && status !== "closed"
      && (stock === undefined || rawNum(stock, -1) === -1 || rawNum(stock, 0) > 0),
  };
}

/* ★ 5.8.1：教师端发来的 requirement.pets 是**字符串数组**
   （["animal_02","animal_03"]，见 src/teacher/db_parts/features.py 的
   DEFAULT_BONDS），旧代码一律当对象取 .petId → 全部丢掉 →
   学生端显示"已收集 0/0 · 还差 0 只 · slot-0 占位"。这里统一兼容两种形态。 */
const idListOf = (v: unknown): string[] =>
  rawArray(v)
    .map((x) => typeof x === "string"
      ? x
      : rawText(pick(rawObject(x), ["petId", "id", "code"])))
    .map((s) => s.trim())
    .filter(Boolean);

function normalizeBond(v: unknown, i: number): PetBond {
  const o = rawObject(v);
  const req = rawObject(pick(o, ["requirement"]));
  const eff = rawObject(pick(o, ["effect"]));
  const reqPets = idListOf(pick(req, ["pets", "petIds"]));
  const requiredIds = idListOf(
    pick(o, ["requiredPetIds", "requiredPets", "petIds", "needs"]),
  ).concat(reqPets);
  const ownedIds = idListOf(pick(o, ["ownedPetIds", "ownedPets", "hasPets"]));
  const reqRarity = rawText(pick(req, ["rarity", "tier"])).toLowerCase();
  const anyShine = pick(o, ["anyShine", "shineOnly", "needShine"]) === true || reqRarity === "shine";
  const petsRaw = rawArray(pick(o, ["pets", "dots", "members"]));
  let pets: PetBondPet[] = petsRaw.map((x, j) => {
    const p = rawObject(x);
    const petId = rawText(pick(p, ["petId", "id", "code"]), requiredIds[j] || String(j));
    return {
      petId,
      label: rawText(pick(p, ["label", "short", "name"]), petId.slice(-2).toUpperCase()),
      rarity: rawText(pick(p, ["rarity", "tier"]), reqRarity),
      owned: pick(p, ["owned", "has", "unlocked"]) === true || ownedIds.includes(petId),
      anyShine: pick(p, ["anyShine"]) === true || anyShine,
    };
  });
  if (!pets.length) {
    const reqCount = Math.max(0, Math.round(rawNum(pick(req, ["count"]), 0)));
    const requiredCount = Math.max(0, Math.round(rawNum(pick(o, ["requiredCount", "needCount", "target", "need", "total"]),
      requiredIds.length || reqCount)));
    const ownedCount = Math.max(0, Math.round(rawNum(pick(o, ["ownedCount", "haveCount", "progress", "done"]),
      ownedIds.filter((id) => requiredIds.includes(id)).length)));
    pets = Array.from({ length: requiredCount }, (_, j) => ({
      petId: requiredIds[j] || `slot-${j}`,
      label: requiredIds[j] ? requiredIds[j].slice(-2).toUpperCase() : "",
      rarity: reqRarity,
      owned: j < ownedCount,
      anyShine,
    }));
  }
  const ownedCount = Math.min(pets.length, pets.filter((p) => p.owned).length);
  const requiredCount = pets.length;
  const st = rawText(pick(o, ["status", "state"])).toLowerCase();
  /* ★ 5.8.8：教师机直接回 active 布尔值，必须认它 —— 稀有度类羁绊
     （任意 3 只闪光）在本地拼不出格子，只看格数会永远算成"未激活"。 */
  const isActive = pick(o, ["active", "activated"]) === true;
  const status: PetBond["status"] = isActive || st === "active" || st === "done"
    || (ownedCount >= requiredCount && requiredCount > 0)
    ? "active"
    : st === "locked" || st === "disabled" || pick(o, ["locked", "disabled"]) === true
      ? "locked"
      : "progress";
  return {
    id: rawText(pick(o, ["id", "bondId", "key"]), String(i)),
    title: rawText(pick(o, ["title", "name", "label"]), "宠物羁绊"),
    status,
    effectText: rawText(pick(o, ["effectText", "bonus", "desc"])) || effectTextOf(eff) || "激活后获得额外奖励",
    needText: rawText(pick(o, ["needText", "requireText", "detail"])),
    ownedCount,
    requiredCount,
    pets,
  };
}

const normalizePending = (v: unknown, i: number): PetPendingItem => {
  const o = rawObject(v);
  const g = rawObject(pick(o, ["granted"]));
  return {
    id: Math.max(0, Math.round(rawNum(pick(o, ["id", "purchaseId"]), 0))),
    sku: rawText(pick(o, ["sku"])),
    name: rawText(pick(o, ["name"]), rawText(pick(o, ["sku"]), "兑换商品")),
    kind: rawText(pick(o, ["kind"])),
    ts: Math.max(0, Math.round(rawNum(pick(o, ["ts", "createdAt"]), 0))),
    granted: {
      points: Math.max(0, Math.round(rawNum(pick(g, ["points"]), 0))),
      eggs: Math.max(0, Math.round(rawNum(pick(g, ["eggs"]), 0))),
      draws: Math.max(0, Math.round(rawNum(pick(g, ["draws", "drawCount"]), 0))),
      petId: rawText(pick(g, ["petId"])),
    },
  };
};

const normalizeTaskList = (v: unknown): PetTasksData => ({
  items: rawItems(v).map(normalizeTask),
});
const normalizeShopList = (v: unknown): PetShopData => ({
  items: rawItems(v).map(normalizeShopItem),
});
const normalizeBondList = (v: unknown): PetBondsData => ({
  items: rawItems(v).map(normalizeBond),
});

/** 内核重启（OFFLINE）不弹打扰提示，沿用 5.5.2 口径 */
export function isPetOfflineError(e: unknown): boolean {
  return e instanceof ApiError && e.code === "OFFLINE";
}

export const petApi = {
  state: () => request<PetState>("/api/student/pet"),
  catalog: () => request<{ items: PetCatalogItem[] }>("/api/student/pet/catalog"),
  draw: (pay: "stars" | "shards" = "stars") =>
    post<PetResult>("/api/student/pet/draw", { pay, reqId: rid() }),
  /** ★ 7.0.5：扣费类操作一律带 reqId —— 教师机写库卡住时 6 秒超时会重试，
   *  没有请求号就会多开一颗蛋 / 多扣一次星。 */
  openEgg: () => post<PetResult>("/api/student/pet/open-egg", { reqId: rid() }),
  train: (petId: string, mode: "specific" | "random", attr = "attr_int") =>
    post<PetResult>("/api/student/pet/train", { petId, mode, attr, reqId: rid() }),
  upgrade: (petId: string, mode: "sure" | "chance") =>
    post<PetResult>("/api/student/pet/upgrade", { petId, mode, reqId: rid() }),
  equip: (petId: string) => post<PetResult>("/api/student/pet/equip", { petId }),
  /** 5.3.2：把当前培养值按 80% 继承给另一只宠物 */
  inherit: (fromPetId: string, toPetId: string) =>
    post<PetResult>("/api/student/pet/inherit", { fromPetId, toPetId, reqId: rid() }),

  /* 5.6.0：三新功能。GET 由内核按当前学生身份返回；写操作统一走 pet/op。 */
  tasks: async () => normalizeTaskList(await request<unknown>("/api/student/tasks")),
  shop: async () => normalizeShopList(await request<unknown>("/api/student/shop")),
  bonds: async () => normalizeBondList(await request<unknown>("/api/student/bonds")),
  /** 领取走幂等 pet_grant；重复点击只发一次 */
  claimTask: (taskId: string) =>
    post<PetOpResult>("/api/student/pet/op", { action: "claim_task", taskId }),
  /** sku 为教师端商品配置里的唯一标识；兑换后进「我的兑换」，不直接到账 */
  buy: (sku: string) =>
    post<PetOpResult>("/api/student/pet/op", { action: "buy", sku, reqId: rid() }),
  /**
   * ★ 5.8.7：取走本轮任务的结算播报（完成彩蛋 / 截止结算）。
   * 取一次即清空 —— 教师端那边同步置"已播"，断线重连不会重复弹。
   */
  taskSettle: async (): Promise<TaskSettleItem[]> => {
    const r = await request<{ items?: TaskSettleItem[] }>(
      "/api/student/tasks/settle");
    return Array.isArray(r.items) ? r.items : [];
  },
  /** ★ 5.8.1：已兑换未使用的物品（应用户要求：看得见才不像吞积分） */
  pending: async () => ({
    items: (await request<unknown>("/api/student/pending") as { items?: unknown[] })
      .items?.map(normalizePending) ?? [],
  }),
  /** ★ 5.8.1：点「使用」才真正把奖励发到钱包，重复点只发一次 */
  useItem: (purchaseId: number) =>
    post<PetOpResult>("/api/student/pet/op", { action: "shop_use", purchaseId }),

  overview: (klass: string) =>
    request<{ items: PetOverviewRow[] }>(
      `/api/teacher/pet/overview?klass=${encodeURIComponent(klass)}`),
  ledger: (klass: string, student = "", limit = 100) =>
    request<{ items: Record<string, unknown>[] }>(
      `/api/teacher/pet/ledger?klass=${encodeURIComponent(klass)}`
      + `&student=${encodeURIComponent(student)}&limit=${limit}`),
  config: () => request<Record<string, unknown>>("/api/teacher/pet/config"),
  setConfig: (values: Record<string, unknown>) =>
    request<Record<string, unknown>>("/api/teacher/pet/config", {
      method: "PUT", body: JSON.stringify(values),
    }),
  /* 5.8.4：宠物页聚合接口 */
  dashboard: (klass: string, scope: "session" | "all" = "session") =>
    request<PetDashboard>(`/api/teacher/pet/dashboard?klass=${encodeURIComponent(klass)}&scope=${scope}`),
  studentDetail: (klass: string, student: string, scope: "session" | "all" = "session") =>
    request<PetStudentDetail>(`/api/teacher/pet/student?klass=${encodeURIComponent(klass)}`
      + `&student=${encodeURIComponent(student)}&scope=${scope}`),
  highlights: (klass: string, scope: "session" | "all" = "session") =>
    request<{ items: PetHighlight[] }>(`/api/teacher/pet/highlights?klass=${encodeURIComponent(klass)}&scope=${scope}`),
  configLog: (limit = 5) =>
    request<{ items: PetConfigLogItem[] }>(`/api/teacher/pet/config-log?limit=${limit}`),
  /** 5.8.4：只改总开关，一次点击即生效，不触发整包规则保存 */
  setAccess: (enabled: boolean) =>
    request<{ enabled: boolean }>("/api/teacher/pet/access", {
      method: "PUT", body: JSON.stringify({ enabled }),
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
/* ★ 5.8.8：与内核 src/pet_rules.py 保持一致（单抽 10★ / 保底 5 抽）。
   这两处任一处改了都要同步 —— 前端只在"内核没连上"时才会用到这份值。 */
export const PET_DEFAULTS = {
  points_per_question: 1,
  box_cost_stars: 10,
  box_egg_rate: 0.6,
  box_shard_min: 4,
  box_shard_max: 8,
  box_shard_cost: 16,
  pity_draws: 5,
  train_cost_specific: 2,
  train_cost_random: 1,
  train_random_rate: 0.2,
  upgrade_cost_sure: 12,
  upgrade_cost_chance: 6,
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
export function petLockReason(access: PetAccessState | undefined, _op?: string): string {
  if (!access) return "";
  if (access.locked || access.enabled === false) {
    return access.reason || "功能未解禁，请在老师指导下使用";
  }
  if (access.ops?.[_op || ""] === false) return "老师已关闭这项操作";
  return "";
}

/** 教师端流水 kind → 老师看得懂的动作。
 *  ★ 5.8.4 A1：后端 pet_ledger 已把 detail 解析成对象，这里直接读 egg/petId；
 *  ★ 5.8.4 A2：补齐 5.6.0 后新增的 task_claim / shop_buy / shop_use。 */
export function formatLedgerKind(kind: string, detail?: unknown): string {
  const d: unknown = detail || {};
  // 旧内核可能仍回 JSON 字符串，兜底再解一次，避免显示成英文/错文案
  const obj: Record<string, unknown> = typeof d === "string"
    ? (() => { try { return JSON.parse(d) || {}; } catch { return {}; } })()
    : rawObject(d);
  const name = (v: unknown) => (v ? String(v) : "");
  switch (kind) {
    case "points_in": return "第 N 题全对";
    case "draw": return obj.egg ? "抽奖 → 宠物蛋" : "抽奖 → 碎片";
    case "open_egg": return obj.petId ? `孵化 → ${name(obj.petName || obj.petId)}` : "孵化宠物蛋";
    case "train": return "培养 · 属性 +1";
    case "upgrade": return obj.success === false ? "进化未成功" : "进化成功";
    case "exchange": return obj.petId ? `碎片兑换 → ${name(obj.petName || obj.petId)}` : "碎片换盲盒";
    case "inherit": return `培养继承（80%）→ ${name(obj.to || obj.toPetId)}`;
    case "grant": return "教师补发";
    case "task_claim": return `领取任务${name(obj.title) ? `「${name(obj.title)}」` : ""}`;
    case "shop_buy": return `兑换${name(obj.name || obj.sku) ? `「${name(obj.name || obj.sku)}」` : "商品"}`;
    case "shop_use": return `使用${name(obj.name || obj.sku) ? `「${name(obj.name || obj.sku)}」` : "兑换券"}`;
    default: return kind || "其他";
  }
}

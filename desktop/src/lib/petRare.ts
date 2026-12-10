/* 宠物稀有度的视觉规范（5.5.3）
 *
 * ★ 为什么单独一个文件：稀有度要在**两端**保持一致 ——
 *   学生端的图鉴/抽卡/佩戴、教师端的宠物总览、发礼包的宠物选择器。
 *   以前各页面自己写 `RARITY = { normal: "普通", ... }`，只有中文标签、
 *   没有颜色，所以「普通猫」和「闪光鹿」在学生眼里一模一样，
 *   开出一只闪光也没人觉得高兴。
 *
 * ★ 用户的约定：普通-白 / 稀有-紫 / 闪光-金。
 *   浅色主题下纯白不可读，所以「普通」落地为**无彩色的常规字色**
 *   （视觉上就是"没被特别标记"），纯白只留给深色卡片与徽标。
 *   对应令牌见 styles/tokens.css 的 --color-rarity-*（浅色/深色各一套）。
 */

export type PetRarity = "normal" | "rare" | "shine";

export type RarityMeta = {
  label: string;
  /** 名字与主文字色 */
  text: string;
  /** 卡片边框 */
  border: string;
  /** 淡底色（徽标、选中态） */
  soft: string;
  /** 卡片背景微光（只有闪光有） */
  aura: string;
  /** 排序权重（图鉴里贵的排前面） */
  rank: number;
};

export const RARITY_META: Record<PetRarity, RarityMeta> = {
  normal: {
    label: "普通",
    text: "text-rarity-normal",
    border: "border-line",
    soft: "bg-rarity-normal-soft",
    aura: "",
    rank: 0,
  },
  rare: {
    label: "稀有",
    text: "text-rarity-rare",
    border: "border-rarity-rare/55",
    soft: "bg-rarity-rare-soft",
    aura: "",
    rank: 1,
  },
  shine: {
    label: "闪光",
    text: "text-rarity-shine",
    border: "border-rarity-shine/70",
    soft: "bg-rarity-shine-soft",
    /* 金色外扩光晕：用 box-shadow 而不是渐变，深浅主题都成立 */
    aura: "shadow-[0_0_0_1px_var(--color-rarity-shine),0_0_10px_-2px_var(--color-rarity-shine)]",
    rank: 2,
  },
};

export const rarityOf = (r?: string): PetRarity =>
  r === "rare" || r === "shine" ? r : "normal";

export const rarityMeta = (r?: string): RarityMeta => RARITY_META[rarityOf(r)];

/* 学科色（5.9.0 P1 · 从 StudentMain 顶部的常量搬出）
 *
 * 5.6.0 起学科色收敛到 tokens.css 的 --color-subj-*（唯一真源，明暗各一套），
 * 这里只用 var() 引用，深浅主题自动跟随。别再在本文件写死 hex ——
 * HelpDialog 当初就各写了一份，两侧颜色悄悄不一致。
 */
export const SUBJ_COLOR: Record<string, { main: string; soft: string }> = {
  word: { main: "var(--color-subj-word)", soft: "var(--color-subj-word-soft)" },
  excel: { main: "var(--color-subj-excel)", soft: "var(--color-subj-excel-soft)" },
  ppt: { main: "var(--color-subj-ppt)", soft: "var(--color-subj-ppt-soft)" },
  win: { main: "var(--color-subj-win)", soft: "var(--color-subj-win-soft)" },
  net: { main: "var(--color-subj-net)", soft: "var(--color-subj-net-soft)" },
  single: { main: "var(--color-subj-single)", soft: "var(--color-subj-single-soft)" },
  judge: { main: "var(--color-subj-judge)", soft: "var(--color-subj-judge-soft)" },
};

/** 取学科色，未知科目落到 word 色 */
export function subjColor(key: string) {
  return SUBJ_COLOR[key] ?? SUBJ_COLOR.word;
}
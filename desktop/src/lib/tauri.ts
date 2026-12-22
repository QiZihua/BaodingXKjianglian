/* ------------------------------------------------------------------
   桌面壳（Tauri 2）能力调用
   ...
   ------------------------------------------------------------------ */

import type { HintItem } from "./api";

export type FloatQuestion = {
  id: number;
  /** 科目/题型名：Word / Excel / 单选题 … */
  kind: string;
  title: string;
  stem: string;
  /** 科目 key：word/excel/ppt/win/net，用于学科色 */
  type: string;
  /** 操作题提示卡（由主窗口随题面一并预置到壳状态，浮窗按钮据此判断可用性） */
  hints?: HintItem[];
  /** 本题是否已打开过提示卡 */
  usedHint?: boolean;
  /** 提示按钮是否禁用（未做题 / 满分） */
  hintLocked?: boolean;
};

export type { HintItem };

/** 提示窗收到的本题载荷 */
export type HintQuestion = {
  id: number;
  kind: string;
  title: string;
  /** 科目 key：word/excel/ppt/win/net，用于学科色 */
  type: string;
  hints: HintItem[];
  /** 有题但还不能看提示时的一句话说明（未判分 / 已满分），优先于空态文案 */
  note?: string;
};

declare global {
  interface Window {
    /** 题面浮窗页面标记（壳用 initialization_script 打上） */
    __XK_FLOAT__?: boolean;
    /** 壳推给浮窗的题面内容 */
    __XK_FLOAT_Q__?: FloatQuestion | null;
    /** 操作提示窗页面标记（壳用 initialization_script 打上） */
    __XK_HINT__?: boolean;
    /** 壳推给提示窗的提示卡内容 */
    __XK_HINT_Q__?: HintQuestion | null;
    /** 屏幕正中「通知窗」页面标记（5.8.0，承载必须立即处理的一条消息） */
    __XK_NOTICE__?: boolean;
    /** 讲题窗口页面标记（壳用 initialization_script 打上）。
     *  ★ 4.0 起讲题是**教师端里的第二个原生窗口**（同一进程、同一内核），
     *   不再是独立 exe —— 老师在一个程序里既看全班成绩、又打开素材讲题。 */
    __XK_TEACH__?: boolean;
  }
}

export function isShell(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** 是否跑在题面浮窗里（浮窗是壳开的第二个窗口） */
export function isFloatWindow(): boolean {
  return typeof window !== "undefined" && !!window.__XK_FLOAT__;
}

/** 是否跑在操作提示窗里（壳开的第三个独立置顶窗） */
export function isHintWindow(): boolean {
  return typeof window !== "undefined" && !!window.__XK_HINT__;
}

/** 是否跑在屏幕正中「通知窗」里（5.8.0，独立置顶窗） */
export function isNoticeWindow(): boolean {
  return typeof window !== "undefined" && !!window.__XK_NOTICE__;
}

/** 是否跑在「讲题窗口」里（教师端里的第二个原生窗口）。
 *
 * ★ 与 isFloatWindow 的区别：讲题窗口**不是**独立进程，
 *   它和教师端主窗口共用同一个内核（同一份 token、同一套 API），
 *   所以这里的判断只是"界面用讲题模式渲染"，不是"连另一个内核"。
 */
export function isTeachWindow(): boolean {
  return typeof window !== "undefined" && !!window.__XK_TEACH__;
}

export async function invoke<T>(
  cmd: string,
  args?: Record<string, unknown>,
): Promise<T> {
  const internals = (
    window as unknown as {
      __TAURI_INTERNALS__?: { invoke?: (c: string, a?: unknown) => Promise<unknown> };
    }
  ).__TAURI_INTERNALS__;
  if (!internals?.invoke) {
    throw new Error("当前不是桌面版环境，无法使用该功能");
  }
  return (await internals.invoke(cmd, args)) as T;
}

/** 奖励礼包：用系统默认浏览器打开网址（壳侧只放行 http/https）。 */
export function openUrl(url: string): Promise<void> {
  return invoke<void>("open_url", { url });
}

/* ------------------------------------------------------------------
   操作提示窗（第三个独立置顶原生窗）
   数据流与题面浮窗一致：主窗口 → 壳（ShellState）→ 提示窗轮询读取。
   ------------------------------------------------------------------ */

/** 把本题提示卡预置到壳状态（换题时推进；不负责显示）。 */
export function hintSet(payload: HintQuestion | null): Promise<boolean> {
  return invoke<boolean>("hint_set", { payload });
}

/** 显示提示窗并预置本题提示卡；不传 payload 时沿用壳里已预置的内容（浮窗入口只拉起窗口）。 */
export function hintShow(payload?: HintQuestion | null): Promise<boolean> {
  return invoke<boolean>("hint_show", payload === undefined ? {} : { payload });
}

/** 收起提示窗（提示窗 ✕ 按钮走这里）。 */
export function hintHide(): Promise<boolean> {
  return invoke<boolean>("hint_hide");
}

/** 提示窗当前是否可见（主窗口按钮状态复位用）。 */
export function hintVisible(): Promise<boolean> {
  return invoke<boolean>("hint_visible");
}

/** 记录本题已打开过提示卡（浮窗入口确认后调用；跨 webview 经壳回传主窗口）。 */
export function hintMarkUsed(qid: number): Promise<void> {
  return invoke<void>("hint_mark_used", { qid });
}

/** 取本轮用过提示卡的题号集合（主窗口并入本地 usedHint）。 */
export function hintUsedList(): Promise<number[]> {
  return invoke<number[]>("hint_used_list");
}

/** 清空本轮用过提示卡的记录（新一轮下发时调用）。 */
export function hintClearUsed(): Promise<void> {
  return invoke<void>("hint_clear_used");
}

/** 抹掉单题的「用过提示卡」记录（重置本题时调用，否则重启判分后按钮仍是「已查看提示」）。 */
export function hintUnmarkUsed(qid: number): Promise<void> {
  return invoke<void>("hint_unmark_used", { qid });
}

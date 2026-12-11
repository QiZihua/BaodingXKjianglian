/* ------------------------------------------------------------------
   桌面壳（Tauri 2）能力调用

   为什么不用 @tauri-apps/api：多一个 npm 依赖，就多一次联网安装的风险。
   Tauri 2 的前端最终都会落到 `window.__TAURI_INTERNALS__.invoke`，
   这里封装本项目真正用到的自定义命令（浮窗 / 消息窗 / 奖励网址等）：

     · float_toggle —— 开/关「题面浮窗」（3.x 的题面浮窗，4.0 做成第二个原生窗口）
     · float_set    —— 换题时把新的题面推给浮窗
     · open_url     —— 奖励礼包里用系统浏览器打开 http/https 网址

   浏览器里（设计稿 / 纯前端开发）没有这个对象，调用会直接抛错，
   界面据此给一句人话提示，而不是静默失败。
   ------------------------------------------------------------------ */

export type FloatQuestion = {
  id: number;
  /** 科目/题型名：Word / Excel / 单选题 … */
  kind: string;
  title: string;
  stem: string;
};

declare global {
  interface Window {
    /** 题面浮窗页面标记（壳用 initialization_script 打上） */
    __XK_FLOAT__?: boolean;
    /** 壳推给浮窗的题面内容 */
    __XK_FLOAT_Q__?: FloatQuestion | null;
    /** 「老师的消息」窗页面标记（壳用 initialization_script 打上） */
    __XK_CALL__?: boolean;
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

/** 是否跑在「老师的消息」窗里（壳开的第三个窗口，置顶） */
export function isCallWindow(): boolean {
  return typeof window !== "undefined" && !!window.__XK_CALL__;
}

/** 是否跑在屏幕正中「通知窗」里（5.8.0，独立置顶窗） */
export function isNoticeWindow(): boolean {
  return typeof window !== "undefined" && !!window.__XK_NOTICE__;
}

/** 是否跑在「讲题窗口」里（教师端里的第二个原生窗口）。
 *
 * ★ 与 isCallWindow / isFloatWindow 的区别：讲题窗口**不是**独立进程，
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

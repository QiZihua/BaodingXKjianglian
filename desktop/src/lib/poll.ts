/* 统一轮询（5.9.0 P0）
 *
 * 背景：以前每个页面自己写
 *     useEffect(() => { void load(); const t = setInterval(() => void load(true), GAP);
 *                        return () => clearInterval(t); }, [load])
 * 于是 22 处定时器、6 种间隔、离线/静默刷新各写一遍，且 `load` 一旦不是稳定引用
 * 就会反复重订阅（清掉再建，实际节奏变成"每渲染一轮"）。
 *
 * 这里把三件事收口：
 *   ① 定时器只在挂载/参数变化时建一次，回调走 ref，不会因父组件重渲染而重置；
 *   ② `onMount` 与 `tick` 分开：首屏那次要显示 loading，轮询那次要静默（沿用现有语义）；
 *   ③ 间隔统一从 `POLL` 取，不再出现 2000/4000/5000/8000/10000/15000 各自写死。
 *
 * 不做的：不改任何页面的取数逻辑与离线降级 —— 那是各页自己的事，这里只管节奏。
 */
import { useEffect, useRef } from "react";

/** 统一节奏（毫秒）。新增页面从这里挑，不再写裸数字。 */
export const POLL = {
  /** 学生端作答/心跳：要跟手 */
  live: 2000,
  /** 结算、彩蛋这类"一次事件"的轮询 */
  event: 4000,
  /** 课堂实时态（讲评/错题/外壳首屏）：5 秒一轮，沿用 5.8 口径 */
  session: 5000,
  /** 角标、小状态 */
  badge: 8000,
  /** 教师端页面聚合：15 秒一轮（沿用 5.8 口径） */
  page: 15000,
  /** 秒级感知的配置类（设置页探活） */
  config: 10000,
} as const;

export type PollOptions = {
  /** 首屏那一次（显示 loading）。省略则直接调 tick。 */
  onMount?: () => void | Promise<unknown>;
  /** 条件轮询：false 时不建定时器（例如没上课、没选中学生） */
  enabled?: boolean;
};

/**
 * 周期执行 `tick`，可选在挂载时先执行一次 `onMount`。
 * 回调通过 ref 调用，因此传内联箭头函数也不会导致反复重建定时器。
 */
export function usePolling(
  tick: () => void | Promise<unknown>,
  gapMs: number,
  opts: PollOptions = {},
): void {
  const { onMount, enabled = true } = opts;
  const tickRef = useRef(tick);
  const mountRef = useRef(onMount);
  tickRef.current = tick;
  mountRef.current = onMount;

  useEffect(() => {
    if (!enabled) return;
    let stopped = false;
    const safe = (fn?: () => void | Promise<unknown>) => {
      if (!fn || stopped) return;
      try {
        void fn();
      } catch {
        /* 单次失败不影响后续轮询：页面自己的 catch 负责提示 */
      }
    };
    if (mountRef.current) safe(mountRef.current);
    else safe(tickRef.current);
    const id = window.setInterval(() => safe(tickRef.current), gapMs);
    return () => {
      stopped = true;
      window.clearInterval(id);
    };
  }, [enabled, gapMs]);
}
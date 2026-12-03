import { useEffect, useRef, useState } from "react";

/** 系统是否要求"减少动态效果"（Windows：辅助功能 → 视觉效果 → 动画效果 关） */
function prefersReduced(): boolean {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * 数字从当前值滚到目标值（默认 320ms，cubic-out）。
 *
 * 定稿里"数据更新 320ms"就是给分数、正确率这类数字用的：
 * 报告窗一打开就"啪"地冒出个 8/10，学生会怀疑是不是看错了；
 * 滚一下既有"分数在算"的反馈，又不会拖到让人觉得卡。
 *
 * ★ 三个细节：
 *   1. 从 **上一次显示的值** 起滚，不是每次都从 0 —— 重新评分 8→9 只滚 1 分；
 *   2. 目标不变就不重播（父组件重渲染不会让数字反复跳动）；
 *   3. 系统开了"减少动画"直接给目标值，不做任何过渡。
 */
export function useCountUp(target: number, duration = 320): number {
  const safe = Number.isFinite(target) ? target : 0;
  const [value, setValue] = useState(() => (prefersReduced() ? safe : 0));
  const fromRef = useRef(prefersReduced() ? safe : 0);
  const rafRef = useRef(0);

  useEffect(() => {
    if (prefersReduced() || duration <= 0) {
      fromRef.current = safe;
      setValue(safe);
      return;
    }
    const from = fromRef.current;
    if (from === safe) {
      setValue(safe);
      return;
    }
    const t0 = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / duration);
      /* easeOutCubic：起步快、收尾稳，跟全局缓动一个手感 */
      const e = 1 - Math.pow(1 - p, 3);
      const v = from + (safe - from) * e;
      setValue(v);
      if (p < 1) {
        rafRef.current = requestAnimationFrame(tick);
      } else {
        fromRef.current = safe;
        setValue(safe);
      }
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafRef.current);
  }, [safe, duration]);

  return value;
}

/* 学生端「彩蛋 + 本轮结算」的取数与会话（5.9.0 P1 · 从 StudentMain 搬出）
 *
 * 搬移原因：这一段是 5.8.7 / 5.8.9 出过两次问题的地方（叠窗、回弹式重播），
 * 而它原本散在 2,400 行的 StudentMain 里，与判分、宠物、题面浮窗的 state 混在一起，
 * 每次改都要横着读几百行。现在把"谁先播、排队、什么条件下才能冒出来"收在一个文件，
 * 与渲染分离。
 *
 * ★ 两条不变式（改这里时不许破）：
 *   ① 同一时刻只播一个：结算卡排队，彩蛋在播时结算不取。
 *   ② 彩蛋一收，排队中的结算立刻补播，不等下一个 4 秒轮询。
 *   ③ 渲染层再做一次互斥（`components/student/CeremonyLayer.tsx`）——
 *      ref 只在渲染提交后更新，仅靠 ref 判断会漏掉"同一批 setState"的情况。
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { petApi } from "@/lib/apiPets";
import type { TaskSettleItem } from "@/lib/apiPets";
import type { GradeReport } from "@/lib/api";
import type { EggStar } from "@/components/CelebrationOverlay";

/** 结算队列的取数节奏：教师端把结果放进轮询回包，取走即置"已播"。 */
const SETTLE_GAP = 4000;

export type Ceremony = {
  celebrate: GradeReport | null;
  eggStar: EggStar | null;
  settle: TaskSettleItem | null;
  setCelebrate: (r: GradeReport | null) => void;
  setEggStar: (s: EggStar | null) => void;
  /** 关掉彩蛋：同时清掉星徽章，并把排队中的结算补播出来 */
  closeCelebrate: () => void;
  /** 关掉结算卡：弹队列里的下一张 */
  closeSettle: () => void;
};

export function useCeremony(opts: { offline: boolean; demoEgg?: GradeReport | null }): Ceremony {
  const { offline, demoEgg = null } = opts;
  const [celebrate, setCelebrateState] = useState<GradeReport | null>(demoEgg);
  const [eggStar, setEggStarState] = useState<EggStar | null>(null);
  const [settle, setSettle] = useState<TaskSettleItem | null>(null);
  const queue = useRef<TaskSettleItem[]>([]);
  const celebratingRef = useRef<GradeReport | null>(demoEgg);

  useEffect(() => {
    celebratingRef.current = celebrate;
  }, [celebrate]);

  const setCelebrate = useCallback((r: GradeReport | null) => setCelebrateState(r), []);
  const setEggStar = useCallback((s: EggStar | null) => setEggStarState(s), []);

  const closeCelebrate = useCallback(() => {
    setCelebrateState(null);
    setEggStarState(null);
  }, []);

  const closeSettle = useCallback(() => {
    setSettle(queue.current.shift() ?? null);
  }, []);

  /* 4 秒取一次本轮结算；离线时不做无意义请求 */
  useEffect(() => {
    if (offline) return;
    let alive = true;
    const tick = async () => {
      if (!alive) return;
      try {
        const items = await petApi.taskSettle();
        if (items.length) queue.current.push(...items);
      } catch {
        return; // 内核重启 / 教师端离线：下一轮再取
      }
      setSettle((cur) => {
        if (cur) return cur;                    // 有一张在播
        if (celebratingRef.current) return cur; // 让彩蛋先说完
        return queue.current.shift() ?? null;
      });
    };
    void tick();
    const t = window.setInterval(() => void tick(), SETTLE_GAP);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [offline]);

  /* 彩蛋收起后立刻补播排队中的结算（否则要等下一轮 4 秒） */
  useEffect(() => {
    if (celebrate) return;
    setSettle((cur) => cur ?? (queue.current.shift() ?? null));
  }, [celebrate]);

  return {
    celebrate,
    eggStar,
    settle,
    setCelebrate,
    setEggStar,
    closeCelebrate,
    closeSettle,
  };
}
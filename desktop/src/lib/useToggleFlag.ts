/* 单一真源的开关（5.9.0 P0）
 *
 * 背景：这类"一个布尔开关 + 一次写入 + 乐观更新"的交互，项目里至少写过三遍
 * （分组模式、小组竞赛、宠物操作权限），每一遍都各带一个坑：
 *   · 宠物权限：状态从配置派生，15 秒轮询的快照会把刚拨过去的值压回旧值 → 视觉回弹
 *     （5.8.9 修过一次，说明这类问题会反复长出来）；
 *   · 分组模式/竞赛：本地 state 是对的，但乐观更新与失败回滚各写一遍，文案与 busy
 *     处理互不一致。
 *
 * 这里定死四条规则：
 *   ① 本地 state 是唯一真源，只在"首次读到服务端值"时采用（`seed`）；
 *   ② 外部确认的变更走 `sync`（WS/live 事件），不算乐观更新，不回滚；
 *   ③ 点击立即乐观置位，回包确认后以回包为准，失败则回滚并返回 error；
 *   ④ 写入期间 `busy` 只用于"弱反馈"（Switch 的 loading），**不要**接到 disabled ——
 *     整颗控件掉透明度会被老师看成"关回去了"（5.8.9 的实际反馈）。
 */
import { useCallback, useRef, useState } from "react";

/** 写入函数：返回布尔、`{ enabled }`、`{ on }` 或什么都不返回，都能正确收敛。 */
export type ToggleWrite = (
  next: boolean,
) => Promise<boolean | { enabled?: boolean; on?: boolean } | void>;

export type ToggleResult = { ok: boolean; error?: unknown; value?: unknown };

function acked(value: unknown): boolean | undefined {
  if (typeof value === "boolean") return value;
  if (value && typeof value === "object") {
    const v = value as { enabled?: unknown; on?: unknown };
    if (typeof v.enabled === "boolean") return v.enabled;
    if (typeof v.on === "boolean") return v.on;
  }
  return undefined;
}

export function useToggleFlag(initial: boolean, write: ToggleWrite) {
  const [on, setOn] = useState(initial);
  const [busy, setBusy] = useState(false);
  const seeded = useRef(false);
  const inFlight = useRef(false);
  const writeRef = useRef(write);
  writeRef.current = write;

  /** 首次拿到服务端值才采用；已有用户操作后不再被任何快照覆盖 */
  const seed = useCallback((value?: boolean) => {
    if (seeded.current || typeof value !== "boolean") return;
    seeded.current = true;
    setOn(value);
  }, []);

  /** 外部确认的变更（WS 事件 / 别的端操作） */
  const sync = useCallback((value: boolean) => {
    seeded.current = true;
    setOn(!!value);
  }, []);

  const toggle = useCallback(
    async (next: boolean): Promise<ToggleResult> => {
      if (inFlight.current) return { ok: false };
      inFlight.current = true;
      seeded.current = true;
      setBusy(true);
      setOn(next);
      try {
        const res = await writeRef.current(next);
        const ok = acked(res);
        if (ok !== undefined) setOn(ok);
        return { ok: true, value: res };
      } catch (error) {
        setOn(!next);
        return { ok: false, error };
      } finally {
        inFlight.current = false;
        setBusy(false);
      }
    },
    [],
  );

  return { on, busy, seed, sync, toggle, setOn };
}
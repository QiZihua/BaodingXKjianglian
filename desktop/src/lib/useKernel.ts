import { useEffect, useState } from "react";
import { api, teachApi, ApiError, type BankTree, type Health } from "@/lib/api";
import { MOCK_HEALTH, MOCK_TREE } from "@/lib/mock";

export type Kernel = {
  health: Health;
  tree: BankTree;
  /** 是否真的连上了内核（false = 用演示数据） */
  live: boolean;
  loading: boolean;
  error: string | null;
  /** 重新拉题库目录（判分后刷新成绩列要用） */
  reload: () => void;
};

/**
 * 启动时并发拉 /health 与题库目录。
 * 内核没起来时**不报错弹窗**，而是退回演示数据并在顶栏挂一条提示——
 * 设计评审、纯前端开发、内核崩溃排查，三种场景都用得上。
 *
 * @param teach true = 讲题页（教师端主窗口里的页面）：/health 与题库树
 *   都走 teachApi（带 X-KX-Purpose 头 → 内核路由到讲题数据目录）。
 *   独立讲题窗口不用传 —— 它有壳注入的 window.__XK_TEACH__，api 自己就带头。
 */
export function useKernel(teach = false): Kernel {
  const a = teach ? teachApi : api;
  const [s, setS] = useState<Omit<Kernel, "reload">>({
    health: MOCK_HEALTH,
    tree: MOCK_TREE,
    live: false,
    loading: true,
    error: null,
  });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [health, tree] = await Promise.all([a.health(), a.bankTree()]);
        if (!alive) return;
        setS({ health, tree, live: true, loading: false, error: null });
      } catch (e) {
        if (!alive) return;
        const msg = e instanceof ApiError ? e.message : "内核未连接";
        setS({ health: MOCK_HEALTH, tree: MOCK_TREE, live: false, loading: false, error: msg });
      }
    })();
    return () => {
      alive = false;
    };
  }, [tick, a]);

  return { ...s, reload: () => setTick((t) => t + 1) };
}

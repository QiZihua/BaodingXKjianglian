/* ------------------------------------------------------------------
   内核事件订阅（WebSocket）

   矩阵 E07：「兼容旧学生端（轮询），4.0 前端用 WS；两端混跑必须通」。

   ★ WS 是**加速器，不是替代**：
     · 3.x 学生端只会轮询 → 轮询必须一直在；
     · WS 会断（内核重启 / 网络抖动 / 代理掐断）→ 断了要能自动重连；
     · 重连期间界面靠轮询顶着，功能一点不受影响。
   所以这里的逻辑是「连上就用 WS，没连上就老实轮询」。

   鉴权：浏览器不能给 WebSocket 设自定义头 → token 走查询参数
   （内核的 http 中间件不处理 websocket scope，WS 端点自己校验）。
   ------------------------------------------------------------------ */

import React from "react";
import type { XK } from "./api";

export type LiveEvent = { type: string; [k: string]: unknown };

// ★ `window.__XK__` 的全局声明只有一处 —— 在 api.ts 里。
//   这里再 declare 一次会报 TS2717（同名属性必须是同一个类型）。

/**
 * 等壳把 baseUrl 注入进来（与 api.ts 的 ensureCfg 同一时序问题：
 * 页面先加载，sidecar 后启动，注入要晚 1~3 秒）。
 */
async function waitCfg(): Promise<XK | undefined> {
  const now = () => (typeof window !== "undefined" ? window.__XK__ : undefined);
  let c = now();
  if (c?.baseUrl) return c;
  for (let i = 0; i < 200; i++) {
    await new Promise((r) => setTimeout(r, 80));
    c = now();
    if (c?.baseUrl) return c;
  }
  return c;
}

/** 拼出内核的 WebSocket 地址 */
export async function liveUrl(): Promise<string | null> {
  const c = await waitCfg();
  const base = c?.baseUrl || (typeof location !== "undefined" ? location.origin : "");
  if (!base) return null;
  const token = c?.token || "";
  const url = base.replace(/^http/, "ws") + "/ws/events" +
    (token ? "?token=" + encodeURIComponent(token) : "");
  return url;
}

/**
 * 订阅内核事件。
 *
 * @param onEvent 收到一条事件（内核推的都是"有什么变了"，
 *                具体怎么刷新由调用方决定 —— 前端不去猜内核的内部结构）。
 * @returns 一个 ref，调用方可以主动断开（一般用不到）。
 */
export function useLiveEvents(onEvent: (e: LiveEvent) => void) {
  const cbRef = React.useRef(onEvent);
  cbRef.current = onEvent;

  React.useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let stopped = false;

    const connect = async () => {
      if (stopped) return;
      const url = await liveUrl();
      if (stopped || !url) {
        // 连地址都拿不到（内核没起来）：过一会儿再试
        timer = setTimeout(connect, 3000);
        return;
      }
      try {
        ws = new WebSocket(url);
      } catch {
        ws = null;
        timer = setTimeout(connect, 3000);
        return;
      }
      const sock = ws;
      sock.onmessage = (ev) => {
        try {
          const data = JSON.parse(String(ev.data));
          if (data && typeof data.type === "string") {
            cbRef.current(data as LiveEvent);
          }
        } catch {
          /* 不是 JSON 就当没看见 */
        }
      };
      sock.onclose = () => {
        if (stopped) return;
        timer = setTimeout(connect, 3000);   // 断了就重连
      };
      sock.onerror = () => {
        try {
          sock.close();                       // 交给 onclose 去重连
        } catch {
          /* ignore */
        }
      };
    };

    void connect();

    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      try {
        ws?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);
}

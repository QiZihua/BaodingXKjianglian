import { useEffect, useRef, useState } from "react";
import { api, ApiError, type CallItem } from "@/lib/api";
import { invoke } from "@/lib/tauri";

/* 「老师的消息」窗（3.x src/ui_qt/callwin.py 的 4.0 版）。

   什么时候出现：老师点名提问 / 发指导 / 回你的求助。
   ★ 必须是**独立的置顶窗口**（壳开的第三个原生窗口），不能在主界面里弹
     模态框 —— 学生这时候正在 Office 里做题，主窗口被盖住，弹在主界面里
     他根本看不见。这是 3.x 用 Qt.Tool + WindowStaysOnTopHint 的原因。

   行为与 3.x 逐条对齐：
     · ask / note（点名、指導）→ **必操作**：不能点 ✕ 关掉，只能点
       「知道了」/「我已完成」，等老师「结束呼叫」才消失；
     · reply（老师的回复）→ 可自行关闭，点「知道了」顺手关窗；
     · 回执断网时内核会先落盘，连上教师端后自动补发（界面照常显示"已回执"）。

   内容来自内核 /api/calls：窗自己轮询拿，不依赖主窗口 —— 主窗口被 Office
   盖住时这个窗照样工作。 */

const POLL_MS = 1500;

/** 页面挂载完成时自报一声（壳那边有探针，靠这个确认"渲染出来了"）。 */
function reportMounted() {
  try {
    const t = (
      window as unknown as {
        __TAURI_INTERNALS__?: {
          invoke?: (c: string, a?: unknown) => Promise<unknown>;
        };
      }
    ).__TAURI_INTERNALS__;
    if (t?.invoke) {
      void t.invoke("call_probe_result", {
        payload: JSON.stringify({
          mounted: true,
          callFlag: !!window.__XK_CALL__,
          hasBoot: !!(window.__XK__ && window.__XK__.baseUrl),
        }),
      });
    }
  } catch {
    /* 浏览器里没有壳，忽略 */
  }
}

/** 呼叫类型 → 卡片配色与标题（与 3.x callwin._KIND 一一对应） */
const KIND_META: Record<
  string,
  { title: string; fg: string; bg: string }
> = {
  ask: { title: "老师请你回答问题", fg: "#1a73e8", bg: "#e8f0fe" },
  note: { title: "老师的指导", fg: "#137333", bg: "#e6f4ea" },
  reply: { title: "老师的回复", fg: "#0b8a63", bg: "#e6f7f1" },
  close: { title: "这次呼叫已结束", fg: "#5f6368", bg: "#f1f3f4" },
  help: { title: "求助已登记", fg: "#e8710a", bg: "#fff3e0" },
};

const DEFAULT_META = { title: "老师的消息", fg: "#1a73e8", bg: "#e8f0fe" };

function fmtTime(ts: number): string {
  const d = ts ? new Date(ts * 1000) : new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default function CallWindow() {
  const [items, setItems] = useState<CallItem[]>([]);
  const [closeSeq, setCloseSeq] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  /** 回执失败时记住是哪条、点了什么，供「重试」按钮直接重发 */
  const [retry, setRetry] = useState<{ id: number; done: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  /** 是否已经从内核拿到过数据（用来区分"还没拉"和"确实没有"） */
  const [loaded, setLoaded] = useState(false);
  const seenClose = useRef<number | null>(null);

  // 页面挂载完成 → 自报一声（壳的探针靠它确认渲染成功）
  useEffect(() => {
    reportMounted();
  }, []);

  /* 轮询内核拿呼叫。1.5 秒一次 —— 内核那边每 2.5 秒才轮询一次教师端，
     这里再快也没用，反而多打内核。 */
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const r = await api.calls();
        if (!alive) return;
        setItems(r.items ?? []);
        setCloseSeq(r.closeSeq ?? 0);
        setLoaded(true);
        setErr(null);
      } catch (e) {
        if (!alive) return;
        setLoaded(true);
        setErr(
          e instanceof ApiError
            ? e.message
            : "读不到内核（可能已退出），请重新打开学生端。",
        );
      }
    };
    tick();
    const t = window.setInterval(tick, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  /* 老师「结束呼叫」→ 清空卡片并关窗（3.x 的 _clear_cards + force_close）。 */
  useEffect(() => {
    if (seenClose.current === null) {
      seenClose.current = closeSeq;
      return;
    }
    if (closeSeq !== seenClose.current) {
      seenClose.current = closeSeq;
      setItems([]);
      invoke("call_hide").catch(() => {});
    }
  }, [closeSeq]);

  /* 一条也没有了 → 自己关掉（别在桌面上留一个空窗）。
     ★ 必须等 loaded：**首次渲染时 items 还是空的**（还没从内核拿到），
       那时直接关窗就等于"窗刚开就自己关了"，老师的消息根本来不及显示。
     ★ 但"必操作"的卡片（ask/note）还没回执时不能关 —— 那是老师等着学生
       回应的地方，关了等于把老师的点名吞了。 */
  const pendingHard = items.some(
    (i) => !i.acked && (i.kind === "ask" || i.kind === "note"),
  );
  useEffect(() => {
    if (loaded && items.length === 0 && !err && !pendingHard) {
      invoke("call_hide").catch(() => {});
    }
  }, [loaded, items.length, err, pendingHard]);

  const ack = async (id: number, done: boolean) => {
    setBusy(true);
    try {
      await api.ackCall(id, done);
      setErr(null);
      setRetry(null);
      // 本地立刻标成已回执（不等下一轮轮询），界面反馈要跟手
      setItems((old) =>
        old.map((i) => (i.id === id ? { ...i, acked: true, done } : i)),
      );
      // reply（老师的回复）看完就能关 —— 3.x 就是点「知道了」顺手关窗
      const cur = items.find((i) => i.id === id);
      if (cur?.kind === "reply") {
        invoke("call_hide").catch(() => {});
      }
    } catch (e) {
      setRetry({ id, done });
      setErr(e instanceof ApiError ? e.message : "回执没发出去");
    } finally {
      setBusy(false);
    }
  };

  const close = () => {
    // 必操作卡片还在 → 不让关，给个说法
    if (pendingHard) {
      setRetry(null);
      setErr("这条是老师点名/指导，需要点「知道了」或「我已完成」之后才能关闭。");
      return;
    }
    invoke("call_hide").catch(() => {});
  };

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-white">
      {/* 标题条：可拖动区 + 关闭按钮 */}
      <div
        data-tauri-drag-region
        className="flex h-9 shrink-0 items-center gap-2 bg-brand px-3 text-[13px] font-semibold text-white"
      >
        <span data-tauri-drag-region className="truncate">
          老师的消息
        </span>
        <button
          onClick={close}
          title={pendingHard ? "必操作：需要先回复老师" : "关闭"}
          className="ml-auto flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] p-0 text-[13px] leading-none text-white/85 hover:bg-white/20"
        >
          ✕
        </button>
      </div>

      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-3 py-2">
        {items.length === 0 ? (
          <div className="text-[13px] leading-6 text-ink-faint">
            {err ?? "现在没有老师的消息。"}
          </div>
        ) : (
          <div className="flex flex-col gap-1.5">
            {items.map((it) => {
              const meta = KIND_META[it.kind] ?? DEFAULT_META;
              return (
                <div
                  key={it.id}
                  className="anim-view-in rounded-[8px] border border-line border-l-[3px] px-3 py-2.5"
                  style={{ background: meta.bg, borderLeftColor: meta.fg }}
                >
                  <div className="flex items-baseline gap-2">
                    <span
                      className="text-[13px] font-semibold"
                      style={{ color: it.acked ? "#10b981" : meta.fg }}
                    >
                      {it.acked
                        ? it.done
                          ? "已完成 ✓"
                          : "已回复老师 ✓"
                        : meta.title}
                    </span>
                    <span className="ml-auto shrink-0 text-[12px] text-ink-faint">
                      {fmtTime(it.ts)}
                    </span>
                  </div>

                  <div className="mt-1 whitespace-pre-wrap text-[13px] leading-6 text-ink">
                    {it.text || "（老师没有留言）"}
                  </div>

                  {!it.acked && (
                    <div className="mt-2 flex justify-end gap-2">
                      {/* ★ 5.1.3：老师「发指导」是一次性通知，学生看完就算完成 ——
                          「知道了」直接把 done 一起报上去，教师端卡片立刻消黄铃。
                          原来它只报"已送达"(seen)，卡片要等老师手动点「结束呼叫」才干净。 */}
                      <button
                        disabled={busy}
                        onClick={() => ack(it.id, it.kind === "note")}
                        className="rounded-[8px] border border-line bg-white/70 px-2.5 py-1 text-[12px] text-ink-sub hover:bg-white disabled:opacity-50"
                      >
                        知道了
                      </button>
                      {/* 点名提问是"必答"，才需要「我已完成」这一档 */}
                      {it.kind === "ask" && (
                        <button
                          disabled={busy}
                          onClick={() => ack(it.id, true)}
                          className="rounded-[8px] border border-line bg-white/70 px-2.5 py-1 text-[12px] text-ink-sub hover:bg-white disabled:opacity-50"
                        >
                          我已完成
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {err && items.length > 0 && (
          <div className="mt-2 flex items-center gap-2 rounded-[8px] border border-danger/20 bg-danger-soft px-3 py-2 text-[12px] leading-5 text-danger">
            <span className="min-w-0 flex-1">{err}</span>
            {retry ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => void ack(retry.id, retry.done)}
                className="shrink-0 rounded-[8px] border border-danger/40 bg-card px-2 py-0.5 text-[12px] hover:bg-danger-soft"
              >
                重试
              </button>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}

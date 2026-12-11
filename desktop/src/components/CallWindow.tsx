import { useEffect, useRef, useState } from "react";
import { api, ApiError, type CallItem } from "@/lib/api";
import { invoke, openUrl } from "@/lib/tauri";

/* 「老师的消息」窗（3.x src/ui_qt/callwin.py 的 4.0 版）。

   什么时候出现：老师点名提问 / 发指导 / 回你的求助 / 发奖励礼包。
   ★ 必须是**独立的置顶窗口**（壳开的第三个原生窗口），不能在主界面里弹
     模态框 —— 学生这时候正在 Office 里做题，主窗口被盖住，弹在主界面里
     他根本看不见。这是 3.x 用 Qt.Tool + WindowStaysOnTopHint 的原因。

   行为与 3.x 逐条对齐：
     · ask / note（点名、指導）→ **必操作**：不能点 ✕ 关掉，只能点
       「知道了」/「我已完成」，等老师「结束呼叫」才消失；
     · reply（老师的回复）→ 可自行关闭，点「知道了」顺手关窗；
     · reward（奖励礼包）→ **先到先拆**：列表里只是一张未拆封的礼包卡，
       学生点「拆开礼包」才弹出内容层，同时回执 done=true；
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

/** 呼叫类型 → 卡片配色与标题（与 3.x callwin._KIND 一一对应）
 *
 *  ★ 2026-12-11 视觉审查：原来这里是一整套 Google Material 旧色板
 *    （#1a73e8 / #137333 / #0b8a63 / #5f6368 / #e8710a / #2563eb），
 *    与 tokens.css 的语义色**完全是两套语言** —— 同为品牌蓝，这里是 #1a73e8，
 *    token 是 #3b82f6；同为成功绿，这里是 #137333，token 是 #0f8f6b。
 *    现在全部改引用 token：色值统一、深浅主题自动跟随。
 */
const C = {
  brand: "var(--color-brand-dark)",
  brandSoft: "var(--color-brand-soft)",
  ok: "var(--color-ok)",
  okSoft: "var(--color-ok-soft)",
  warn: "var(--color-warn)",
  warnSoft: "var(--color-warn-soft)",
  inkSub: "var(--color-ink-sub)",
  soft: "var(--color-card-alt)",
};

const KIND_META: Record<
  string,
  { title: string; fg: string; bg: string }
> = {
  ask: { title: "老师请你回答问题", fg: C.brand, bg: C.brandSoft },
  note: { title: "老师的指导", fg: C.ok, bg: C.okSoft },
  reply: { title: "老师的回复", fg: C.ok, bg: C.okSoft },
  close: { title: "这次呼叫已结束", fg: C.inkSub, bg: C.soft },
  help: { title: "求助已登记", fg: C.warn, bg: C.warnSoft },
  reward: { title: "老师送来一份奖励", fg: C.brand, bg: C.brandSoft },
};

const DEFAULT_META = { title: "老师的消息", fg: C.brand, bg: C.brandSoft };

/** 奖励礼包载荷：教师端把 JSON 放在 CallItem.text 里，qid 是批次号。 */
type RewardPayload = {
  kind: "url" | "text";
  title: string;
  content: string;
};

function parseReward(text: string): RewardPayload | null {
  try {
    const p = JSON.parse(text || "");
    if (!p || typeof p !== "object") return null;
    const kind = p.kind === "url" || p.kind === "text" ? p.kind : null;
    const content = String(p.content || "").trim();
    if (!kind || !content) return null;
    return {
      kind,
      title: String(p.title || "老师送来的奖励").slice(0, 120),
      content,
    };
  } catch {
    return null;
  }
}

/** 礼包图形，纯 SVG；拆开后给盒盖单独挂 .anim-gift-lid。 */
function GiftArt({ small = false }: { small?: boolean }) {
  return (
    <svg
      viewBox="0 0 64 60"
      className={small ? "h-10 w-11 shrink-0" : "h-14 w-16 shrink-0"}
      fill="none"
      aria-hidden
    >
      <g className={small ? undefined : "anim-gift-lid"}>
        <path d="M32 20C27 20 19 18 19 11a6 6 0 0 1 12 0c0 4 1 9 1 9Z" fill="#dbeafe" stroke="#3b82f6" strokeWidth="2.2" />
        <path d="M32 20c5 0 13-2 13-9a6 6 0 0 0-12 0c0 4-1 9-1 9Z" fill="#e9e0ff" stroke="#7c3aed" strokeWidth="2.2" />
      </g>
      <rect x="8" y="20" width="48" height="12" rx="3" fill="#3b82f6" />
      <rect x="12" y="30" width="40" height="24" rx="3" fill="#2563eb" />
      <path d="M29 20h6v34h-6z" fill="#fff" opacity=".9" />
    </svg>
  );
}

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
  /** 当前拆开的礼包：内容层只在学生主动点「拆开礼包」后出现 */
  const [active, setActive] = useState<{
    id: number;
    batch: string;
    payload: RewardPayload;
  } | null>(null);
  const [openError, setOpenError] = useState("");
  const [opening, setOpening] = useState(false);
  const [copied, setCopied] = useState(false);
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
      setActive(null);
      invoke("call_hide").catch(() => {});
    }
  }, [closeSeq]);

  /* 一条也没有了 → 自己关掉（别在桌面上留一个空窗）。
     ★ 必须等 loaded：**首次渲染时 items 还是空的**（还没从内核拿到），
       那时直接关窗就等于"窗刚开就自己关了"，老师的消息根本来不及显示。
     ★ 但"必操作"的卡片（ask/note/未拆的 reward）还没回执时不能关。 */
  const pendingHard = items.some(
    (i) => !i.acked && (i.kind === "ask" || i.kind === "note" || i.kind === "reward"),
  );
  useEffect(() => {
    if (loaded && items.length === 0 && !err && !pendingHard) {
      invoke("call_hide").catch(() => {});
    }
  }, [loaded, items.length, err, pendingHard]);

  const ack = async (id: number, done: boolean): Promise<boolean> => {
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
      return true;
    } catch (e) {
      setRetry({ id, done });
      setErr(e instanceof ApiError ? e.message : "回执没发出去");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const openGift = async (it: CallItem, payload: RewardPayload) => {
    setActive({ id: it.id, batch: it.qid || "", payload });
    setOpenError("");
    setCopied(false);
    /* 拆开即回执 done=true：教师端发送记录里的「已拆开」+1。
       断网也照样弹内容，回执落盘后自动补发。 */
    if (!it.done) {
      const ok = await ack(it.id, true);
      if (!ok) setOpenError("拆包回执没发出去，已记下并会自动补发；礼包内容仍可查看。");
    }
  };

  const closeGift = () => {
    setActive(null);
    setOpenError("");
    setCopied(false);
  };

  const launchUrl = async () => {
    if (!active || active.payload.kind !== "url") return;
    setOpening(true);
    setOpenError("");
    try {
      await openUrl(active.payload.content);
    } catch (e) {
      setOpenError(
        e instanceof Error
          ? `打开失败：${e.message}。请联系老师确认小游戏地址，或复制网址稍后再试。`
          : "打开失败：请联系老师确认小游戏地址。",
      );
    } finally {
      setOpening(false);
    }
  };

  const copyUrl = async () => {
    if (!active || active.payload.kind !== "url") return;
    const url = active.payload.content;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(url);
      } else {
        const ta = document.createElement("textarea");
        ta.value = url;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setOpenError("复制失败，请手动选中网址复制。");
    }
  };

  const close = () => {
    // 必操作卡片还在 → 不让关，给个说法
    if (pendingHard) {
      setRetry(null);
      setErr("这条是老师点名/指导/奖励，需要点「知道了」或「拆开礼包」之后才能关闭。");
      return;
    }
    invoke("call_hide").catch(() => {});
  };

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden bg-card">
      {/* 标题条：可拖动区 + 关闭按钮 */}
      <div
        data-tauri-drag-region
        className="flex h-9 shrink-0 items-center gap-2 bg-brand px-3 text-[13px] font-semibold text-white"
      >
        <span data-tauri-drag-region className="truncate">
          老师的消息
        </span>
        <button type="button"
          onClick={close}
          title={pendingHard ? "必操作：需要先回复老师" : "关闭"}
          className="ml-auto flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] p-0 text-[13px] leading-none text-white/85 hover:bg-card/20"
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
              /* ★ 奖励先渲染成未拆封礼包卡，不在这里直接显示内容。 */
              if (it.kind === "reward") {
                const p = parseReward(it.text);
                const opened = it.done;
                return (
                  <div
                    key={it.id}
                    className={cnGiftCard(opened)}
                  >
                    <div className="flex items-baseline gap-2">
                      <span
                        className={cnGiftTitle(opened)}
                      >
                        {opened ? "礼包已拆开" : meta.title}
                      </span>
                      <span className="ml-auto shrink-0 text-[12px] text-ink-faint">
                        {fmtTime(it.ts)}
                      </span>
                    </div>
                    {p ? (
                      <div className="mt-2 flex items-center gap-2.5 rounded-[8px] border border-line bg-card/70 px-2.5 py-2">
                        <GiftArt small />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] font-semibold text-ink">
                            {p.title}
                          </div>
                          <div className="truncate text-[12px] text-ink-sub">
                            {p.kind === "url" ? p.content : p.content.slice(0, 48)}
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void openGift(it, p)}
                          className="shrink-0 rounded-[8px] bg-brand px-2.5 py-1 text-[12px] font-medium text-white hover:bg-brand-dark disabled:opacity-50"
                        >
                          {opened ? "再次查看" : "拆开礼包"}
                        </button>
                      </div>
                    ) : (
                      <div className="mt-2 text-[12px] leading-5 text-danger">
                        这份礼包内容读不出来，请联系老师重发。
                      </div>
                    )}
                  </div>
                );
              }
              return (
                <div
                  key={it.id}
                  className="anim-view-in rounded-[8px] border border-line border-l-[3px] px-3 py-2.5"
                  style={{ background: meta.bg, borderLeftColor: meta.fg }}
                >
                  <div className="flex items-baseline gap-2">
                    <span
                      className="text-[13px] font-semibold"
                      style={{ color: it.acked ? "var(--color-ok)" : meta.fg }}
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
                      <button type="button"
                        disabled={busy}
                        onClick={() => ack(it.id, it.kind === "note")}
                        className="rounded-[8px] border border-line bg-card/70 px-2.5 py-1 text-[12px] text-ink-sub hover:bg-card disabled:opacity-50"
                      >
                        知道了
                      </button>
                      {/* 点名提问是"必答"，才需要「我已完成」这一档 */}
                      {it.kind === "ask" && (
                        <button type="button"
                          disabled={busy}
                          onClick={() => ack(it.id, true)}
                          className="rounded-[8px] border border-line bg-card/70 px-2.5 py-1 text-[12px] text-ink-sub hover:bg-card disabled:opacity-50"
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

      {/* 奖励内容层：只有学生点了「拆开礼包」才出现。
          盖在消息窗之上，不跳到主界面 —— Office 里做题时也不会互相遮挡。 */}
      {active ? (
        <div
          className="anim-fade-in absolute inset-0 z-20 flex items-center justify-center bg-black/45 p-3"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) closeGift();
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={active.payload.title}
            className="anim-pop-in thin-scroll max-h-full w-full max-w-[440px] overflow-y-auto rounded-[12px] border border-line bg-card p-4 shadow-[0_18px_48px_rgba(12,20,36,.28)]"
          >
            <div className="flex items-start gap-3">
              <GiftArt />
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-medium text-brand-dark">
                  老师送来的奖励
                </div>
                <div className="mt-0.5 text-[11px] text-ink-faint">
                  拆开后显示内容 · 批次 {active.batch || "—"}
                </div>
              </div>
              <button
                type="button"
                aria-label="关闭奖励"
                onClick={closeGift}
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] text-[13px] text-ink-faint hover:bg-card-alt"
              >
                ✕
              </button>
            </div>

            <h2 className="mt-2 text-[15px] font-semibold leading-6 text-ink">
              {active.payload.title}
            </h2>
            {active.payload.kind === "url" ? (
              <>
                <p className="mt-1 text-[12px] leading-5 text-ink-sub">
                  老师给你送来了奖励，点下面的按钮在浏览器里打开。
                </p>
                <div className="mt-2 break-all rounded-[8px] border border-line bg-card-alt px-2.5 py-2 text-[12px] text-ink-sub">
                  {active.payload.content}
                </div>
              </>
            ) : (
              <p className="mt-2 whitespace-pre-wrap text-[13px] leading-6 text-ink">
                {active.payload.content}
              </p>
            )}

            {openError ? (
              <div
                role="alert"
                className="mt-2 rounded-[8px] border border-danger/25 bg-danger-soft px-2.5 py-2 text-[12px] leading-5 text-danger"
              >
                {openError}
              </div>
            ) : null}

            <div className="mt-3 flex justify-end gap-2">
              {active.payload.kind === "url" ? (
                <button
                  type="button"
                  onClick={() => void copyUrl()}
                  className="rounded-[8px] border border-line bg-card px-2.5 py-1 text-[12px] text-ink-sub hover:bg-card-alt"
                >
                  {copied ? "已复制" : "复制网址"}
                </button>
              ) : null}
              <button
                type="button"
                disabled={opening}
                onClick={() =>
                  active.payload.kind === "url" ? void launchUrl() : closeGift()
                }
                className="rounded-[8px] bg-brand px-3 py-1 text-[12px] font-medium text-white hover:bg-brand-dark disabled:opacity-50"
              >
                {active.payload.kind === "url"
                  ? opening
                    ? "打开中…"
                    : openError
                      ? "重试"
                      : "打开小游戏"
                  : "知道了"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/* 礼包卡两种状态：未拆蓝边、已拆绿边。写成小函数避免 className 里塞三元链。 */
function cnGiftCard(opened: boolean): string {
  return [
    "anim-view-in rounded-[8px] border border-l-[3px] px-3 py-2.5",
    opened ? "border-ok/25 bg-ok-soft" : "border-brand/25 bg-brand-soft",
    opened ? "border-l-ok" : "border-l-brand",
  ].join(" ");
}
function cnGiftTitle(opened: boolean): string {
  return [
    "text-[13px] font-semibold",
    opened ? "text-ok" : "text-brand-dark",
  ].join(" ");
}

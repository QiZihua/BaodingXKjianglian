/* 屏幕正中的「通知窗」（5.8.0）
 *
 * 壳开的第四个原生窗口：置顶、无边框、屏幕正中、不进任务栏。
 * 一次只处理一条消息 —— 学生做 Office 题时也没法忽略：
 *   · ask / note / reply / 文字奖励 → 居中模态，点「确认」才消失；
 *   · 网址奖励 → 点「打开网址」才消失（复制网址不算，必须真的去打开）；
 *   · 钱包奖励（积分/宠物/宠物蛋/碎片）→ 居中 Toast，10 秒后自动消失。
 *
 * ★ 每条消息在"展示完成"时统一回执 done=true：
 *   教师端学生卡片的黄铃随之消失（call_states 只认 pending/seen）。
 *   回执发不出去时内核先落盘、连上后补发；界面照常放行，绝不再出现
 *   5.7.0 那种"礼包读不出来 + 不能关窗"的死循环。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type CallItem } from "@/lib/api";
import { invoke, openUrl } from "@/lib/tauri";

const POLL_MS = 1500;
const TOAST_MS = 10000;

/** 奖励载荷（教师端写在 CallItem.text 里的 JSON） */
type RewardPayload = {
  kind: string;
  title: string;
  content: string;
  amount?: number;
  petName?: string;
};

type Notice =
  | { type: "confirm"; call: CallItem; title: string; body: string }
  | { type: "url"; call: CallItem; title: string; url: string; body: string }
  | { type: "toast"; call: CallItem; title: string; body: string };

const WALLET_KINDS: Record<string, string> = {
  points: "星 / 积分",
  pet: "宠物",
  petEgg: "宠物蛋",
  shard: "碎片",
};

function parseReward(text: string): RewardPayload | null {
  try {
    const p = JSON.parse(text || "");
    if (!p || typeof p !== "object") return null;
    const kind = String(p.kind || "");
    if (!kind) return null;
    return {
      kind,
      title: String(p.title || "老师送来的奖励").slice(0, 120),
      content: String(p.content || "").trim(),
      amount: p.amount === undefined ? undefined : Number(p.amount),
      petName: String(p.petName || "").slice(0, 60),
    };
  } catch {
    return null;
  }
}

function walletBody(p: RewardPayload): string {
  const label = WALLET_KINDS[p.kind] || p.kind;
  const n = p.amount && Number.isFinite(p.amount) ? p.amount : 1;
  const note = p.content && p.kind !== "pet" ? `（${p.content}）` : "";
  // 宠物用服务端下发的 petName（来自宠物图鉴），不是内部 id
  if (p.kind === "pet") {
    return `收到 宠物：${p.petName || p.content || "一只新伙伴"}${note}`;
  }
  return `收到 ${label} × ${n}${note}`;
}

/** 把一条呼叫翻译成通知；返回 null 表示这条不该弹（已处理 / 不认识 / 坏数据） */
function toNotice(it: CallItem): Notice | null {
  if (it.acked) return null;
  if (it.kind === "reward") {
    const p = parseReward(it.text);
    if (!p) {
      // ★ 5.8.0：坏数据也要给学生一个出口 —— 当文字通知显示原文/提示，
      //   点确认即回执，不再出现"读不出来 + 关不掉"的死循环。
      return {
        type: "confirm",
        call: it,
        title: "老师送来一份奖励",
        body: "这份礼包暂时读不出内容，点确认告诉老师你已收到。",
      };
    }
    if (p.kind === "url") {
      return p.content
        ? { type: "url", call: it, title: p.title, url: p.content, body: p.title }
        : null;
    }
    if (WALLET_KINDS[p.kind]) {
      return { type: "toast", call: it, title: p.title, body: walletBody(p) };
    }
    return { type: "confirm", call: it, title: p.title, body: p.content || "老师送来一份奖励" };
  }
  const titles: Record<string, string> = {
    ask: "老师请你回答问题",
    note: "老师的指导",
    reply: "老师的回复",
    help: "求助已登记",
  };
  return {
    type: "confirm",
    call: it,
    title: titles[it.kind] || "老师的消息",
    body: it.text || "（老师没有留言）",
  };
}

function fmtTime(ts: number): string {
  const d = ts ? new Date(ts * 1000) : new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default function NoticeWindow() {
  const [items, setItems] = useState<CallItem[]>([]);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [copyOk, setCopyOk] = useState(false);
  const [countdown, setCountdown] = useState(10);
  /** 已经"展示完成并回执"的 id：防止轮询再次弹同一条 */
  const handled = useRef<Set<number>>(new Set());
  /** 当前 toast 正在计时，别被轮询打断 */
  const toastCall = useRef<number | null>(null);
  /** 已经发起收尾的消息 id：防止倒计时 effect 与按钮重复回执 */
  const finishing = useRef<Set<number>>(new Set());

  // 页面挂载完成 → 自报一声（壳的探针靠它确认渲染成功）
  useEffect(() => {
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
          payload: JSON.stringify({ mounted: true, notice: true }),
        });
      }
    } catch {
      /* 浏览器里没有壳，忽略 */
    }
  }, []);

  /* 轮询内核：没有正在展示的通知时，取第一条未处理项 */
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const r = await api.calls();
        if (!alive) return;
        setItems(r.items ?? []);
        setErr("");
      } catch (e) {
        if (!alive) return;
        setErr(e instanceof ApiError ? e.message : "读不到内核，请稍候。");
      }
    };
    void tick();
    const t = window.setInterval(() => void tick(), POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  /* items 变化 → 选下一条要展示的。已展示完的不再回来。 */
  useEffect(() => {
    if (notice || toastCall.current !== null) return;
    const next = items.find((i) => !i.acked && !handled.current.has(i.id));
    if (!next) return;
    const n = toNotice(next);
    if (!n) {
      handled.current.add(next.id);
      return;
    }
    handled.current.add(next.id);
    setNotice(n);
    setErr("");
    setCopyOk(false);
    if (n.type === "toast") {
      toastCall.current = next.id;
      setCountdown(10);
    }
  }, [items, notice]);

  /* 老师「结束呼叫」→ 清掉当前展示并关窗 */
  const closeAll = useCallback(() => {
    setNotice(null);
    toastCall.current = null;
    void invoke("notice_hide").catch(() => {});
  }, []);

  /* 展示完成 → 统一回执 done=true，再关窗 */
  const finish = useCallback(
    async (it: CallItem) => {
      if (finishing.current.has(it.id)) return;
      finishing.current.add(it.id);
      setBusy(true);
      try {
        await api.ackCall(it.id, true);
        setErr("");
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "回执没发出去，会自动补发。");
      } finally {
        setBusy(false);
      }
      closeAll();
    },
    [closeAll],
  );

  /* 钱包 Toast：10 秒倒计时到点自动回执 */
  useEffect(() => {
    if (notice?.type !== "toast") return;
    const t = window.setInterval(() => {
      setCountdown((c) => Math.max(0, c - 1));
    }, 1000);
    return () => window.clearInterval(t);
  }, [notice?.type, notice?.call.id]);

  useEffect(() => {
    if (notice?.type === "toast" && countdown === 0) {
      const it = notice.call;
      setNotice(null);
      toastCall.current = null;
      void finish(it);
    }
  }, [countdown, notice, finish]);

  const openLink = async () => {
    if (notice?.type !== "url") return;
    try {
      await openUrl(notice.url);
      await finish(notice.call);
    } catch (e) {
      setErr(
        e instanceof Error
          ? `打开失败：${e.message}。可复制网址稍后再试。`
          : "打开失败，请复制网址稍后再试。",
      );
    }
  };

  const copyLink = async () => {
    if (notice?.type !== "url") return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(notice.url);
      } else {
        const ta = document.createElement("textarea");
        ta.value = notice.url;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      setCopyOk(true);
      window.setTimeout(() => setCopyOk(false), 2000);
    } catch {
      setErr("复制失败，请手动选中网址复制。");
    }
  };

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden rounded-[12px] border border-line bg-card">
      {/* 标题条：可拖动区，不提供 ✕ —— 必须走确认 / 打开链接 / 10 秒 Toast */}
      <div
        data-tauri-drag-region
        className="flex h-9 shrink-0 items-center gap-2 bg-brand px-3 text-[13px] font-semibold text-white"
      >
        <span data-tauri-drag-region className="truncate">老师的消息</span>
        <span className="ml-auto text-[11px] font-normal text-white/75">
          {notice ? fmtTime(notice.call.ts) : ""}
        </span>
      </div>

      <div className="flex min-h-0 flex-1 items-center justify-center p-5">
        {!notice ? (
          <div className="text-[13px] text-ink-faint">现在没有老师的消息。</div>
        ) : notice.type === "toast" ? (
          <div
            role="status"
            aria-live="polite"
            className="anim-pop-in flex w-full max-w-[460px] items-start gap-3 rounded-[12px] border border-brand/25 bg-brand-soft px-4 py-3.5"
          >
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand text-[15px] font-semibold text-white">✓</span>
            <div className="min-w-0 flex-1">
              <div className="text-[15px] font-semibold text-brand-dark">{notice.title}</div>
              <div className="mt-1 text-[13px] leading-6 text-ink">{notice.body}</div>
              <div className="mt-2 h-1 overflow-hidden rounded-full bg-card/60">
                <div
                  className="h-full rounded-full bg-brand transition-[width] duration-1000 ease-linear"
                  style={{ width: `${(countdown / 10) * 100}%` }}
                />
              </div>
            </div>
            <span className="tnum shrink-0 text-[12px] text-ink-faint">{countdown}s</span>
          </div>
        ) : (
          <div className="anim-pop-in w-full max-w-[470px]">
            <div className="text-[15px] font-semibold leading-6 text-ink">{notice.title}</div>
            <div className="mt-2 max-h-[150px] overflow-y-auto whitespace-pre-wrap text-[13px] leading-6 text-ink-sub">
              {notice.body}
            </div>
            {notice.type === "url" ? (
              <div className="mt-2 break-all rounded-[8px] border border-line bg-card-alt px-2.5 py-2 text-[12px] text-ink-sub">
                {notice.url}
              </div>
            ) : null}
            {err ? (
              <div role="alert" className="mt-2 rounded-[8px] border border-danger/25 bg-danger-soft px-2.5 py-2 text-[12px] text-danger">
                {err}
              </div>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              {notice.type === "url" ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void copyLink()}
                  className="rounded-[8px] border border-line bg-card px-3 py-1.5 text-[12px] text-ink-sub hover:bg-card-alt disabled:opacity-50"
                >
                  {copyOk ? "已复制" : "复制网址"}
                </button>
              ) : null}
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  notice.type === "url"
                    ? void openLink()
                    : void finish(notice.call)
                }
                className="rounded-[8px] bg-brand px-4 py-1.5 text-[12px] font-medium text-white hover:bg-brand-dark disabled:opacity-50"
              >
                {busy
                  ? "处理中…"
                  : notice.type === "url"
                    ? "打开网址"
                    : "确认"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/* 学生端宠物操作 Toast（5.3.6）：面板内右上角，最多 3 条，悬停暂停。 */
import { useCallback, useEffect, useRef, useState } from "react";

export type PetToastTone = "ok" | "info" | "warn" | "danger";
export type PetToastItem = {
  id: number;
  message: string;
  detail?: string;
  tone: PetToastTone;
  duration: number;
};

const MARKS: Record<PetToastTone, string> = {
  ok: "✓", info: "i", warn: "!", danger: "×",
};

export function usePetToasts() {
  const [items, setItems] = useState<PetToastItem[]>([]);
  const seq = useRef(0);

  const push = useCallback((o: {
    message: string; detail?: string; tone?: PetToastTone; duration?: number;
  }) => {
    const tone = o.tone || "info";
    /* 5.8.9：轻反馈统一时长档（与全局 Toast 同口径） */
    const duration = o.duration ?? (
      tone === "ok" ? 2400 : tone === "info" ? 3000 : tone === "warn" ? 4000 : 5000
    );
    seq.current += 1;
    const item: PetToastItem = {
      id: seq.current, message: o.message, detail: o.detail, tone, duration,
    };
    setItems((list) => [...list.slice(-2), item]);
  }, []);

  const remove = useCallback((id: number) => {
    setItems((list) => list.filter((x) => x.id !== id));
  }, []);

  return { items, push, remove };
}

export default function PetToastStack({
  items, onRemove,
}: {
  items: PetToastItem[];
  onRemove: (id: number) => void;
}) {
  if (!items.length) return null;
  return (
    <div className="pet2-toast-stack" role="region" aria-label="宠物操作反馈">
      {items.map((t) => (
        <PetToast key={t.id} item={t} onRemove={() => onRemove(t.id)} />
      ))}
    </div>
  );
}

function PetToast({ item, onRemove }: { item: PetToastItem; onRemove: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const left = useRef(item.duration);
  const started = useRef(0);
  const timer = useRef<number | null>(null);
  const paused = useRef(false);

  const clear = useCallback(() => {
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = null;
  }, []);

  const close = useCallback(() => {
    clear();
    setLeaving(true);
    window.setTimeout(onRemove, 140);
  }, [clear, onRemove]);

  const start = useCallback(() => {
    if (paused.current || left.current <= 0) return;
    started.current = Date.now();
    timer.current = window.setTimeout(close, left.current);
  }, [close]);

  const pause = useCallback(() => {
    if (timer.current) {
      clear();
      left.current = Math.max(0, left.current - (Date.now() - started.current));
    }
    paused.current = true;
  }, [clear]);

  const resume = useCallback(() => {
    paused.current = false;
    start();
  }, [start]);

  useEffect(() => {
    start();
    return clear;
  }, [start, clear]);

  return (
    <div
      className={`pet2-toast ${item.tone} ${leaving ? "leaving" : ""}`}
      role={item.tone === "danger" ? "alert" : "status"}
      aria-live={item.tone === "danger" ? "assertive" : "polite"}
      tabIndex={0}
      onMouseEnter={pause}
      onMouseLeave={resume}
      onFocus={pause}
      onBlur={resume}
    >
      <span className="mark" aria-hidden>{MARKS[item.tone]}</span>
      <span className="copy">
        <b>{item.message}</b>
        {item.detail ? <small>{item.detail}</small> : null}
      </span>
      <button type="button" className="close" aria-label="关闭提示" onClick={close}>×</button>
      <span className="bar" aria-hidden style={{ animationDuration: `${item.duration}ms` }} />
    </div>
  );
}

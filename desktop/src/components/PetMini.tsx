/* 学生端宠物常驻入口：展示佩戴宠物 / 鼓励语，并播放全班 10 秒祝贺。
 * 5.8.4：权限简化为一个开关。点入口时**实时取一次**教师端状态（不等 8 秒轮询），
 * 若已关闭 → 弹 toast「功能未解禁，请在老师指导下使用」，不打开宠物面板。
 * 教师机离线时按本地缓存判定；两者都没有 access 字段（老内核）则照常放行。 */
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/kit";
import { petApi, type PetCelebration, type PetState } from "@/lib/apiPets";

type Props = { enabled: boolean; onOpen: () => void };

const LOCK_TEXT = "功能未解禁，请在老师指导下使用";

export default function PetMini({ enabled, onOpen }: Props) {
  const [state, setState] = useState<PetState | null>(null);
  const [toast, setToast] = useState<PetCelebration | null>(null);
  const [lockToast, setLockToast] = useState(false);
  const [checking, setChecking] = useState(false);
  const seen = useRef(0);
  const timer = useRef<number | null>(null);
  const lockTimer = useRef<number | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    const load = async () => {
      try {
        const s = await petApi.state();
        if (!alive) return;
        setState(s);
        const news = (s.celebrations || []).filter((c) => c.id > seen.current);
        if (news.length) {
          seen.current = Math.max(seen.current, ...news.map((c) => c.id));
          setToast(news[news.length - 1]);
          if (timer.current) window.clearTimeout(timer.current);
          timer.current = window.setTimeout(() => setToast(null), 10000);
        }
      } catch {
        /* 教师机没连上时保留上一次显示，不打扰做题 */
      }
    };
    void load();
    const id = window.setInterval(() => void load(), 8000);
    return () => {
      alive = false;
      window.clearInterval(id);
      if (timer.current) window.clearTimeout(timer.current);
      if (lockTimer.current) window.clearTimeout(lockTimer.current);
    };
  }, [enabled]);

  /** 点入口：实时核对权限。关闭 → toast 且不进页面；老内核无 access → 放行。 */
  const tryOpen = async () => {
    if (checking) return;
    setChecking(true);
    let locked = state?.access?.locked ?? false;
    try {
      const fresh = await petApi.state();
      if (typeof fresh?.access?.locked === "boolean") {
        locked = fresh.access.locked;
        setState(fresh);
      }
    } catch {
      /* 教师机离线：用本地缓存判定，不再等待 */
    } finally {
      setChecking(false);
    }
    if (locked) {
      setLockToast(true);
      if (lockTimer.current) window.clearTimeout(lockTimer.current);
      lockTimer.current = window.setTimeout(() => setLockToast(false), 3200);
      return;
    }
    onOpen();
  };

  if (!enabled) return null;
  const w = state?.wallet;
  const equipped = (state?.owned || []).find((p) => p.petId === w?.equippedPetId);

  return (
    <>
      <button type="button" onClick={() => void tryOpen()} title="打开我的宠物：抽卡 / 养成 / 成长日记"
        className="shrink-0">
        <Badge tone={equipped ? "ok" : "warn"} className="cursor-pointer">
          {equipped ? (
            <span className="flex items-center gap-1">
              <img src={`/pets/${equipped.petId}.png`} alt="" className="h-4 w-4 object-contain" />
              {equipped.name} Lv.{equipped.level}
            </span>
          ) : "领养宠物"}
        </Badge>
      </button>

      {/* 未解禁提示：与祝贺 toast 同款位置，避免被宠物面板盖住 */}
      {lockToast ? (
        <div role="status" className="anim-pop-in absolute right-5 top-16 z-[var(--z-inline)] flex max-w-[420px] items-center gap-2 rounded-[10px] border border-warn bg-warn-soft px-3 py-2 text-[12px] text-warn shadow-[0_8px_30px_rgba(0,0,0,.18)]">
          <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full border border-warn text-[11px] font-bold leading-none">!</span>
          <span className="min-w-0">{LOCK_TEXT}</span>
          <button type="button" aria-label="关闭提示" onClick={() => setLockToast(false)}
            className="ml-auto shrink-0 px-1 text-ink-sub hover:text-ink">✕</button>
        </div>
      ) : null}

      {toast ? (
        <div className="anim-pop-in absolute right-5 top-16 z-[var(--z-inline)] flex max-w-[420px] items-center gap-3 rounded-[10px] border border-warn bg-warn-soft px-3 py-2 shadow-[0_8px_30px_rgba(0,0,0,.18)]">
          <img src={`/pets/${toast.petId}.png`} alt="" className="h-10 w-10 object-contain" />
          <div className="min-w-0 text-[12px] leading-5">
            <div className="font-medium">{toast.text}</div>
            <div className="text-ink-sub">
              {toast.seatNo ? String(toast.seatNo).padStart(2, "0") + " 号机 " : ""}{toast.student}
              同学 · 全班祝贺
            </div>
          </div>
          <button type="button" onClick={() => void tryOpen()} title="打开成长日记"
            className="ml-auto shrink-0 rounded-[8px] border border-warn bg-card px-2 py-1 text-[11px] text-ink-sub hover:text-ink">
            成长日记
          </button>
        </div>
      ) : null}
    </>
  );
}

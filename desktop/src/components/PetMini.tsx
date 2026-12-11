/* 学生端宠物常驻入口：展示佩戴宠物 / 鼓励语，并播放全班 10 秒祝贺。 */
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/kit";
import { petApi, type PetCelebration, type PetState } from "@/lib/apiPets";

type Props = { enabled: boolean; onOpen: () => void };

export default function PetMini({ enabled, onOpen }: Props) {
  const [state, setState] = useState<PetState | null>(null);
  const [toast, setToast] = useState<PetCelebration | null>(null);
  const seen = useRef(0);
  const timer = useRef<number | null>(null);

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
    return () => { alive = false; window.clearInterval(id); if (timer.current) window.clearTimeout(timer.current); };
  }, [enabled]);

  if (!enabled) return null;
  const w = state?.wallet;
  const equipped = (state?.owned || []).find((p) => p.petId === w?.equippedPetId);

  return (
    <>
      <button type="button" onClick={onOpen} title="打开我的宠物：抽卡 / 养成 / 成长日记"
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
      {toast ? (
        <div className="anim-pop-in absolute right-5 top-16 z-40 flex max-w-[420px] items-center gap-3 rounded-[12px] border border-warn bg-warn-soft px-3 py-2 shadow-[0_8px_30px_rgba(0,0,0,.18)]">
          <img src={`/pets/${toast.petId}.png`} alt="" className="h-10 w-10 object-contain" />
          <div className="min-w-0 text-[12px] leading-5">
            <div className="font-medium">{toast.text}</div>
            <div className="text-ink-sub">
              {toast.seatNo ? String(toast.seatNo).padStart(2, "0") + " 号机 " : ""}{toast.student}
              同学 · 全班祝贺
            </div>
          </div>
          <button type="button" onClick={onOpen} title="打开成长日记"
            className="ml-auto shrink-0 rounded-[8px] border border-warn bg-card px-2 py-1 text-[11px] text-ink-sub hover:text-ink">
            成长日记
          </button>
        </div>
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------
   本轮任务结算弹窗（★ 5.8.7）

   背景：课堂任务改成"完成即结算 / 截止按比例结算"之后，学生端宠物面板里的
   「任务」页被删掉了 —— 学生不再需要查看进度、更不用点"领取"。结算结果
   改由这个弹窗播报，两种形态：

   · 全对完成 → 恭喜，拿满本轮总星数；
   · 没全对（含限时到点）→ 鼓励语 + 按 floor(S×全对题数/T) 结算到的星。

   星已经直接进钱包（教师端在结算那一刻入账），这里只是"告知"，
   所以文案写"已存入"，不写"领取"。
   ------------------------------------------------------------------ */
import { useEffect } from "react";
import type { TaskSettleItem } from "@/lib/apiPets";

/** 结算播报停留时长：比单题彩蛋长，因为要看两行数字 + 鼓励语 */
const HOLD_MS = 7000;

export default function TaskSettleOverlay({
  item,
  onClose,
}: {
  item: TaskSettleItem | null;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!item) return;
    const t = window.setTimeout(onClose, HOLD_MS);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(t);
      window.removeEventListener("keydown", onKey);
    };
  }, [item, onClose]);

  if (!item) return null;

  const allDone = !!item.allDone;
  const pct = item.total > 0 ? Math.round((item.done / item.total) * 100) : 0;

  return (
    <div
      role="status"
      aria-live="polite"
      onClick={onClose}
      className="anim-fade-in fixed inset-0 z-[59] flex cursor-pointer items-center justify-center"
      style={{ background: "rgba(27,34,51,.34)" }}
    >
      <div
        className={`anim-egg-pop w-[520px] overflow-hidden rounded-[14px] border px-7 py-6 text-center ${
          allDone ? "border-[#ffd98a]/60" : "border-line"
        }`}
        style={{
          background: allDone
            ? "radial-gradient(circle at 18% 8%, rgba(255,217,138,.30), transparent 55%),"
              + "linear-gradient(140deg, #fffdf6, #fff4dc 60%, #ffeccd)"
            : "linear-gradient(140deg, #ffffff, #f6f8fd 60%, #eef3ff)",
          boxShadow: "0 18px 48px rgba(20,32,60,.22)",
        }}
      >
        {/* 顶部徽标：完成=金冠，未完成=进度环 */}
        <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-full bg-white/70 shadow-sm">
          {allDone ? (
            <span className="text-[30px] leading-none">🏆</span>
          ) : (
            <span className="tnum text-[16px] font-bold text-brand">
              {item.done}/{item.total}
            </span>
          )}
        </div>

        <div className="mt-3 text-[22px] font-bold text-ink">
          {allDone ? "本轮任务全部完成！" : "本轮任务已结算"}
        </div>

        <div className="mt-1.5 text-[13px] text-ink-sub">
          {allDone
            ? `全对 ${item.total}/${item.total} 题，本轮奖励全部拿下`
            : `全对 ${item.done}/${item.total} 题（${pct}%），按完成比例结算`}
        </div>

        <div className="mt-4 inline-flex items-center gap-2 rounded-full border border-[#e8b74a]/40 bg-[#fff6e2] px-5 py-2">
          <span className="text-[18px] text-[#e8a33a]">★</span>
          <span className="tnum text-[22px] font-bold text-[#b87513]">
            +{item.stars}
          </span>
          <span className="text-[12px] text-[#b87513]/80">已存入你的星</span>
        </div>

        <div className="mt-3 text-[12px] text-ink-sub">
          {allDone
            ? "奖励已直接到账，打开宠物面板就能用（抽奖 / 养成 / 商店）。"
            : item.stars > 0
              ? "没赶上全对也不要紧，星已经到账；下一轮再冲满，可以拿满额。"
              : "下一轮把题做全对，就能拿到本轮的全部奖励。"}
        </div>

        <div className="mt-4 text-[11px] text-ink-faint">
          点击任意处或按 ESC 关闭 · 7 秒后自动收起
        </div>
      </div>
    </div>
  );
}
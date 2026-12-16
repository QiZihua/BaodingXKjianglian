/* ------------------------------------------------------------------
   本轮任务结算弹窗（★ 5.8.7 → 5.8.8 视觉对齐彩蛋层）

   背景：课堂任务改成"完成即结算 / 截止按比例结算"之后，学生端宠物面板里的
   「任务」页被删掉了 —— 学生不再需要查看进度、更不用点"领取"。结算结果
   改由这个弹窗播报，两种形态：

   · 全对完成 → 恭喜，拿满本轮总星数；
   · 没全对（含限时到点）→ 鼓励语 + 按 floor(S×全对题数/T) 结算到的星。

   ★ 5.8.9：按 reason 分说法（deadline 显示「本轮时间到」，不再和"你自己
   做完"共用一套文案）；0 星时胶囊改中性「本轮未产生星」，不再显示
   "+0 已存入钱包"。

   ★ 5.8.8：5.8.7 这张卡是米白底 + 🏆，跟彩蛋层深蓝卡放在一起像两个产品
   （用户原话"好突兀"）。现在改成与彩蛋层同一族：同深蓝渐变、同圆角、
   同金色强调、同弹入动效，只把"成绩"换成"进度环 + 已存入星"。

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
  /* ★ 5.8.9：按 reason 分说法。"时间到"和"你自己做完"是两种体验，
     后端一直有传 reason（complete / deadline / endclass / manual），
     以前前端没用，学生看不出是被截止结算的。 */
  const isDeadline = item.reason === "deadline";
  const isEndClass = item.reason === "endclass";
  const title = allDone
    ? "本轮任务全部完成"
    : isDeadline ? "本轮时间到" : isEndClass ? "本轮任务结束" : "本轮任务已结算";
  const sub = allDone
    ? `全对 ${item.total}/${item.total} 题，本轮奖励全部拿下`
    : isDeadline
      ? `时间到前全对 ${item.done}/${item.total} 题（${pct}%），按完成比例结算`
      : `全对 ${item.done}/${item.total} 题（${pct}%），按完成比例结算`;
  const noStar = item.stars <= 0;
  /* 进度环：完成态满环全亮；未完态按比例描边 */
  const R = 34;
  const C = 2 * Math.PI * R;
  const dash = allDone ? C : Math.max(0, Math.min(1, item.total ? item.done / item.total : 0)) * C;

  return (
    <div
      role="status"
      aria-live="polite"
      onClick={onClose}
      className="anim-fade-in fixed inset-0 z-[59] flex cursor-pointer items-center justify-center"
      style={{ background: "rgba(27,34,51,.28)" }}
    >
      <div
        className="anim-settle-pop w-[520px] overflow-hidden rounded-[14px] px-7 py-6 text-center text-white"
        style={{
          background:
            "radial-gradient(circle at 18% 8%, rgba(120,160,255,.28), transparent 50%),"
            + "linear-gradient(140deg, #1a2947, #2f4a8c 58%, #1d2f55)",
          boxShadow:
            "0 22px 60px rgba(20,32,60,.42), 0 0 0 1px rgba(255,255,255,.12)",
        }}
      >
        {/* 进度环：完成 = 金冠居中；未完 = 环按比例点亮 + k/T */}
        <div className="anim-egg-breathe relative mx-auto flex h-[88px] w-[88px] items-center justify-center">
          <svg width="88" height="88" viewBox="0 0 88 88" aria-hidden="true" className="anim-egg-ring">
            <circle cx="44" cy="44" r={R} fill="none" stroke="rgba(255,255,255,.22)" strokeWidth="4" />
            <circle
              cx="44" cy="44" r={R} fill="none"
              stroke={allDone ? "#ffd98a" : "#9fc3ff"}
              strokeWidth="4" strokeLinecap="round"
              strokeDasharray={`${dash} ${C}`}
              transform="rotate(-90 44 44)"
            />
          </svg>
          <div className="pointer-events-none absolute">
            {allDone ? (
              <span className="text-[26px] leading-none">🏆</span>
            ) : (
              <span className="tnum text-[15px] font-bold text-[#e8eefb]">
                {item.done}/{item.total}
              </span>
            )}
          </div>
        </div>

        <div className="anim-egg-rise mt-2.5 text-[26px] font-bold tracking-[2px]" style={{ animationDelay: "160ms" }}>
          {title}
        </div>

        <div className="anim-egg-rise mt-1.5 text-[16px] text-[#dbe7ff]" style={{ animationDelay: "300ms" }}>
          {sub}
        </div>

        {/* ★ 5.8.9：0 星不再显示"+0 已存入钱包"（像出错），改成中性说明 */}
        {noStar ? (
          <div
            className="anim-egg-rise mt-4 inline-flex items-center gap-2 rounded-full border border-white/25 bg-white/10 px-5 py-1.5"
            style={{ animationDelay: "440ms" }}
          >
            <span className="text-[14px] text-[#dbe7ff]">本轮未产生星</span>
          </div>
        ) : (
          <div
            className="anim-egg-rise mt-4 inline-flex items-center gap-2 rounded-full border border-[#ffd98a]/45 bg-[#ffd98a]/15 px-5 py-1.5"
            style={{ animationDelay: "440ms" }}
          >
            <span className="text-[17px] leading-none text-[#ffd98a]">★</span>
            <span className="tnum text-[21px] font-bold text-[#ffe9b8]">+{item.stars}</span>
            <span className="text-[12px] text-[#ffe9b8]/80">已存入钱包</span>
          </div>
        )}

        <div className="anim-egg-rise mt-3 text-[13px] leading-5 text-[#cfe0ff]" style={{ animationDelay: "560ms" }}>
          {allDone
            ? "星已经到账，打开宠物面板就能用（抽奖 / 培养 / 商店）。"
            : noStar
              ? (isDeadline
                ? "本轮时间已到，没有全对的题。下一轮全对一题就有星。"
                : "这轮还没有全对的题。下一轮全对一题就有星。")
              : isDeadline
                ? `星已经到账。本轮时间已到，没做完的题不再计入，下一轮可以再冲满额。`
                : "没赶上全对也不要紧，星已经到账；下一轮再冲满，可以拿满额。"}
        </div>

        <div className="mt-4 text-[11px] text-white/45">
          点击任意处或按 ESC 关闭 · 7 秒后自动收起
        </div>
      </div>
    </div>
  );
}
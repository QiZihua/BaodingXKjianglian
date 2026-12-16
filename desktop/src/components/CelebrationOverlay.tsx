/* ------------------------------------------------------------------
   彩蛋庆祝层 · 仪式反馈层同族（5.8.9 统一：560 宽 · r14 · 同渐变/金色/关键帧）

   相对第一版全屏深蓝层的三点变化：
   · 不再全屏深色遮挡：由 .scrim-soft（轻压暗 token）压住背景，主界面仍可见；
     中央浮一张 560×380 的深蓝渐变卡片。
   · 主视觉放大：圆环 96px、标题 34px、金句 19px、分数 15px。
   · 动效 7 段（见 tokens.css 的 xk-egg-* / xk-ceremony-* 关键帧）：
     卡片弹入 → 圆环描边 → 对勾落定 → 标题上浮 → 金句淡入
     → 分数浮现 + 数字滚动 → 全程光点飘落 / 光晕呼吸 → 3.8s 收起。

   仍然：不抢 Office 焦点、点击任意处 / ESC 可跳过、不盖住老师的必操作
   呼叫窗（那是独立置顶原生窗口）、prefers-reduced-motion 下自动落静态终帧。
   ------------------------------------------------------------------ */
import { useEffect, useState } from "react";
import type { GradeReport } from "@/lib/api";
import { useCountUp } from "@/lib/useCountUp";

const SPARKS = [
  { left: "10%", delay: "0.05s", size: 6 },
  { left: "24%", delay: "0.85s", size: 4 },
  { left: "38%", delay: "0.35s", size: 5 },
  { left: "55%", delay: "1.25s", size: 4 },
  { left: "69%", delay: "0.55s", size: 7 },
  { left: "82%", delay: "1.55s", size: 5 },
  { left: "92%", delay: "0.20s", size: 4 },
  { left: "46%", delay: "1.85s", size: 3 },
];

export type EggStar = {
  /** pending=已判分、等教师端入账；paid=已到账；wait=还没连上教师端 */
  state: "pending" | "paid" | "wait";
  delta: number;
  total: number;
};

export default function CelebrationOverlay({
  report,
  onClose,
  points = 0,
  persist = false,
  star = null,
}: {
  report: GradeReport | null;
  onClose: () => void;
  /** 本堂积分（学生端状态栏同一份数据） */
  points?: number;
  /** 评审钩子 ?egg=mock 时常驻、不自动收起，方便走查与截图 */
  persist?: boolean;
  /**
   * ★ 5.8.7 本题彩蛋星（只有满分且用时 ≤120 秒才有）。
   *   判分在本机、入账在教师端，中间是异步的，所以必须分三态显示，
   *   不能一判完就写「+1」—— 那正是以前"彩蛋弹了但星没到"的根源。
   */
  star?: EggStar | null;
}) {
  const [leaving, setLeaving] = useState(false);
  /* 分数行 540ms 才浮现，数字滚动也延后到那一刻才开始 */
  const [scoreTarget, setScoreTarget] = useState(0);
  const counted = useCountUp(scoreTarget);
  /* ★ 5.8.9：评审预览（?egg=mock / 设计稿截图）直接显示终值。
     useCountUp 靠 rAF 走时间轴，无头截图与静帧模式下永远停在 0，
     会把"0 / 10 分"画进设计稿里。真实课堂不受影响。 */
  const gotAnim = persist ? scoreTarget : counted;

  useEffect(() => {
    if (!report) return;
    const t = window.setTimeout(() => setScoreTarget(report.got), 540);
    return () => window.clearTimeout(t);
  }, [report]);

  useEffect(() => {
    if (!report || persist) return;
    const t1 = window.setTimeout(() => setLeaving(true), 3800);
    /* 5.8.9：离场动画统一 --motion-exit（140ms），收起后立刻卸载 */
    const t2 = window.setTimeout(onClose, 3940);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      window.removeEventListener("keydown", onKey);
    };
  }, [report, onClose, persist]);

  if (!report || report.result?.kind !== "egg") return null;

  // 内核文案是「<随机一句>，用时 X」，庆祝层只展示金句，用时放分数行
  const quote = (report.result?.text ?? "").split("，用时")[0];

  return (
    <div
      role="status"
      aria-live="polite"
      onClick={onClose}
      className={`anim-fade-in fixed inset-0 z-[var(--z-ceremony)] flex cursor-pointer items-center justify-center scrim-soft ${leaving ? "anim-ceremony-mask-out" : ""}`}
    >
      <div
        className={`relative overflow-hidden rounded-[14px] px-6 py-5 text-center text-white ${leaving ? "anim-ceremony-out" : "anim-ceremony-pop"}`}
        style={{
          width: 560,
          height: 380,
          background:
            "radial-gradient(circle at 20% 12%, rgba(120,160,255,.30), transparent 48%)," +
            "linear-gradient(140deg, #1a2947, #2f4a8c 58%, #1d2f55)",
          boxShadow:
            "0 22px 60px rgba(20,32,60,.42), 0 0 0 1px rgba(255,255,255,.12)",
        }}
      >
        {SPARKS.map((s, i) => (
          <span
            key={i}
            className="anim-egg-fall pointer-events-none absolute top-0 rounded-full bg-[#ffd98a]"
            style={{
              left: s.left,
              width: s.size,
              height: s.size,
              animationDelay: s.delay,
            }}
          />
        ))}

        {/* 96px 圆环：描边 600ms → 对勾 660ms 落定，光晕 2.2s 呼吸 */}
        <div className="anim-egg-breathe mx-auto mt-1 flex h-[96px] w-[96px] items-center justify-center rounded-full">
          <svg width="96" height="96" viewBox="0 0 96 96" aria-hidden="true">
            <circle
              cx="48"
              cy="48"
              r="43"
              fill="none"
              stroke="rgba(255,255,255,.9)"
              strokeWidth="3"
              strokeDasharray="270"
              className="anim-egg-ring"
            />
            <path
              d="M31 49 L43 61 L66 36"
              fill="none"
              stroke="#9ff0cf"
              strokeWidth="5"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="anim-egg-tick"
            />
          </svg>
        </div>

        <div
          className="anim-egg-rise mt-3 text-[28px] font-bold tracking-[3px]"
          style={{ animationDelay: "220ms" }}
        >
          {report.result?.title || "精准且优雅"}
        </div>
        <div
          className="anim-egg-rise mt-1.5 text-[20px] text-[#e2ecff]"
          style={{ animationDelay: "380ms" }}
        >
          {quote}
        </div>
        <div
          className="anim-egg-rise mt-4 inline-flex flex-wrap items-center justify-center gap-x-1.5 gap-y-1 rounded-full border border-white/20 bg-white/10 px-4 py-1.5 text-[15px] text-[#cfe0ff]"
          style={{ animationDelay: "540ms" }}
        >
          <span>
            <span className="tnum">{Math.round(gotAnim)}</span> / {report.total} 分
            {report.timeText ? ` · 用时 ${report.timeText}` : ""}
          </span>
          {points > 0 ? <span className="text-[13px] text-[#cfe0ff]/80">· 本堂 ★ {points} 轮全对</span> : null}

          {/* ★ 5.8.7 本题加星：并进成绩条同一行，三态原地替换，卡高不变。
              没有星（满分但超时 / 重复交卷）就整段不出现。 */}
          {star && (star.state === "paid" || star.delta > 0) ? (
            <>
              <span aria-hidden className="mx-1 h-3.5 w-px bg-[#ffd98a]/45" />
              <span className="text-[16px] leading-none text-[#ffd98a]">★</span>
              <span className="font-semibold tnum text-[#ffe9b8]">+{star.delta}</span>
              {star.total > 0 ? (
                <span className="text-[12px] text-[#ffe9b8]/75">共 {star.total}</span>
              ) : null}
            </>
          ) : star && star.state === "pending" ? (
            <>
              <span aria-hidden className="mx-1 h-3.5 w-px bg-white/25" />
              <span className="inline-flex items-center gap-1.5 text-[13px]">
                <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-white/30 border-t-white/90" />
                星结算中
              </span>
            </>
          ) : star && star.state === "wait" ? (
            <>
              <span aria-hidden className="mx-1 h-3.5 w-px bg-white/25" />
              <span className="text-[13px]">已记录，连上教师端后到账</span>
            </>
          ) : null}
        </div>
        <div className="mt-5 text-[11px] text-white/50">
          {persist
            ? "评审预览 · 点击任意处关闭"
            : "3.8 秒后自动收起 · 点击任意处或按 ESC 跳过"}
        </div>
      </div>
    </div>
  );
}

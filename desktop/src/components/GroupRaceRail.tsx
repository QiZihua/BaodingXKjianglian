/* 小组竞赛右栏（设计稿：方案 B）
 *
 * 课堂可选功能：老师没开「小组竞赛」时这一整块不渲染，学生端与以前完全一样。
 *
 * 两块内容：
 *   ① 竞赛卡：组名 / 人数 / 名次 / 总组数 / 本组整体正确率 / 距上一名差多少
 *   ② 互助卡：本组还没改对的题（题号 + 谁错的 + 扣几分 + 错在哪个评分点）
 *
 * ★ 名次变化时整卡闪绿 800ms —— 学生正在作答，不能弹窗打断。
 */

import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/cn";
import type { RacePanel } from "@/lib/api";

export default function GroupRaceRail({ race }: { race: RacePanel }) {
  const g = race.group;
  const wrongs = race.wrongs ?? g?.wrongs ?? [];
  const more = race.more ?? g?.more ?? 0;
  const deds = g?.deductions ?? [];

  /* 名次上升 → 闪一次绿。只在开启期间、且名次真的变了才闪 */
  const lastRank = useRef<number | null>(null);
  const [up, setUp] = useState(false);
  useEffect(() => {
    const rank = g?.rank ?? null;
    if (rank !== null && lastRank.current !== null && rank < lastRank.current) {
      setUp(true);
      const t = window.setTimeout(() => setUp(false), 900);
      lastRank.current = rank;
      return () => window.clearTimeout(t);
    }
    lastRank.current = rank;
  }, [g?.rank]);

  if (!g) {
    return (
      <aside className="w-[184px] shrink-0 rounded-[8px] border border-line bg-card p-3 text-[12px] text-ink-faint">
        老师开启了小组竞赛，但你还没被分到组里。
      </aside>
    );
  }

  const pct = g.rate === null ? null : Math.round(g.rate * 100);
  const score10 = g.score10 ?? 10;
  const deduct = g.deduct ?? 0;

  return (
    <aside className="flex w-[184px] shrink-0 flex-col gap-2">
      {/* ① 竞赛卡 */}
      <div
        className={cn(
          "rounded-[8px] border bg-card transition-[box-shadow,border-color] dur-overlay",
          up ? "border-ok/60 shadow-[0_0_0_3px_rgba(16,185,129,.18)]" : "border-line",
        )}
        style={{ borderTopWidth: 3, borderTopColor: "var(--color-brand)" }}
      >
        <div className="px-3 pt-2.5 pb-2.5">
          <div className="flex items-center gap-1.5">
            <span className="text-[12px] font-semibold">{g.name}</span>
            <span className="ml-auto rounded-full border border-brand/30 bg-brand-soft px-1.5 text-[11px] text-brand-dark">
              {g.size} 人
            </span>
          </div>

          <div className="mt-1.5 flex items-baseline gap-1">
            <span className="tnum text-[28px] font-semibold leading-none text-brand">
              {g.rank}
            </span>
            <span className="text-[11px] text-ink-faint">/ {g.total} 组 综合</span>
          </div>

          {/* 两个子排名：正确率 / 课堂表现（各 50% 计入综合） */}
          <div className="mt-2 space-y-1">
            <div className="flex items-center gap-1.5 text-[11px]">
              <span className="w-[42px] shrink-0 text-ink-faint">正确率</span>
              <span className="tnum w-[34px] shrink-0 font-semibold">
                {pct === null ? "—" : `${pct}%`}
              </span>
              <span className="h-1 min-w-0 flex-1 overflow-hidden rounded-full bg-[#EDF0F5]">
                <span className="block h-full rounded-full bg-ok" style={{ width: `${pct ?? 0}%` }} />
              </span>
              <span className="tnum shrink-0 text-brand-dark">第{g.rankRate ?? "—"}</span>
            </div>
            <div className="flex items-center gap-1.5 text-[11px]">
              <span className="w-[42px] shrink-0 text-ink-faint">课堂表现</span>
              <span className="tnum w-[34px] shrink-0 font-semibold">{score10} 分</span>
              <span className="h-1 min-w-0 flex-1 overflow-hidden rounded-full bg-[#EDF0F5]">
                <span
                  className="block h-full rounded-full bg-brand"
                  style={{ width: `${(score10 / 10) * 100}%` }}
                />
              </span>
              <span className="tnum shrink-0 text-brand-dark">第{g.rankPerf ?? "—"}</span>
            </div>
          </div>

          {deduct > 0 ? (
            <div className="mt-1.5 rounded-[8px] border border-danger/25 bg-danger-soft/60 px-1.5 py-1 text-[11px] text-danger">
              本组已被扣 {deduct} 分（表现 {score10}/10）
            </div>
          ) : null}
        </div>
      </div>

      {/* ② 课堂扣分：谁、为什么、扣几分（一人扣分全组连坐） */}
      <div className="overflow-hidden rounded-[8px] border border-line bg-card">
        <div className="flex items-center gap-1.5 border-b border-line px-3 py-1.5">
          <span className="text-[12px] font-semibold">本组扣分</span>
          <span className="tnum ml-auto text-[11px] text-ink-faint">
            {deds.length ? `${deds.length} 条` : "无"}
          </span>
        </div>
        {deds.length === 0 ? (
          <div className="px-3 py-2.5 text-[11px] leading-5 text-ink-faint">
            本组暂时没有被扣分，继续保持。
          </div>
        ) : (
          <div className="thin-scroll max-h-[124px] space-y-1 overflow-y-auto p-1.5">
            {deds.map((d, i) => (
              <div
                key={`${d.ts}-${i}`}
                className="rounded-[8px] border border-danger/20 bg-danger-soft/35 px-1.5 py-1"
              >
                <div className="flex items-center gap-1">
                  <span className="tnum text-[11px] font-semibold text-danger">
                    {d.seat ? `${d.seat}号` : "—"}
                  </span>
                  <span className="min-w-0 truncate text-[11px] font-medium">{d.student}</span>
                  <span className="tnum ml-auto shrink-0 text-[11px] font-semibold text-danger">
                    -{d.delta}
                  </span>
                </div>
                <div
                  className="mt-0.5 truncate text-[11px] leading-[1.4] text-ink-faint"
                  title={d.reason}
                >
                  {d.reason}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ③ 互助卡：本组错题 */}
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[8px] border border-line bg-card">
        <div className="flex items-center gap-1.5 border-b border-line px-3 py-2">
          <span className="text-[12px] font-semibold">本组错题</span>
          <span className="text-[11px] text-ink-faint">
            {wrongs.length + more > 0 ? `${wrongs.length + more} 题` : "暂无"}
          </span>
        </div>

        {wrongs.length === 0 ? (
          <div className="px-3 py-4 text-[11px] leading-5 text-ink-faint">
            本组暂时没有还没改对的题。
          </div>
        ) : (
          <div className="thin-scroll min-h-0 flex-1 space-y-1.5 overflow-y-auto p-1.5">
            {wrongs.map((w) => (
              <div
                key={`${w.qid}-${w.student}`}
                className="rounded-[8px] border border-line/70 bg-card-alt/30 px-1.5 py-1.5"
              >
                <div className="flex items-center gap-1">
                  <span className="tnum text-[11px] font-semibold text-brand-dark">{w.qid}</span>
                  <span className="rounded-[4px] bg-card-alt px-1 text-[11px] text-ink-sub">
                    {w.student}
                  </span>
                  {w.lost > 0 ? (
                    <span className="tnum ml-auto text-[11px] text-danger">-{w.lost} 分</span>
                  ) : null}
                </div>
                <div
                  className="mt-0.5 line-clamp-2 text-[11px] leading-[1.4] text-ink-faint"
                  title={w.text}
                >
                  {w.text || "（判分未给出评分点说明）"}
                </div>
              </div>
            ))}
          </div>
        )}

        {more > 0 ? (
          <div className="px-3 py-1.5 text-[11px] text-ink-faint">还有 {more} 题未显示</div>
        ) : null}
      </div>
    </aside>
  );
}

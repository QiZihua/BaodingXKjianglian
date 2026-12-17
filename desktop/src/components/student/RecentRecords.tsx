/* 中栏底部「最近记录」（5.9.0 P1 · 从 StudentMain 搬出）
 *
 * 3.x 的成绩统计页是完整列表；4.0 底部只放最近若干条并可滚动，标题行给总条数。
 * 点一条直接跳回那道题（题库树会跟着展开）。
 */
import { Card } from "@/components/ui/kit";
import type { Records } from "@/lib/api";
import { fmtTs } from "@/lib/format";
import { cn } from "@/lib/cn";

export default function RecentRecords({
  records,
  live,
  onSelect,
}: {
  records: Records | null;
  live: boolean;
  onSelect: (qid: number) => void;
}) {
  return (
    <Card className="shrink-0 px-4 py-3">
      <div className="mb-2 flex items-center gap-2">
        <span className="text-[13px] font-semibold">最近记录</span>
        <span className="tnum text-[12px] text-ink-faint">
          {records ? `${records.count} 条` : "本机成绩库"}
        </span>
        <span className="ml-auto text-[12px] text-ink-faint">
          {live ? "本机保存" : "内核未连接"}
        </span>
      </div>

      {records && records.items.length > 0 ? (
        <div className="thin-scroll grid max-h-[124px] grid-cols-3 gap-2 overflow-y-auto pr-1">
          {records.items.slice(0, 12).map((r) => (
            <button
              type="button"
              key={`${r.qid}-${r.ts}`}
              onClick={() => onSelect(r.qid)}
              className="rounded-[8px] border border-line px-2.5 py-2 text-left hover:bg-card-alt"
            >
              <div className="tnum flex items-baseline gap-1">
                <span
                  className={cn(
                    "text-[15px] font-semibold",
                    r.score >= r.total && r.total > 0 ? "text-ok" : "text-ink",
                  )}
                >
                  {r.score}
                </span>
                <span className="text-[12px] text-ink-faint">/ {r.total}</span>
                <span className="ml-auto text-[12px] text-ink-faint">{r.qid}</span>
              </div>
              <div className="mt-1 text-[12px] text-ink-faint">{fmtTs(r.ts)}</div>
            </button>
          ))}
        </div>
      ) : (
        <div className="rounded-[8px] border border-dashed border-line-strong px-3 py-4 text-center text-[12px] text-ink-faint">
          还没有成绩记录 —— 打开一道题，做完后点「评分上报」
        </div>
      )}
    </Card>
  );
}
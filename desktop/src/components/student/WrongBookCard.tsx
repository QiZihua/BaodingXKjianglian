/* 离线版「错题本」（7.0 · 离线版 2.0 基础闭环的一项）
 *
 * 口径：历史最高得分率 < 100% 的题 —— 做到过满分就自动离开，不是"错一次记一辈子"。
 * 数据来自内核 /api/records/wrong（本机 records.db 聚合），不联网。
 * 点一行直接跳回那道题（题库树会跟着展开），与「最近记录」的交互一致。
 */
import { Card } from "@/components/ui/kit";
import type { WrongBook } from "@/lib/api";
import { fmtTs } from "@/lib/format";
import { cn } from "@/lib/cn";

export default function WrongBookCard({
  book,
  live,
  onSelect,
}: {
  book: WrongBook | null;
  live: boolean;
  onSelect: (qid: number) => void;
}) {
  const items = book?.items ?? [];
  return (
    <Card className="shrink-0 px-4 py-3">
      <div className="mb-2 flex items-center gap-2">
        <span className="text-[13px] font-semibold">错题本</span>
        <span className="tnum text-[12px] text-ink-faint">
          {book ? `${book.count} 题没拿下` : "本机成绩库"}
        </span>
        <span className="ml-auto text-[12px] text-ink-faint">
          {live ? "做到满分自动移出" : "内核未连接"}
        </span>
      </div>

      {items.length > 0 ? (
        <div className="thin-scroll grid max-h-[124px] grid-cols-3 gap-2 overflow-y-auto pr-1">
          {items.slice(0, 24).map((r) => (
            <button
              type="button"
              key={`${r.qid}-${r.ts}`}
              onClick={() => onSelect(r.qid)}
              title={`${r.subject || "题"} ${r.qid} · 做过 ${r.tries} 次 · 最好 ${r.best}%`}
              className="rounded-[8px] border border-line px-2.5 py-2 text-left hover:bg-card-alt"
            >
              <div className="tnum flex items-baseline gap-1">
                <span className="text-[15px] font-semibold text-warn">{r.best}%</span>
                <span className="text-[12px] text-ink-faint">
                  {r.score}/{r.total}
                </span>
                <span className="ml-auto text-[12px] text-ink-faint">{r.qid}</span>
              </div>
              <div className={cn("mt-1 text-[12px] text-ink-faint")}>
                做过 {r.tries} 次 · {fmtTs(r.ts)}
              </div>
            </button>
          ))}
        </div>
      ) : (
        <div className="rounded-[8px] border border-dashed border-line-strong px-3 py-4 text-center text-[12px] text-ink-faint">
          {book ? "做得不错 —— 本机还没有没拿下的题" : "还没有成绩记录"}
        </div>
      )}
    </Card>
  );
}

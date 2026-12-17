/* 下发弹窗（★ 5.7.0 方案 B：推题 + 限时 + 达标奖励一次配完）
 *
 * 5.9.0 P1 从 StudentMain 的渲染层搬出：这段 110 行的表单只在"点下发"时出现，
 * 留在主组件里会让主渲染树一直多出五个 state 分支。
 *
 * 口径（跟后端结算一致，改前先看 docs/5.8.7 §2）：
 *   · 本轮总星数 S、本轮题量 T；全对拿满 S，没全对按 floor(S × 全对题数 ÷ T)；
 *   · 留空 = 只下发题目不发星；完成或限时到点自动结算进钱包；
 *   · 单题彩蛋星另算，可与本轮奖励叠加。
 */
import { Badge, Button } from "@/components/ui/kit";
import Modal from "@/components/Modal";
import { fmtClock } from "@/components/Countdown";
import { cn } from "@/lib/cn";

export default function AssignDialog({
  open,
  count,
  autoSec,
  minutes,
  setMinutes,
  stars,
  setStars,
  busy,
  onClose,
  onConfirm,
}: {
  open: boolean;
  /** 待下发的题数（来自 pendingAssignRef） */
  count: number;
  /** 按题型自动算出的总秒数 */
  autoSec: number;
  /** 手选分钟数：null = 自动，0 = 不计时 */
  minutes: number | null;
  setMinutes: (v: number | null) => void;
  /** 本轮总星数："" = 不发星 */
  stars: number | "";
  setStars: (v: number | "") => void;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  if (!open) return null;
  return (
    <Modal
      title={`下发给全班 · ${count} 道题`}
      subtitle="学生端题目栏只显示这几道；做完全班自动恢复"
      size="M"
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>取消</Button>
          <Button
            variant="primary"
            className="ml-auto"
            loading={busy}
            disabled={busy}
            onClick={onConfirm}
          >
            {busy ? "下发中…" : "确认下发"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {/* 限时 */}
        <div>
          <div className="mb-1 flex items-center gap-2">
            <span className="text-[12.5px] font-medium">限时</span>
            <span className="text-[11px] text-ink-faint">按题量自动 {fmtClock(autoSec)}</span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setMinutes(null)}
              className={cn(
                "rounded-[7px] border px-2.5 py-1 text-[12px]",
                minutes === null
                  ? "border-brand bg-brand-soft text-brand-dark"
                  : "border-line text-ink-sub hover:border-brand/40",
              )}
            >
              自动
            </button>
            {[0, 5, 10, 15, 20, 30].map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMinutes(m)}
                className={cn(
                  "rounded-[7px] border px-2.5 py-1 text-[12px]",
                  minutes === m
                    ? "border-brand bg-brand-soft text-brand-dark"
                    : "border-line text-ink-sub hover:border-brand/40",
                )}
              >
                {m === 0 ? "不计时" : `${m} 分钟`}
              </button>
            ))}
            <input
              type="number"
              min={1}
              max={720}
              placeholder="自定义"
              value={minutes ?? ""}
              onChange={(e) => {
                const v = Number(e.target.value);
                setMinutes(Number.isFinite(v) && v > 0 ? Math.min(720, v) : 0);
              }}
              className="h-7 w-[86px] rounded-[7px] border border-line px-2 text-[12px] outline-none focus:border-brand"
            />
            <span className="text-[11px] text-ink-faint">分钟</span>
          </div>
        </div>

        {/* 本轮任务奖励（★ 5.8.8：预设星胶囊 + 换算预览，不再让学生/老师心算） */}
        <div className="rounded-[9px] border border-line bg-card-alt p-2.5">
          <div className="mb-1.5 flex items-center gap-2">
            <span className="text-[12.5px] font-medium">本轮任务奖励</span>
            <Badge tone="warn">可选</Badge>
            <span className="text-[11px] text-ink-faint">
              只统计这批下发的题 · 全对拿满，做对一部分按比例
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {[0, 8, 10, 12, 15, 20].map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setStars(s === 0 ? "" : s)}
                className={cn(
                  "h-7 rounded-[7px] border px-2.5 text-[12px] tnum",
                  Number(stars) === s && !(s === 0 && stars === "")
                    ? "border-brand bg-brand-soft text-brand-dark"
                    : "border-line text-ink-sub hover:border-brand/40",
                )}
              >
                {s === 0 ? "不发星" : `${s} ★`}
              </button>
            ))}
            <input
              type="number"
              min={0}
              max={50}
              placeholder="自定"
              value={stars}
              onChange={(e) => setStars(e.target.value === "" ? "" : Number(e.target.value))}
              className="h-7 w-[64px] rounded-[7px] border border-line px-2 text-center text-[12px] outline-none focus:border-brand"
              aria-label="本轮总星数"
            />
            <span className="text-[11px] text-ink-faint">0–50</span>
          </div>
          <div className="mt-2 space-y-1 rounded-[7px] bg-card px-2.5 py-2 text-[10.5px] leading-4">
            {Number(stars) > 0 ? (
              <>
                <div className="flex items-center gap-1.5">
                  <span className="w-[86px] shrink-0 text-ink-faint">全对（{count} 题）</span>
                  <b className="tnum text-ink">{Number(stars)} ★</b>
                  <span className="text-ink-faint">直接拿满</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="w-[86px] shrink-0 text-ink-faint">对一半</span>
                  <b className="tnum text-ink">
                    {Math.floor((Number(stars) * Math.ceil(count / 2)) / Math.max(1, count))} ★
                  </b>
                  <span className="text-ink-faint">按 floor(总星 × 全对题数 ÷ 题量)</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="w-[86px] shrink-0 text-ink-faint">全错 / 没交</span>
                  <b className="tnum text-ink">0 ★</b>
                  <span className="text-ink-faint">不扣已有的星</span>
                </div>
                <div className="pt-0.5 text-ink-faint">
                  完成或限时到点<b className="text-ink">自动结算进钱包</b>，学生端弹结算窗；
                  单题彩蛋星另算、可叠加。
                </div>
              </>
            ) : (
              "留空 = 只下发题目、不发星。选了星数后，完成或截止时自动结算到账。"
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
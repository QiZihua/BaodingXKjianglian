/* 中栏：底部操作条（5.9.0 P1 · 从 StudentMain 的渲染层搬出）
 *
 * 这一行是全页面唯一改状态的入口，5.8.x 期间踩过的三条：
 *   ① 按钮一律 shrink-0 —— 右侧提示文案再长，也不能把按钮压到折行；
 *   ② 提示文案是弹性项（min-w-0 + flex-1 + truncate），只允许它被截断，完整内容走 title；
 *   ③ 操作题没点过「打开本题」就禁用「评分上报」（用户拍板保留），
 *      既让顺序清楚，也避免在还没发卷时去判一份不存在的文件。
 *
 * 讲题模式多出「下发本题给全班 / 结束下发」与"本轮时长"胶囊，学生端没有。
 */
import { Button } from "@/components/ui/kit";
import { fmtClock } from "@/components/Countdown";
import { cn } from "@/lib/cn";

export default function ActionBar({
  isChoice,
  isTeach,
  live,
  busy,
  stage,
  answer,
  graded,
  step,
  allCorrect,
  tip,
  tipTitle,
  onGrade,
  onOpen,
  onReset,
  onAssign,
  onUnassign,
  assignBusy,
  assignCount,
  hasDetail,
  timer,
}: {
  isChoice: boolean;
  isTeach: boolean;
  live: boolean;
  /** "" | "open" | "grade" | "reset" —— 只用来切按钮文案与禁用 */
  busy: string;
  stage: string;
  answer: string;
  /** 选择题已判过分（按钮与选项一起禁用） */
  graded: boolean;
  step: number;
  allCorrect: boolean;
  tip: string | null;
  tipTitle?: string;
  onGrade: (ans?: string) => void;
  onOpen: () => void;
  onReset: () => void;
  onAssign: () => void;
  onUnassign: () => void;
  assignBusy: boolean;
  /** 已下发的题数（结束下发的可用性判断） */
  assignCount: number;
  /** 当前是否打开着一道题（一道没勾时，下发的是"当前这道"） */
  hasDetail: boolean;
  timer: {
    customMin: number | null;
    setCustomMin: (v: number | null) => void;
    edit: boolean;
    setEdit: (v: boolean) => void;
    planSec: number;
    autoSec: number;
    pickedCount: number;
  };
}) {
  const t = timer;
  return (
    <div className="flex items-center gap-2 border-t border-line bg-card-alt px-4 py-3">
      {/* 按钮一律 shrink-0：右侧提示文案再长，也不能把按钮压到折行 */}
      {isChoice ? (
        /* 选择题 / 判断题：没有素材可打开，主操作就是「提交并判分」 */
        <>
          <Button
            variant="primary"
            className="shrink-0"
            disabled={!live || busy !== "" || !answer || graded}
            title={
              !answer
                ? "请先选择一个答案"
                : graded
                  ? "已判分，点「重置本题」可以重做"
                  : undefined
            }
            onClick={() => onGrade(answer)}
          >
            {busy === "grade" ? stage || "判分中…" : "提交并判分"}
          </Button>
          <Button
            variant="ghost"
            className="shrink-0"
            disabled={!live || busy !== ""}
            title={!live ? "内核未连接" : undefined}
            onClick={onReset}
          >
            {busy === "reset" ? "正在重置…" : "重置本题"}
          </Button>
        </>
      ) : (
        <>
          <Button
            variant="primary"
            size="lg"
            className="shrink-0"
            disabled={!live || busy !== "" || (step >= 3 && allCorrect)}
            title={
              !live
                ? "内核未连接，无法打开素材"
                : step >= 3 && allCorrect
                  ? "本题已全部答对。想重做请点「重置本题」"
                  : step >= 3
                    ? "打开刚才做的那份接着改，不会重新发卷，成绩保留"
                    : undefined
            }
            onClick={onOpen}
          >
            {busy === "open"
              ? "正在打开…"
              : step >= 3
                ? allCorrect
                  ? "已全对"
                  : "继续改错"
                : step === 2
                  ? "打开素材"
                  : "打开本题"}
          </Button>
          <Button
            variant="secondary"
            className="shrink-0"
            /* 没点过「打开本题」就禁用（用户拍板保留这个行为）：
               顺序清楚，也避免在还没发卷时去判一份不存在的文件。 */
            disabled={!live || busy !== "" || step < 2 || (step >= 3 && allCorrect)}
            title={
              step < 2
                ? "未打开本题，先点「打开本题」"
                : step >= 3 && allCorrect
                  ? "已全部答对，不需要再评分"
                  : undefined
            }
            onClick={() => onGrade()}
          >
            {busy === "grade" ? stage || "评分中…" : isTeach ? "自主评分" : "评分上报"}
          </Button>
          <Button
            variant="ghost"
            className="shrink-0"
            disabled={!live || busy !== ""}
            title={!live ? "内核未连接" : undefined}
            onClick={onReset}
          >
            {busy === "reset" ? "正在重置…" : "重置本题"}
          </Button>
        </>
      )}
      {/* ★ 讲题模式：3.x 讲题窗口的同款两个按钮（讲完一题，让全班就做这一题）。
          学生端没有这两个按钮 —— 学生是被下发的，不是下发方。 */}
      {isTeach && (
        <>
          {/* ★ 5.1.1 本轮时长：勾选变化实时算；点开可手改（优先于自动） */}
          <span className="relative shrink-0">
            <button
              type="button"
              onClick={() => t.setEdit(!t.edit)}
              title={
                "本轮总时长：勾选题目后按题型自动累加（操作题 3 分钟 / 选择判断 2 分钟）。\n" +
                "点这里可以改成固定时长，改完只对这一次下发有效。"
              }
              className={cn(
                "inline-flex h-7 items-center gap-1.5 rounded-[8px] border px-2.5",
                "text-[12px] transition-colors dur-fast",
                t.customMin === null
                  ? "border-line bg-card text-ink-sub hover:border-brand/40"
                  : "border-brand/40 bg-brand-soft text-brand-dark",
              )}
            >
              <span className="text-[10.5px] text-ink-faint">本轮</span>
              <b className="tnum">{t.planSec > 0 ? fmtClock(t.planSec) : "—"}</b>
              <span className="text-[10px]">
                {t.planSec <= 0 ? "先选题" : t.customMin === null ? "自动" : "手改"}
              </span>
            </button>
            {t.edit ? (
              <>
                <span className="fixed inset-0 z-[var(--z-sticky)]" onClick={() => t.setEdit(false)} />
                <span className="absolute bottom-full right-0 z-[var(--z-inline)] mb-1 block w-[236px] rounded-[10px] border border-line bg-card p-2.5 shadow-[0_10px_28px_rgba(27,34,51,.16)]">
                  <span className="mb-[6px] block text-[10.5px] text-ink-faint">
                    按题型自动 {fmtClock(t.autoSec)}（{t.pickedCount} 题）
                  </span>
                  <span className="mb-[6px] flex flex-wrap gap-1">
                    {[5, 10, 15, 20, 30].map((m) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => {
                          t.setCustomMin(m);
                          t.setEdit(false);
                        }}
                        className="rounded-[6px] border border-line px-2 py-[2px] text-[11.5px] hover:border-brand/40 hover:text-brand-dark"
                      >
                        {m} 分钟
                      </button>
                    ))}
                  </span>
                  <span className="flex items-center gap-1.5">
                    <input
                      type="number"
                      min={1}
                      max={720}
                      value={t.customMin ?? ""}
                      placeholder="自定义"
                      onChange={(e) => {
                        const v = Number(e.target.value);
                        t.setCustomMin(Number.isFinite(v) && v > 0 ? Math.min(720, v) : null);
                      }}
                      className="h-7 w-[92px] rounded-[6px] border border-line px-2 text-[12px] outline-none focus:border-brand"
                    />
                    <span className="text-[11px] text-ink-faint">分钟</span>
                    <button
                      type="button"
                      onClick={() => {
                        t.setCustomMin(null);
                        t.setEdit(false);
                      }}
                      className="ml-auto text-[11px] text-brand-dark hover:underline"
                    >
                      恢复自动
                    </button>
                  </span>
                </span>
              </>
            ) : null}
          </span>
          <Button
            variant="primary"
            className="shrink-0"
            disabled={!live || busy !== "" || assignBusy || (t.pickedCount === 0 && !hasDetail)}
            title={
              !live
                ? "内核未连接"
                : "把题目下发给全班：学生端的题目栏只剩这几道题。\n" +
                  "① 在左边题目树里勾选（可勾整组），勾几道就下发几道；\n" +
                  "② 一道没勾时，下发的是当前打开的那道题。\n" +
                  "（下发要经**教师端**转发给局域网里的学生 —— 请确保教师端主界面开着。）"
            }
            onClick={onAssign}
          >
            {assignBusy
              ? "下发中…"
              : t.pickedCount > 1
                ? `下发勾选的 ${t.pickedCount} 道题`
                : "下发本题给全班"}
          </Button>
          <Button
            variant="ghost"
            className="shrink-0"
            disabled={!live || assignBusy || assignCount === 0}
            title="结束下发：学生端题目栏恢复成普通列表"
            onClick={onUnassign}
          >
            结束下发
          </Button>
        </>
      )}
      {/* min-w-0 + flex-1：提示文案是这一行的"弹性项"，只能是它被截断，
          不能反过来挤压按钮。完整内容走 title，鼠标悬停可见。 */}
      <span
        title={tipTitle ?? tip ?? undefined}
        className={cn(
          "ml-auto min-w-0 flex-1 truncate text-right text-[12px]",
          tip ? "text-warn" : "text-ink-faint",
        )}
      >
        {tip ??
          (isChoice
            ? "选择题直接在这里作答，判分当场给对错"
            : "打开后 Office 会盖住本窗口，可用「题面浮窗」边看边做")}
      </span>
    </div>
  );
}
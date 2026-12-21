/* 中栏：题面卡（5.9.0 P1 · 从 StudentMain 的渲染层搬出）
 *
 * 卡头（题型徽标 + 题号 + 标题 + 题面浮窗按钮 + 分值）、卡身（题面 / 选择题作答 /
 * 评分点）、以及空态与两类错误条。底部操作条在 ActionBar.tsx，单独一件 —— 它跟
 * "当前该按哪个按钮"的状态耦合，跟题面无关。
 *
 * 三条口径（都是现场改出来的）：
 *   ① 题面卡是唯一作答区：选择题不弹窗，判分结果就地展开；
 *   ② 换题是"视图切换"：`key={detail.id}` + anim-view-in，换题才重播，重新判分不闪；
 *   ③ 题面浮窗只对操作题显示 —— 选择题在卡里就能答，浮出来反而挡自己的选项。
 */
import { Button, Card } from "@/components/ui/kit";
import { CheckIcon, CrossIcon } from "@/components/icons";
import Empty from "@/components/ui/Empty";
import type { GradeReport, QuestionDetail } from "@/lib/api";
import { subjColor } from "@/lib/subject";
import { cn } from "@/lib/cn";

function BulbIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className ?? "h-3.5 w-3.5"}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M9 18h6" />
      <path d="M10 22h4" />
      <path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.1h6c0-.8.4-1.6 1-2.1A7 7 0 0 0 12 2z" />
    </svg>
  );
}

export default function QuestionCard({
  detail,
  loading,
  err,
  actionErr,
  choiceResult,
  answer,
  onPick,
  floatOn,
  onToggleFloat,
  hintOn,
  hintHas,
  hintLocked,
  hintUsed,
  onToggleHint,
  shell,
  footer,
}: {
  detail: QuestionDetail | null;
  loading: boolean;
  err: string | null;
  /** 打开 / 判分失败的常驻红条 */
  actionErr: string | null;
  choiceResult: GradeReport | null;
  answer: string;
  /** 选择题：点一个选项（同时把步骤推到"作答"） */
  onPick: (key: string) => void;
  floatOn: boolean;
  onToggleFloat: () => void;
  /** 提示窗是否开着 */
  hintOn: boolean;
  /** 本题是否有提示点（无则不显示提示入口） */
  hintHas: boolean;
  /** 提示按钮禁用：未作答 / 满分（规则1 状态机） */
  hintLocked: boolean;
  /** 本题已打开过提示卡（用过则不触发彩蛋、不得星） */
  hintUsed: boolean;
  onToggleHint: () => void;
  /** 是否在桌面壳里（决定浮窗按钮的悬停说明） */
  shell: boolean;
  /** 卡底操作条（ActionBar），留在卡内以保留 border-t 的分隔 */
  footer?: React.ReactNode;
}) {
  const typeKey = detail?.type ?? "word";
  return (
    <Card className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-line px-4 py-3">
        <span
          className="rounded-[8px] px-2 py-0.5 text-[12px] font-medium"
          style={{ background: subjColor(typeKey).soft, color: subjColor(typeKey).main }}
        >
          {detail?.kind ?? "—"}
        </span>
        <span className="tnum text-[13px] font-semibold">{detail?.id ?? "—"}</span>
        <span className="truncate text-[15px] font-semibold">
          {detail?.title ?? "选择左侧题目查看要求"}
        </span>
        {/* 操作提示（规则1 状态机）：仅操作题且有提示点显示。
            未作答 / 满分禁用；失分可点并标红；看过标记不重置。 */}
        {!detail?.is_choice && hintHas && (
          <Button
            size="sm"
            variant="ghost"
            disabled={hintLocked}
            className={cn(
              "shrink-0",
              !hintLocked && !hintUsed && "text-danger hover:bg-danger-soft",
            )}
            onClick={onToggleHint}
            title={
              hintLocked
                ? "本题未作答或已满分，暂不需要提示"
                : "卡住时查看操作路径提示；用过提示本题不触发彩蛋、不得星"
            }
          >
            <BulbIcon />
            {hintUsed ? "已查看提示" : hintOn ? "提示已开" : "提示"}
          </Button>
        )}
        {/* 题面浮窗：浮的就是这一题的题面，所以放在题面卡头部（顶栏 1024 宽放不下）。
            选择题 / 判断题不显示 —— 它在题面卡里就能作答，浮出来反而挡自己的选项。 */}
        {!detail?.is_choice && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto shrink-0"
            onClick={onToggleFloat}
            title={shell ? "做题时把题面浮在屏幕上，边看边做" : "题面浮窗只能在桌面版里使用"}
          >
            {floatOn ? "题面浮窗已开" : "题面浮窗"}
          </Button>
        )}
        <span className="shrink-0 text-[13px] text-ink-sub">
          本题 <b className="tnum text-ink">{detail?.pnt ?? 0}</b> 分
        </span>
      </div>

      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {loading && (
          <div className="space-y-2">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-4 animate-pulse rounded bg-card-alt" />
            ))}
          </div>
        )}

        {err && (
          <div className="rounded-[8px] border border-danger/20 bg-danger-soft px-3 py-2 text-[13px] text-ink">
            题目加载失败：{err}
          </div>
        )}

        {/* 操作失败常驻提示（打开失败 / 判分失败 / 读不到文件）*/}
        {actionErr && (
          <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] leading-6 text-ink">
            {actionErr}
          </div>
        )}

        {/* 首屏未选题时的空态：不自动选题（与 3.x 一致），这里给个明确的下一步 */}
        {!loading && !detail && !err && (
          <Empty
            className="h-full"
            title="从左侧展开科目，点一道题开始"
            hint="打开题目后会启动 Office；做完保存并关闭，再回到这里点「评分上报」"
          />
        )}

        {!loading && detail && (
          /* 换题 = 视图切换：淡入 + 上浮 6px（180ms）。
             key 用题号，换题才重播，重新判分不会让整块题面再闪一次。 */
          <div key={detail.id} className="anim-view-in">
            <div className="whitespace-pre-line text-[13px] leading-[1.7] text-ink">
              {detail.stem}
            </div>

            {/* 选择题 / 判断题：选项就是作答区（3.x 内嵌在题面里作答） */}
            {detail.is_choice && (
              <div className="mt-4 space-y-2">
                {choiceResult && (
                  <div
                    className={cn(
                      /* 判分结果从"没有"变成"有"：上浮进场 180ms，
                         让"我看到结果了"这件事有明确的一次反馈 */
                      "anim-view-in rounded-[8px] border px-3 py-2 text-[13px] leading-6",
                      choiceResult.choice?.right
                        ? "border-ok/25 bg-ok-soft"
                        : "border-danger/25 bg-danger-soft",
                    )}
                  >
                    <div
                      className={cn(
                        "font-semibold",
                        choiceResult.choice?.right ? "text-ok" : "text-danger",
                      )}
                    >
                      {choiceResult.choice?.right ? "回答正确" : "回答错误"}　得分{" "}
                      {choiceResult.got}/{choiceResult.total}
                    </div>
                    <div className="text-ink-sub">
                      你的答案：{choiceResult.choice?.selectedText || "—"}　　正确答案：
                      {choiceResult.choice?.answerText || "—"}
                    </div>
                  </div>
                )}

                {detail.options.map(([k, t]) => {
                  const key = String(k).toUpperCase();
                  const isJudge = detail.qtype === "judge";
                  const pickedNow = answer.toUpperCase() === key;
                  const right = (choiceResult?.choice?.answer || "").toUpperCase() === key;
                  const done = !!choiceResult;
                  return (
                    <button
                      type="button"
                      key={k}
                      disabled={done}
                      onClick={() => onPick(key)}
                      className={cn(
                        "flex w-full items-start gap-2 rounded-[8px] border px-3 py-2 text-left text-[13px] transition-colors",
                        /* 判定后正确项 / 自己选错的那项轻轻落定一次（240ms）：
                           桌面端没有声音反馈，靠这一下让人确认"结果出来了" */
                        done && (right || pickedNow) && "anim-pop-in",
                        done
                          ? right
                            ? "border-ok bg-ok text-white"
                            : pickedNow
                              ? "border-danger bg-danger text-white"
                              : "border-line bg-card-alt text-ink-faint"
                          : pickedNow
                            ? "border-brand bg-brand-soft font-medium text-ink"
                            : "border-line bg-card hover:border-brand/40 hover:bg-brand-soft/40",
                      )}
                    >
                      {/* 判断题直接显示"正确/错误"，不带 YES/NO 前缀 */}
                      {isJudge ? (
                        <span className="font-semibold">{t}</span>
                      ) : (
                        <>
                          <span className="tnum font-semibold opacity-80">{k}.</span>
                          <span>{t}</span>
                        </>
                      )}
                      {/* 判定后给形状反馈：光靠红绿色，色弱学生和偏色的投影都分不清 */}
                      {done && (right || pickedNow) && (
                        <span className="anim-tick-in ml-auto mt-0.5 shrink-0 text-white">
                          {right ? <CheckIcon className="h-4 w-4" /> : <CrossIcon className="h-4 w-4" />}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            )}

            {/* 选中后给一句明确的文字确认（原来只有高亮，感知弱） */}
            {detail.is_choice && answer && !choiceResult ? (
              <div className="mt-2 text-[12px] font-medium text-brand-dark">
                已选 {answer.toUpperCase()}，点「提交并判分」看结果
              </div>
            ) : null}

            {/* 非选择题的选项（题库里偶尔带选项文本）照旧只读展示 */}
            {!detail.is_choice && detail.options.length > 0 && (
              <div className="mt-4 space-y-1.5">
                {detail.options.map(([k, t]) => (
                  <div
                    key={k}
                    className="flex items-start gap-2 rounded-[8px] border border-line px-3 py-2 text-[13px]"
                  >
                    <span className="tnum font-semibold text-ink-sub">{k}.</span>
                    <span>{t}</span>
                  </div>
                ))}
              </div>
            )}

            {detail.steps.length > 0 && (
              <div className="mt-5">
                <div className="mb-1.5 flex items-center gap-2">
                  <span className="text-[12px] text-ink-faint">评分点</span>
                  <span className="tnum text-[12px] text-ink-faint">{detail.steps.length} 项</span>
                </div>
                <div className="flex flex-wrap gap-2">
                  {detail.steps.map((s, i) => (
                    <span
                      key={i}
                      className="rounded-full bg-card-alt px-2 py-0.5 text-[12px] text-ink-sub"
                      title={s.desc}
                    >
                      {s.desc.length > 18 ? s.desc.slice(0, 18) + "…" : s.desc}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      {footer}
    </Card>
  );
}

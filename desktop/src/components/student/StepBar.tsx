/* 学生端步骤条（5.9.0 P1 · 从 StudentMain 的渲染层搬出）
 *
 * 选题 → 打开本题 → 评分上报（选择题是 作答 → 查看结果）。四段文案随 step、
 * 题型、是否全对、用时变化，5.8.x 期间改过三次措辞，收在一处便于对照。
 */
import { cn } from "@/lib/cn";

export default function StepBar({
  step,
  isChoice,
  isTeach,
  hasDetail,
  allCorrect,
  lastTimeText,
  canOpenReport,
  onOpenReport,
}: {
  step: number;
  /** 是否是选择题/判断题（走 作答 → 查看结果 的文案与步骤） */
  isChoice: boolean;
  isTeach: boolean;
  /** 已打开过一道题（detail 不为空） */
  hasDetail: boolean;
  allCorrect: boolean;
  lastTimeText: string;
  /** 有评分明细可看 */
  canOpenReport: boolean;
  onOpenReport: () => void;
}) {
  const steps = isChoice
    ? [
        { n: 1, t: "选题" },
        { n: 2, t: "作答" },
        { n: 3, t: "查看结果" },
      ]
    : [
        { n: 1, t: "选题" },
        { n: 2, t: "打开本题" },
        { n: 3, t: isTeach ? "自主评分" : "评分上报" },
      ];

  return (
    <div className="flex h-[58px] shrink-0 items-center gap-3 border-b border-line bg-card px-4">
      {steps.map((x, i) => {
        const st = step > x.n ? "done" : step === x.n ? "current" : "todo";
        return (
          <div key={x.n} className="flex items-center gap-2">
            <span
              className={cn(
                "tnum grid h-6 w-6 place-items-center rounded-full text-[12px] font-semibold",
                st === "done" && "bg-ok text-white",
                st === "current" && "bg-brand text-white",
                st === "todo" && "bg-line text-ink-faint",
              )}
            >
              {st === "done" ? "✓" : x.n}
            </span>
            <span className={cn("text-[13px]", st === "todo" ? "text-ink-faint" : "font-medium text-ink")}>
              {x.t}
            </span>
            {i < 2 && <span className="mx-1 h-px w-10 bg-line-strong" />}
          </div>
        );
      })}
      <span className="ml-4 text-[13px] text-ink-sub">
        {step === 1 &&
          (hasDetail
            ? isChoice
              ? "选一个答案，再点「提交并判分」"
              : "已选好题目，点「打开本题」开始"
            : "先点左侧科目展开，选一道题")}
        {step === 2 &&
          (isChoice
            ? "选好答案后点「提交并判分」，当场给对错"
            : "已打开本题，做完后保存并关闭文档，再回来点「评分上报」")}
        {step === 3 &&
          (isChoice
            ? "已判分，可看对错；点「重置本题」能重做"
            : allCorrect
              ? `全对${lastTimeText ? `（用时 ${lastTimeText}）` : ""}，不用再改；想重做点「重置本题」`
              : `已评分${lastTimeText ? `（用时 ${lastTimeText}）` : ""}，点「继续改错」接着改，卷面不会重发`)}
        {step === 3 && !isChoice && canOpenReport ? (
          <button
            type="button"
            onClick={onOpenReport}
            className="ml-2 rounded-[8px] border border-brand/35 bg-brand-soft px-2.5 py-1 text-[12px] font-medium text-brand-dark transition-colors dur-fast hover:bg-brand/20"
          >
            查看评分明细
          </button>
        ) : null}
      </span>
    </div>
  );
}
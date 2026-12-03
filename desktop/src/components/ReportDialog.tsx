import { useMemo } from "react";
import { Badge, Progress } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { useCountUp } from "@/lib/useCountUp";
import type { GradeCheck, GradeReport } from "@/lib/api";

/* 评分报告（对齐 3.x practice/panel.show_report 的文案与结构）

   3.x 的特点：**按题面小题分条**，而不是按判分执行步骤。
   这里用 check 上的 sub/group 字段还原同一口径：
   - 同一备选组（group）只算一个，取组内最大分值；
   - 没有小题信息时退回"逐步骤"展示。
*/

type Block = {
  key: string;
  title: string;
  checks: GradeCheck[];
  full: number;
  got: number;
};

function buildBlocks(report: GradeReport): { blocks: Block[]; bySub: boolean } {
  const all = report.steps.flatMap((s) => s.checks ?? []);
  const withSub = all.filter((c) => c.sub != null);

  if (withSub.length === 0) {
    return {
      bySub: false,
      blocks: report.steps.map((s, i) => ({
        key: "st" + i,
        title: `${i + 1}. ${s.desc}`,
        checks: s.checks ?? [],
        full: s.score,
        got: s.got,
      })),
    };
  }

  // 与 report_view.sub_blocks 同口径：按小题归并，组内取最大值
  const order: number[] = [];
  const map = new Map<number, { text: string; groups: Map<number, GradeCheck[]> }>();
  for (const c of withSub) {
    const sub = c.sub as number;
    if (!map.has(sub)) {
      map.set(sub, { text: c.subText ?? "", groups: new Map() });
      order.push(sub);
    }
    const b = map.get(sub)!;
    const g = c.group ?? -1;
    if (!b.groups.has(g)) b.groups.set(g, []);
    b.groups.get(g)!.push(c);
  }

  const blocks = order.map((sub) => {
    const b = map.get(sub)!;
    const groups = [...b.groups.values()];
    const full = groups.reduce((n, g) => n + Math.max(...g.map((x) => x.pnt || 0)), 0);
    const got = groups.reduce(
      (n, g) => n + Math.max(...g.map((x) => (x.ok ? x.pnt || 0 : 0))),
      0,
    );
    return {
      key: "sub" + sub,
      title: `第 ${sub} 小题　${b.text}`,
      checks: groups.flat(),
      full,
      got,
    };
  });
  return { bySub: true, blocks };
}

/* 方案 A：本组件只是「评分明细内容」，由外层 Drawer 承载。
   关闭由 Drawer 自己负责，所以不再需要 onClose。 */
export default function ReportDialog({
  report,
  live,
}: {
  report: GradeReport | null;
  live: boolean;
}) {
  const { blocks, bySub } = useMemo(
    () =>
      report
        ? buildBlocks(report)
        : { blocks: [] as Block[], bySub: false },
    [report],
  );

  /* 分数滚动（320ms）：0 → 实得分，重新评分时从上次的值滚过去。
     ★ 钩子必须在 `if (!report) return null` 之前调用，所以这里先算一个兜底值。 */
  const gotAnim = useCountUp(report?.got ?? 0);

  if (!report) return null;

  const office = ["word", "excel", "ppt"].includes(report.subject);
  const zero = !report.error && report.got === 0 && office;
  const pct = report.total ? Math.round((report.got / report.total) * 100) : 0;
  /* 滚动中的分数四舍五入；滚完正好等于实得分（不会出现 7.999 停在 8 之前） */
  const gotShown = Math.round(gotAnim);

  /* ★ 2026-11-12 方案 A：判分结果不再用全屏 Modal（用户规范「操作结果别用 Modal」）。
     彩蛋也已拆到 CelebrationOverlay，这里只留成绩明细与常规用时文案。 */
  return (
    <div className="text-[13px]">
      {/* 头部 */}
      <div className="flex items-center gap-3 border-b border-line pb-3">
          <div>
            <div className="text-[12px] text-ink-faint">本题得分</div>
            <div className="mt-0.5 flex items-baseline gap-1">
              <span
                className={cn(
                  "tnum text-[28px] font-semibold leading-none",
                  report.got >= report.total && report.total > 0 ? "text-ok" : "text-ink",
                )}
              >
                {gotShown}
              </span>
              <span className="tnum text-[13px] text-ink-faint">/ {report.total}</span>
              <span className="tnum ml-2 text-[13px] text-ink-sub">{pct}%</span>
            </div>
          </div>

          <div className="ml-4 w-[220px]">
            <Progress
              value={pct}
              tone={pct >= 100 ? "ok" : pct >= 60 ? "brand" : "warn"}
            />
          </div>

          <div className="ml-auto flex items-center gap-2">
            <Badge tone="muted">{report.qid}</Badge>
            {!live && <Badge tone="warn">演示</Badge>}
          </div>
        </div>

        {/* 正文（Drawer 已有滚动容器，这里不再自己滚动） */}
        <div className="pt-3">
          {/* 用时（3.x panel.show_report 的第一行）：4.0 初版漏了，学生评分后看不到 */}
          {report.timeText && (
            <div className="mb-2 text-[12px] text-ink-faint">
              本题用时 {report.timeText}
            </div>
          )}

          {/* 三态文案各自归位：egg → 独立的 CelebrationOverlay（此处不重复）；
              full → 满分但超时的「恭喜你」；normal → 纯时长已在上方用时行显示。
              不再用 title 字符串判彩蛋。 */}
          {report.result?.kind === "full" ? (
            <div className="mb-3 rounded-[8px] border border-ok/30 bg-ok-soft px-3 py-2 text-[13px] leading-6 text-ink">
              {report.result.text}
            </div>
          ) : null}

          {report.error && (
            <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] leading-6 text-ink">
              错误：{report.error}
            </div>
          )}

          {report.unimplemented.length > 0 && (
            <div className="mb-3 rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[13px] leading-6 text-ink">
              提示：本题有 {report.unimplemented.length} 个考点尚未实现判分（
              {report.unimplemented
                .slice(0, 5)
                .map((u) => `${u.op} ${u.count} 分`)
                .join("、")}
              ），相关步骤一律按未通过计分。
            </div>
          )}

          {zero && (
            <div className="mb-3 rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[13px] leading-6 text-ink-sub">
              提示：本题 0 分。请确认是在本软件「打开本题」打开的那份文件上作答并按
              Ctrl+S 保存（不要「另存为」到别处或别的格式），保存后再点「评分上报」。
            </div>
          )}

          <div className="space-y-3">
            {blocks.map((b) => {
              const ok = b.full > 0 && b.got >= b.full - 1e-6;
              return (
                <div key={b.key} className="rounded-[8px] border border-line">
                  <div className="flex items-center gap-2 border-b border-line bg-card-alt px-3 py-2">
                    <span className="text-[13px] font-medium">{b.title}</span>
                    <span
                      className={cn(
                        "tnum ml-auto shrink-0 text-[12px]",
                        ok ? "text-ok" : "text-ink-sub",
                      )}
                    >
                      {ok ? "通过" : "未通过"}（{b.got}/{b.full} 分）
                    </span>
                  </div>
                  <div className="space-y-1 px-3 py-2">
                    {b.checks.length === 0 && (
                      <div className="text-[12px] text-ink-faint">（本步无检查项）</div>
                    )}
                    {b.checks.map((c, i) => (
                      <div key={i} className="text-[12px] leading-5">
                        <div className="flex items-start gap-1.5">
                          <span className={cn("w-3", c.ok ? "text-ok" : "text-danger")}>
                            {c.ok ? "√" : "×"}
                          </span>
                          <span className="text-ink">{c.label || c.op}</span>
                        </div>
                        {(c.expect || c.actual) && (
                          <div className="ml-[18px] text-ink-faint">
                            期望 {c.expect}
                            <br />
                            实际 {c.actual}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>

          {!bySub && blocks.length > 0 && (
            <div className="mt-3 text-[11px] text-ink-faint">
              注：本题题面未识别出小题结构，评分明细按判分步骤显示。
            </div>
          )}
        </div>
    </div>
  );
}

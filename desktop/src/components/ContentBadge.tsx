/* 教师端顶栏「题库内容就绪状态」徽标（5.2.0 · 架构 8.1）。
 *
 * 回答老师三个问题：题库好了没 / 还要等多久 / 坏了怎么办。
 * 自动构建在后台静默进行（content_service.ensure_built），这里只把它**可视化**：
 *   · 就绪  → 绿勾 + 题数，悬停看版本明细，不打扰；
 *   · 构建中 → 蓝色旋转环 + 阶段文案，下方展开条显示进度（不阻塞上课）；
 *   · 失败  → 红点 + 人话原因 + 「重试构建」「去设置导入补丁」两个动作。
 *
 * 自己按 2 秒轮询 content status（比主界面 5 秒快，构建过程才跟得上）；
 * 只在构建中/失败时展开详情条，就绪后收敛成一个胶囊。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import { CheckIcon } from "@/components/icons";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import type { ContentStatus } from "@/lib/apiTeacher";
import { teacherApi } from "@/lib/teacherApi";

const GAP_MS = 2000;

/** 把内核错误信息翻成老师看得懂的话（不暴露 Python 异常类名）。 */
function humanError(err: string): string {
  const s = err || "";
  if (/question\.mdb|没有可用题库|找不到题库/.test(s))
    return "题库目录里找不到 question.mdb，请检查题库是否复制完整。";
  if (/素材|zip|asset/i.test(s))
    return "素材打包失败，题库的 Exam / Net 目录可能不完整。";
  if (/校验|manifest|hash/i.test(s))
    return "内容包校验失败，生成的数据不完整，请重试。";
  if (/Access|odbc|driver/i.test(s))
    return "读取题库失败：本机缺少数据库驱动，请确认题库转储完整。";
  return s.replace(/^自动构建失败：[A-Za-z]+:\s*/, "") || "原因未知，请重试或联系管理员。";
}

/** 顶栏胶囊：始终占位极小，就绪时收敛成一个绿胶囊。 */
export default function ContentBadge() {
  const [st, setSt] = useState<ContentStatus | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const r = await teacherApi.contentStatus();
      if (alive.current) setSt(r);
    } catch {
      /* 内核未就绪时静默，不打扰老师 */
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void load();
    const t = window.setInterval(() => void load(), GAP_MS);
    return () => {
      alive.current = false;
      window.clearInterval(t);
    };
  }, [load]);

  const build = st?.build;
  const ready = !!st?.version && !st?.error;
  const building = !!build?.active;
  const failed = !ready && !!st && !building && !!(st.error || build?.error);

  // 内核未返回 / 学生端模式（无此接口）：不显示徽标，避免误导
  if (!st) return null;

  if (ready) {
    return (
      <Badge
        tone="ok"
        className="shrink-0"
        tooltipSide="bottom"
        tooltipAlign="end"
        title={`题库已就绪：${st.question_count} 题\n版本：${st.version}\n题型：${(st.enabled_types || []).join(" / ")}\n学生端可正常拉取题目`}
      >
        <CheckIcon className="h-3.5 w-3.5" />
        题库已就绪 · {st.question_count} 题
      </Badge>
    );
  }

  if (building) {
    return (
      <Badge
        tone="brand"
        className="shrink-0"
        tooltipSide="bottom"
        tooltipAlign="end"
        title="正在从本机题库生成内容包，完成后自动启用；期间照常上课"
      >
        <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand/30 border-t-brand" />
        正在准备题库内容…
      </Badge>
    );
  }

  if (failed) {
    const msg = humanError(st.error || build?.error || "");
    return (
      <Badge tone="danger" className="shrink-0" title={msg} tooltipSide="bottom" tooltipAlign="end">
        <span className="h-1.5 w-1.5 rounded-full bg-danger" />
        题库内容未就绪
      </Badge>
    );
  }

  // 内核还没开始构建（罕见）：给一个「准备」提示，避免空白
  return (
    <Badge tone="brand" className="shrink-0" title="题库内容正在初始化" tooltipSide="bottom" tooltipAlign="end">
      题库准备中…
    </Badge>
  );
}

/** 顶栏下方的状态条：就绪时是常驻题型覆盖条，构建中/失败时是进度或错误条。 */
export function ContentDetailBar({ onGoSettings }: { onGoSettings?: () => void }) {
  const [st, setSt] = useState<ContentStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [tip, setTip] = useState<string | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const r = await teacherApi.contentStatus();
      if (alive.current) setSt(r);
    } catch {
      /* 静默 */
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void load();
    const t = window.setInterval(() => void load(), GAP_MS);
    return () => {
      alive.current = false;
      window.clearInterval(t);
    };
  }, [load]);

  const retry = async () => {
    if (busy) return;
    setBusy(true);
    setTip(null);
    try {
      const r = await teacherApi.contentRebuild();
      setSt(r);
    } catch (e) {
      setTip(e instanceof ApiError ? e.message : "重试失败，请稍后再试");
    } finally {
      setBusy(false);
    }
  };

  if (!st) return null;
  const build = st.build;
  const ready = !!st.version && !st.error;
  const building = !!build?.active;

  if (ready) {
    // ★ 全量迁移：就绪时不再完全消失，改为常驻一行题型覆盖条。
    //   老师要一眼看出「355 题」里哪些题型真的能判，而不是只在悬停里看。
    const all = ["word", "excel", "ppt", "win", "net", "choice"];
    const labels: Record<string, string> = {
      word: "Word", excel: "Excel", ppt: "PPT",
      win: "Windows", net: "网络", choice: "选择/判断",
    };
    const on = new Set(st.enabled_types || []);
    const count = all.filter((t) => on.has(t)).length;
    return (
      <div className="flex h-8 shrink-0 items-center gap-2 border-b border-line bg-card-alt px-4 text-[11px]">
        <span className="shrink-0 text-ink-sub">题型覆盖</span>
        {all.map((t) => (
          <span
            key={t}
            className={cn(
              "shrink-0 rounded-full border px-2 py-0.5",
              on.has(t)
                ? "border-ok/30 bg-ok-soft text-ok"
                : "border-line-strong text-ink-faint",
            )}
          >
            {labels[t]}
          </span>
        ))}
        <span className="ml-auto shrink-0 tnum text-ink-sub">{count} / {all.length} 可判</span>
      </div>
    );
  }

  if (building) {
    const stage = build?.stage || "正在准备题库内容";
    // 用阶段文字推断大致进度，给老师「在动」的确定感（不精确到百分比）
    const step = /读取|准备/.test(stage) ? 1 : /生成|打包/.test(stage) ? 2 : 3;
    return (
      <div className="flex h-[38px] shrink-0 items-center gap-3 border-b border-line bg-brand-soft px-4">
        <span className="shrink-0 text-[12px] font-medium text-brand-dark">{stage}</span>
        <div className="h-1 flex-1 overflow-hidden rounded-full bg-brand/15">
          <div
            className="h-full rounded-full bg-brand transition-all duration-300"
            style={{ width: step === 1 ? "20%" : step === 2 ? "60%" : "90%" }}
          />
        </div>
        <span className="shrink-0 text-[11px] text-brand-dark tnum">步骤 {step} / 3</span>
      </div>
    );
  }

  if (st.error || build?.error) {
    const msg = humanError(st.error || build?.error || "");
    return (
      <div className="flex shrink-0 items-center gap-3 border-b border-danger/20 bg-danger-soft px-4 py-2">
        <div className="min-w-0 flex-1 text-[12px] leading-relaxed text-danger">
          没能从本机题库生成内容包：{msg}
          {tip ? <span className="ml-2 opacity-80">（{tip}）</span> : null}
        </div>
        {onGoSettings ? (
          <Button size="sm" variant="ghost" onClick={onGoSettings}>去设置导入补丁</Button>
        ) : null}
        <Button size="sm" variant="danger" disabled={busy} onClick={() => void retry()}>
          {busy ? "重试中…" : "重试构建"}
        </Button>
      </div>
    );
  }
  return null;
}

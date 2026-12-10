/* 增量补丁「逐题明细」预览弹窗（5.2.1）
 *
 * 老师在导入前后最关心的三件事：
 *   1) 这次到底动了哪些题 —— 新增 / 删除 / 修改，一条都不能糊过去；
 *   2) 评分点怎么变的 —— 同一位置的评分点改了分值要显示「2.0 分 → 3.0 分」，
 *      不能报成一删一增（那会把老师吓退）；
 *   3) 什么时候生效 —— 一律下课后，弹窗里写明，不让老师以为导完就换了。
 */

import { useMemo, useState } from "react";
import { Badge, Button } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import type { PatchChange, PatchPreview } from "@/lib/apiTeacher";

const TYPE_LABEL: Record<string, string> = {
  word: "Word",
  excel: "Excel",
  ppt: "PPT",
  win: "Windows",
  net: "网络",
  choice: "选择判断",
  single: "单选",
  judge: "判断",
};

const TYPE_TONE: Record<string, string> = {
  word: "border-brand/25 bg-brand-soft text-brand-dark",
  excel: "border-ok/25 bg-ok-soft text-ok",
  ppt: "border-warn/30 bg-warn-soft text-warn",
  win: "border-brand/25 bg-brand-soft text-brand-dark",
  net: "border-brand/25 bg-brand-soft text-brand-dark",
  choice: "border-line bg-card-alt text-ink-sub",
};

function TypeTag({ type }: { type: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-[19px] shrink-0 items-center rounded-[5px] border px-1.5 text-[11px]",
        TYPE_TONE[type] ?? "border-line bg-card-alt text-ink-sub",
      )}
    >
      {TYPE_LABEL[type] ?? type}
    </span>
  );
}

const CHANGE_BADGE: Record<
  PatchChange["change"],
  { tone: "ok" | "danger" | "brand" | "warn"; label: string }
> = {
  add: { tone: "ok", label: "新增题" },
  del: { tone: "danger", label: "整题删除" },
  mod: { tone: "brand", label: "题目修改" },
  score: { tone: "warn", label: "仅评分变化" },
};

type Filter = "all" | "add" | "del" | "mod" | "score";

export default function PatchPreviewDialog({
  preview,
  busy,
  onClose,
  onConfirm,
}: {
  preview: PatchPreview | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const items = preview?.items ?? [];

  const counts = preview?.counts;
  const rows = useMemo(() => {
    if (filter === "all") return items;
    if (filter === "score") {
      return items.filter(
        (it) => it.change === "score" || (it.change === "mod" && it.scores.length > 0),
      );
    }
    return items.filter((it) => it.change === filter);
  }, [items, filter]);

  if (!preview) return null;
  const c = counts!;

  const filters: { key: Filter; label: string }[] = [
    { key: "all", label: `全部 ${preview.total}` },
    { key: "add", label: `新增 ${c.added}` },
    { key: "del", label: `删除 ${c.removed}` },
    { key: "mod", label: `修改 ${c.modified}` },
    {
      key: "score",
      label: `评分变化 ${c.score_added + c.score_removed + c.score_edited}`,
    },
  ];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[rgba(16,22,34,0.42)] p-6"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        className="flex max-h-[92vh] w-[840px] max-w-full flex-col overflow-hidden rounded-[14px] border border-line bg-card shadow-[0_18px_48px_rgba(16,24,40,0.24)]"
      >
        {/* 头 */}
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-3">
          <h2 className="text-[14px] font-semibold">更新预览 · {preview.descriptor.name}</h2>
          <Badge tone="muted">
            增量补丁 {(preview.descriptor.size / 1024 / 1024).toFixed(1)} MB
          </Badge>
          <span className="flex-1" />
          <button type="button"
            onClick={onClose}
            className="rounded-[6px] px-1.5 py-0.5 text-[15px] leading-none text-ink-faint hover:bg-card-alt hover:text-ink"
            aria-label="关闭"
          >
            ✕
          </button>
        </div>

        {/* 步骤 */}
        <div className="flex items-center gap-5 border-b border-line bg-card-alt px-4 py-2">
          {[
            { n: "✓", label: "选包校验", state: "done" },
            { n: "2", label: "逐题明细", state: "on" },
            { n: "3", label: "确认生效", state: "" },
          ].map((s) => (
            <div
              key={s.label}
              className={cn(
                "flex items-center gap-1.5 text-[12px]",
                s.state === "on" && "font-medium text-brand-dark",
                s.state === "done" && "text-ok",
                !s.state && "text-ink-faint",
              )}
            >
              <span
                className={cn(
                  "grid h-[18px] w-[18px] place-items-center rounded-full border text-[10.5px]",
                  s.state === "on" && "border-brand bg-brand text-white",
                  s.state === "done" && "border-ok/30 bg-ok-soft text-ok",
                  !s.state && "border-line-strong bg-card",
                )}
              >
                {s.n}
              </span>
              {s.label}
            </div>
          ))}
        </div>

        {/* 正文 */}
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3.5">
          <div className="mb-2.5 rounded-[8px] border border-brand/25 bg-brand-soft px-3 py-2 text-[11.5px] leading-[1.7] text-ink">
            基线 <code className="rounded bg-card/70 px-1">{preview.descriptor.base_version.slice(0, 14)}…</code>
            {" → "}目标{" "}
            <code className="rounded bg-card/70 px-1">{preview.descriptor.target_version}</code>；
            校验通过（签名、文件清单、评分规则可执行）。
            <span className="font-medium">确认后只保存到本机补丁库，本节课下课后才生效。</span>
          </div>

          <div className="mb-2.5 flex flex-wrap gap-1.5 text-[11.5px]">
            <span className="rounded-[8px] border border-ok/30 bg-ok-soft px-2 py-1 text-ok">
              新增题目 <b>+{c.added}</b>
            </span>
            <span className="rounded-[8px] border border-danger/25 bg-danger-soft px-2 py-1 text-danger">
              删除题目 <b>−{c.removed}</b>
            </span>
            <span className="rounded-[8px] border border-brand/30 bg-brand-soft px-2 py-1 text-brand-dark">
              修改题目 <b>{c.modified}</b>
            </span>
            <span className="rounded-[8px] border border-warn/30 bg-warn-soft px-2 py-1 text-warn">
              评分点 <b>+{c.score_added} / −{c.score_removed} / 改 {c.score_edited}</b>
            </span>
            <span className="rounded-[8px] border border-line bg-card-alt px-2 py-1 text-ink-sub">
              题量{" "}
              <b className="tnum">
                {c.questions_before} → {c.questions_after}
              </b>
            </span>
          </div>

          <div className="mb-2 flex flex-wrap gap-1.5">
            {filters.map((f) => (
              <button
                key={f.key}
                type="button"
                aria-pressed={filter === f.key}
                onClick={() => setFilter(f.key)}
                className={cn(
                  "rounded-full border px-2.5 py-[3px] text-[11.5px]",
                  filter === f.key
                    ? "border-brand bg-brand-soft font-medium text-brand-dark"
                    : "border-line bg-card text-ink-sub hover:bg-card-alt",
                )}
              >
                {f.label}
              </button>
            ))}
          </div>

          {rows.length === 0 ? (
            <div className="py-10 text-center text-[12px] text-ink-faint">这一组没有变更</div>
          ) : (
            <div className="space-y-1.5">
              {rows.map((it) => (
                <ChangeRow key={`${it.qid}-${it.change}`} it={it} />
              ))}
            </div>
          )}

          {preview.truncated > 0 ? (
            <div className="py-2 text-center text-[11.5px] text-ink-faint">
              还有 {preview.truncated} 条变更未列出（导入后会全部生效）
            </div>
          ) : null}
        </div>

        {/* 底 */}
        <div className="flex items-center gap-2 border-t border-line px-4 py-2.5">
          <span className="text-[11.5px] text-ink-faint">
            确认后进入「待生效」，本节课下课后自动切换
          </span>
          <span className="flex-1" />
          <Button size="sm" variant="secondary" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button size="sm" variant="primary" onClick={onConfirm} loading={busy}>
            保存补丁，下课后生效
          </Button>
        </div>
      </div>
    </div>
  );
}

function ChangeRow({ it }: { it: PatchChange }) {
  const meta = CHANGE_BADGE[it.change];
  const plus = it.scores.filter((s) => s.op === "plus").length;
  const minus = it.scores.filter((s) => s.op === "minus").length;
  const edit = it.scores.filter((s) => s.op === "edit").length;
  let scoreBadge = "";
  if (it.change === "add" && it.scores.length > 0) {
    scoreBadge = `${it.scores.length} 个评分点`;
  } else {
    const parts: string[] = [];
    if (plus) parts.push(`+${plus}`);
    if (minus) parts.push(`−${minus}`);
    if (edit) parts.push(`改${edit}`);
    if (parts.length > 0) scoreBadge = `评分点 ${parts.join(" ")}`;
  }

  return (
    <details className="overflow-hidden rounded-[9px] border border-line bg-card">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-2.5 py-2 text-[12px] hover:bg-card-alt [&::-webkit-details-marker]:hidden">
        <TypeTag type={it.type} />
        <span className="font-semibold">{it.code}</span>
        <span className="min-w-0 flex-1 truncate text-ink-sub">{it.title}</span>
        <Badge tone={meta.tone}>
          {meta.label}
          {scoreBadge ? ` · ${scoreBadge}` : ""}
        </Badge>
      </summary>
      <div className="border-t border-dashed border-line bg-card-alt px-2.5 py-2">
        {it.fields.length === 0 && it.scores.length === 0 ? (
          <div className="text-[11.5px] text-ink-faint">
            {it.change === "add" ? "整题新增，无历史版本可比对。" : "整题删除，历史成绩保留在成绩库。"}
          </div>
        ) : null}

        {it.fields.length > 0 ? (
          <div className="space-y-1">
            {it.fields.map((f) => (
              <div key={f.name} className="grid grid-cols-[60px_1fr] gap-2 text-[11.5px]">
                <span className="text-ink-faint">{f.name}</span>
                <span>
                  {f.old ? (
                    <span className="text-danger line-through decoration-danger/50">
                      {f.old}
                    </span>
                  ) : null}
                  {f.old && f.new ? " → " : null}
                  {f.new ? <span className="font-medium text-ok">{f.new}</span> : null}
                </span>
              </div>
            ))}
          </div>
        ) : null}

        {it.scores.length > 0 ? (
          <div className={cn("mt-1.5 border-t border-dashed border-line-strong pt-1.5")}>
            <div className="mb-1 text-[11px] text-ink-faint">
              {it.change === "add" ? "评分点" : it.change === "del" ? "随题删除的评分点" : "评分点变化"}
            </div>
            <ul className="space-y-0.5">
              {it.scores.map((s, i) => (
                <li key={i} className="flex items-center gap-1.5 text-[11.5px]">
                  <span
                    className={cn(
                      "grid h-[14px] w-[14px] shrink-0 place-items-center rounded-[4px] text-[10px] font-bold",
                      s.op === "plus" && "bg-ok-soft text-ok",
                      s.op === "minus" && "bg-danger-soft text-danger",
                      s.op === "edit" && "bg-warn-soft text-warn",
                    )}
                  >
                    {s.op === "plus" ? "+" : s.op === "minus" ? "−" : "~"}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{s.text}</span>
                  <span className="shrink-0 text-[11px] text-ink-faint">
                    {s.op === "edit" && s.from && s.to
                      ? `${s.from} → ${s.to}`
                      : s.to || s.from}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </details>
  );
}

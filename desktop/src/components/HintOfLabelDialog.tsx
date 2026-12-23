/* 热点 → 操作提示（7.1.0 · 打通「题库→判分明细→评分规则→错题→学情热点→操作提示」的最后一节）
 *
 * 学情页说"这个考点弱"，老师下一步必然问"那这个操作到底怎么做"。
 * 以前这一步是断的：热点只有一个考点名，提示在学生端做题时才看得到。
 * 这里按考点名把题库 hints.json 里的标准路径拉出来——**和学生看到的是同一条数据**，
 * 不做第二份文案，避免"老师讲的"和"提示教的"两套话。
 *
 * 同名路径在多题出现时合并成一条并标出现次数，老师一眼能看出这是"高频考点"。
 */

import { useCallback, useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { Badge, Button } from "@/components/ui/kit";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { HintPathRow } from "@/lib/apiTeacher";

const SUBJECT_SHORT: Record<string, string> = {
  word: "Word",
  excel: "Excel",
  ppt: "PPT",
  win: "Win",
  net: "Net",
};

export default function HintOfLabelDialog({
  label,
  onClose,
}: {
  label: string;
  onClose: () => void;
}) {
  const [rows, setRows] = useState<HintPathRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const d = await teacherApi.diagnosisHint(label);
      setRows(d.paths || []);
      setTotal(d.total || 0);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [label]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Modal title={`操作提示 · ${label}`} onClose={onClose} width={720}>
      <div className="space-y-3">
        <div className="text-[12px] text-ink-sub">
          下面这条路径就是学生在做题时点「操作提示」看到的内容，按 Office 2010 中文版菜单写。
          {total > 0 ? `「${label}」在全题库共 ${total} 个评分点。` : ""}
        </div>

        {loading ? (
          <div className="py-8 text-center text-[12px] text-ink-faint">读取中…</div>
        ) : err ? (
          <div className="rounded-[10px] border border-danger/30 bg-danger/5 px-3 py-2 text-[12px] text-danger">
            {err}
            <button type="button" onClick={() => void load()} className="ml-2 underline">
              重试
            </button>
          </div>
        ) : rows.length === 0 ? (
          <div className="py-8 text-center text-[12px] text-ink-faint">
            题库里没有考点名为「{label}」的提示。可能是模块名（多个考点的归类），请在热点表里选具体考点。
          </div>
        ) : (
          <div className="space-y-2">
            {rows.map((r) => (
              <div key={r.path} className="rounded-[10px] border border-line bg-card px-3 py-2.5">
                <div className="flex items-center gap-2">
                  <Badge tone="brand">{SUBJECT_SHORT[r.subject] || r.subject || "题"}</Badge>
                  <span className="text-[11px] text-ink-faint">
                    {r.count > 1 ? `出现在 ${r.count} 道题` : "出现在 1 道题"} · 例 {r.codes.slice(0, 3).join(" / ")}
                  </span>
                  {r.prop ? (
                    <span className="ml-auto text-[10px] tabular-nums text-ink-faint">算子 {r.prop}</span>
                  ) : null}
                </div>
                <div className="mt-1.5 text-[13px] leading-6 text-ink">{r.path}</div>
                {r.sub ? (
                  <div className="mt-1 text-[11px] leading-5 text-ink-faint">题面：{r.sub}</div>
                ) : null}
              </div>
            ))}
          </div>
        )}

        <div className="flex justify-end">
          <Button variant="outline" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </Modal>
  );
}

import { useMemo } from "react";
import { useDraft } from "@/components/ui/feedback";
import Modal from "@/components/Modal";
import { Button } from "@/components/ui/kit";
import { cn } from "@/lib/cn";

/* 「请教老师」弹窗（3.x src/ui_qt/mainwin.py _ask_help 的 4.0 版）。

   3.x 的原文与规则：
   · 标题「请教老师」，副标题「把你在哪道题上卡住了告诉老师，老师会看到并回复你。」；
   · 班级姓名只读展示（蓝底小标签）；
   · 「请教题目：」必选，默认选中当前正在看的那道题；
   · 列表项写法「题号（科目）」，例如 301001（Word）；
   · 按钮「发送请教」/「取消」；没选题时提示「请先选择你要请教的题目。」。

   ★ 4.0 的改动：题目从**平铺下拉**改成**树状两栏**（左=科目，右=该科目题目）。
     原因：题库有 355 道题，平铺下来要滚几百屏才能找到那道（用户反馈）。
     3.x 的 QComboBox 也有同样的毛病，这是 4.0 主动做的改进。 */

export type HelpQuestion = { id: number; title: string };
export type HelpGroup = { key: string; name: string; questions: HelpQuestion[] };

/* 5.6.0：与 StudentMain 共用 tokens.css 的 --color-subj-*（唯一真源） */
const SUBJ_COLOR: Record<string, string> = {
  word: "var(--color-subj-word)", excel: "var(--color-subj-excel)",
  ppt: "var(--color-subj-ppt)", win: "var(--color-subj-win)",
  net: "var(--color-subj-net)", single: "var(--color-subj-single)",
  judge: "var(--color-subj-judge)",
};

export default function HelpDialog({
  klass,
  student,
  groups,
  currentId,
  busy,
  error,
  onSubmit,
  onCancel,
}: {
  klass: string;
  student: string;
  groups: HelpGroup[];
  currentId?: number | null;
  busy?: boolean;
  error?: string | null;
  onSubmit: (qid: number, label: string) => void;
  onCancel: () => void;
}) {
  /** 默认落在当前正在看的那道题所在的科目上（没有就第一科） */
  const initialSubject = useMemo(() => {
    for (const g of groups) {
      for (const q of g.questions) if (q.id === currentId) return g.key;
    }
    return groups[0]?.key ?? "";
  }, [groups, currentId]);

  /* 2026-11-12：草稿自动保存。关掉再开，科目 / 已选题 / 搜索词都还在。 */
  const [draft, setDraft, clearDraft] = useDraft("help", {
    subject: initialSubject,
    qid: currentId
      ? String(currentId)
      : groups[0]?.questions[0]
        ? String(groups[0].questions[0].id)
        : "",
    kw: "",
    touched: false as boolean,
  });
  const subject = draft.subject;
  const qid = draft.qid;
  const kw = draft.kw;
  const touched = draft.touched;
  const setSubject = (v: string) => setDraft((d) => ({ ...d, subject: v }));
  const setQid = (v: string) => setDraft((d) => ({ ...d, qid: v }));
  const setKw = (v: string) => setDraft((d) => ({ ...d, kw: v }));
  const setTouched = (v: boolean) => setDraft((d) => ({ ...d, touched: v }));

  const cur = groups.find((g) => g.key === subject) ?? groups[0];
  const list = useMemo(() => {
    const t = kw.trim().toLowerCase();
    const src = cur?.questions ?? [];
    if (!t) return src;
    return src.filter(
      (q) => String(q.id).includes(t) || q.title.toLowerCase().includes(t),
    );
  }, [cur, kw]);

  const label = useMemo(() => {
    for (const g of groups) {
      for (const q of g.questions) if (String(q.id) === qid) return `${q.id}（${g.name}）`;
    }
    return "";
  }, [groups, qid]);

  const submit = () => {
    setTouched(true);
    if (!qid) return;
    onSubmit(Number(qid), label);
    clearDraft();
  };

  return (
    <Modal
      title="请教老师"
      subtitle="把你在哪道题上卡住了告诉老师，老师会看到并回复你。"
      width={620}
      onClose={onCancel}
      footer={
        <>
          <Button variant="ghost" disabled={busy} onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="primary"
            className="ml-auto"
            disabled={busy || !qid}
            onClick={submit}
          >
            {busy ? "正在发送…" : "发送请教"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {/* 班级姓名：只读展示（3.x 就是这么显示的） */}
        <div className="rounded-[8px] bg-brand-soft px-3 py-2 text-[13px] font-semibold text-brand-dark">
          {klass || "—"}&nbsp;&nbsp;{student || "—"}
        </div>

        <div className="text-[13px] text-ink">请教题目：</div>

        {/* 树：左=科目，右=该科目的题目（可搜索） */}
        <div className="flex h-[240px] overflow-hidden rounded-[8px] border border-line">
          <div className="w-[116px] shrink-0 overflow-y-auto border-r border-line bg-card-alt py-1">
            {groups.map((g) => (
              <button type="button"
                key={g.key}
                onClick={() => {
                  setSubject(g.key);
                  setKw("");
                  const first = g.questions[0];
                  if (first) setQid(String(first.id));
                  setTouched(false);
                }}
                className={cn(
                  "flex w-full items-center gap-1.5 px-2 py-1.5 text-left text-[13px] transition-colors",
                  subject === g.key
                    ? "bg-brand-soft font-medium text-brand-dark"
                    : "text-ink-sub hover:bg-card",
                )}
              >
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ background: SUBJ_COLOR[g.key] ?? "#8a93a5" }}
                />
                <span className="truncate">{g.name}</span>
                <span className="tnum ml-auto shrink-0 text-[11px] text-ink-faint">
                  {g.questions.length}
                </span>
              </button>
            ))}
          </div>

          <div className="flex min-w-0 flex-1 flex-col">
            <div className="border-b border-line p-2">
              <input
                value={kw}
                onChange={(e) => setKw(e.target.value)}
                placeholder={`在「${cur?.name ?? ""}」里搜题号/关键词`}
                className="h-8 w-full rounded-[8px] border border-line bg-card px-2.5 text-[13px] text-ink outline-none placeholder:text-ink-faint focus:border-brand/50"
              />
            </div>
            <div className="thin-scroll min-h-0 flex-1 overflow-y-auto p-1.5">
              {list.length === 0 && (
                <div className="px-2 py-6 text-center text-[12px] text-ink-faint">
                  没有匹配的题目
                </div>
              )}
              {list.map((q) => (
                <button type="button"
                  key={q.id}
                  onClick={() => {
                    setQid(String(q.id));
                    setTouched(false);
                  }}
                  className={cn(
                    "flex w-full items-start gap-2 rounded-[8px] px-2 py-1.5 text-left text-[13px] transition-colors",
                    qid === String(q.id)
                      ? "bg-brand-soft font-medium text-ink"
                      : "text-ink hover:bg-card-alt",
                  )}
                >
                  {/* ★ 题号是题树里**唯一的标识**（题面文字不显示），
                     所以要显眼：13px 半粗 + 深墨色；选中时用品牌色。 */}
                  <span
                    className={cn(
                      "tnum shrink-0 text-[13px] font-semibold",
                      qid === String(q.id) ? "text-brand" : "text-ink",
                    )}
                  >
                    {q.id}
                  </span>
                  {/* ★ 题面文字**不显示**（用户要求：题树里只要 ID）。 */}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="text-[12px] text-ink-faint">
          已选：{label || "（还没选）"}
        </div>

        {(touched && !qid) || error ? (
          <div className="rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] leading-6 text-ink">
            {error || "请先选择你要请教的题目。"}
          </div>
        ) : null}
      </div>
    </Modal>
  );
}

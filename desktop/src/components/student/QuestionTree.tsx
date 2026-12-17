/* 左栏：题库树（5.9.0 P1 · 从 StudentMain 的渲染层搬出）
 *
 * 三条口径写原处，搬过来别丢：
 *   ① 题树里**只显示题号**，不显示题面文字 —— 题干几十字，树里只占位置、看不出区别；
 *      题号是唯一标识，所以 13px 半粗 + 深墨色，选中时用品牌色。
 *   ② 右侧成绩列是 3.x 题库树的同一列（做过才有），满分绿、未满分红。
 *   ③ 讲题模式多出两种复选框：整组（三态 ✓/－）与单题，与 3.x 的父项/子项复选框同语义。
 */
import { Card } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { subjColor } from "@/lib/subject";
import { cn } from "@/lib/cn";

export type TreeGroup = {
  key: string;
  name: string;
  count: number;
  questions: { id: number; title: string; best?: number | null }[];
};

export default function QuestionTree({
  total,
  term,
  onTerm,
  loading,
  groups,
  openKeys,
  onToggle,
  sel,
  onSelect,
  isTeach,
  picked,
  onTogglePick,
  onToggleGroup,
}: {
  total: number;
  term: string;
  onTerm: (v: string) => void;
  loading: boolean;
  groups: TreeGroup[];
  openKeys: string[];
  /** 展开 / 折叠某个科目 */
  onToggle: (key: string) => void;
  sel: number | null;
  onSelect: (id: number) => void;
  isTeach: boolean;
  /** 讲题多选：已勾的题号 */
  picked: number[];
  onTogglePick: (id: number) => void;
  onToggleGroup: (ids: number[]) => void;
}) {
  return (
    <Card className="flex w-[286px] shrink-0 flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-line px-3 py-2.5">
        <span className="text-[13px] font-semibold">题库</span>
        <span className="tnum text-[12px] text-ink-faint">共 {total} 题</span>
        <input
          value={term}
          onChange={(e) => onTerm(e.target.value)}
          placeholder="搜索题号/关键词"
          className="ml-auto h-7 w-[112px] rounded-[8px] border border-line bg-bg px-2 text-[12px] outline-none placeholder:text-ink-faint focus:border-brand/50"
        />
      </div>

      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {loading && (
          <div className="space-y-2 p-2">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="h-6 animate-pulse rounded bg-card-alt" />
            ))}
          </div>
        )}

        {!loading && groups.length === 0 && (
          <Empty
            compact
            title={term ? "没有匹配的题目" : "题库里还没有题目"}
            hint={
              term
                ? "换个关键词，或清空搜索框看全部科目"
                : "把上级下发的题库文件夹放进安装目录「题库」，重启软件即可"
            }
          />
        )}

        {groups.map((g) => {
          const color = subjColor(g.key);
          const opened = term.trim() !== "" || openKeys.includes(g.key);
          /* 讲题多选：整组勾选 / 半选（与 3.x 的父项三态复选框同语义） */
          const groupIds = g.questions.map((q) => q.id);
          const allPicked = groupIds.length > 0 && groupIds.every((i) => picked.includes(i));
          const somePicked = !allPicked && groupIds.some((i) => picked.includes(i));
          return (
            <div key={g.key} className="mb-1">
              <button
                type="button"
                onClick={() => onToggle(g.key)}
                className={cn(
                  "flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left",
                  opened ? "bg-card-alt" : "hover:bg-card-alt",
                )}
              >
                <span className="h-3.5 w-1 rounded-full" style={{ background: color.main }} />
                <span className="text-[13px] font-medium">{g.name}</span>
                {/* 讲题模式：整组勾选（半选显示横杠），与 3.x 的父项复选框一致 */}
                {isTeach && (
                  <span
                    role="checkbox"
                    aria-checked={allPicked ? "true" : somePicked ? "mixed" : "false"}
                    title={allPicked ? "取消勾选本组" : "勾选本组全部题目"}
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleGroup(groupIds);
                    }}
                    className={cn(
                      "ml-auto flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[4px] border text-[11px] leading-none",
                      allPicked
                        ? "border-brand bg-brand text-white"
                        : somePicked
                          ? "border-brand bg-brand/15 text-brand"
                          : "border-line-strong bg-card text-transparent",
                    )}
                  >
                    {allPicked ? "✓" : somePicked ? "－" : "✓"}
                  </span>
                )}
                <span className={cn("tnum text-[12px] text-ink-faint", !isTeach && "ml-auto")}>
                  {g.count}
                </span>
                <span className="w-3 text-center text-[11px] text-ink-faint">
                  {opened ? "▾" : "▸"}
                </span>
              </button>

              {opened && (
                <div className="anim-fade-in mt-1 space-y-0.5 pl-3">
                  {g.questions.map((q) => (
                    <button
                      type="button"
                      key={q.id}
                      onClick={() => onSelect(q.id)}
                      className={cn(
                        "flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left transition-colors",
                        sel === q.id ? "bg-brand-soft ring-1 ring-brand/25" : "hover:bg-card-alt",
                      )}
                    >
                      {/* 讲题模式：单选勾选（点方框只勾选，不动"当前打开"） */}
                      {isTeach && (
                        <span
                          role="checkbox"
                          aria-checked={picked.includes(q.id) ? "true" : "false"}
                          title="勾选这道题（可多选，一次下发多道）"
                          onClick={(e) => {
                            e.stopPropagation();
                            onTogglePick(q.id);
                          }}
                          className={cn(
                            "flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[4px] border text-[11px] leading-none transition-colors",
                            picked.includes(q.id)
                              ? "border-brand bg-brand text-white"
                              : "border-line-strong bg-card text-transparent",
                          )}
                        >
                          ✓
                        </span>
                      )}
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full"
                        style={{ background: sel === q.id ? color.main : "var(--color-line-strong)" }}
                      />
                      <span
                        className={cn(
                          "tnum shrink-0 text-[13px] font-semibold",
                          sel === q.id ? "text-brand" : "text-ink",
                        )}
                      >
                        {q.id}
                      </span>
                      {/* 成绩列：3.x 题库树右列就是这个百分比（做过才有） */}
                      {q.best != null && (
                        <span
                          className={cn(
                            "tnum ml-auto shrink-0 text-[11px] font-medium",
                            q.best >= 1 ? "text-ok" : "text-danger",
                          )}
                          title={
                            q.best >= 1
                              ? "本题做过，得分率 100%（满分）"
                              : "本题做过，最高得分率 " + Math.round(q.best * 100) + "%（未满分）"
                          }
                        >
                          {Math.round(q.best * 100)}%
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Card>
  );
}
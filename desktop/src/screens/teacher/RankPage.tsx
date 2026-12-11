/* 排名页（矩阵 C11）。
 *
 * 3.x 的 _build_rank：按题看这个班谁分高谁分低，谁最慢。
 * 维度：得分 / 用时；**得分相同比用时，用时也完全相同才并列**。
 */

import { useEffect, useMemo, useState } from "react";
import { Card, Select } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi, type TeacherFilter } from "@/lib/teacherApi";
import type { TeacherQuestion, TeacherRankItem } from "@/lib/apiTeacher";

export default function RankPage({
  filter,
  klass = "",
}: {
  filter: TeacherFilter;
  /** 下发到哪个班；空 = 全部班（3.x 的 assign_set 里 klass 为空即全体） */
  klass?: string;
}) {
  const [questions, setQuestions] = useState<TeacherQuestion[]>([]);
  const [qid, setQid] = useState<number | null>(null);
  const [items, setItems] = useState<TeacherRankItem[]>([]);
  const [by, setBy] = useState<"score" | "seconds">("score");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  /* ★ 4.2.1：「结束下发」不再放这里 —— 它挪到了教师端顶栏（全局可见）。
     原因：这里只在**进入页面时**读一次下发状态，老师从讲题窗口下发后
     回到本页（页面没卸载）就看不到按钮，反过来结束之后按钮又不会消失。
     顶栏那处跟着 5 秒轮询刷新，位置固定、任何时候都能按。 */

  /* 题目清单 */
  useEffect(() => {
    (async () => {
      try {
        const r = await teacherApi.questions(filter);
        const items = r.items ?? [];
        setQuestions(items);
        setErr(null);
        /* ★ 自动选中**提交最多**的那道题（矩阵 C11）。
           老师点进排名页就是想看"哪道题最糟" —— 让他先自己挑一道题
           才能看到内容，等于多一道没必要的门槛。
           选提交最多的那道：它正是最值得讲的那道。 */
        setQid((cur) => {
          if (cur !== null && items.some((q) => q.qid === cur)) return cur;
          if (!items.length) return null;
          const top = items.reduce((a, b) => ((b.n ?? 0) > (a.n ?? 0) ? b : a));
          return top.qid;
        });
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "读不到题目清单");
      } finally {
        setLoading(false);
      }
    })();
  }, [filter]);

  /* 选了题就拉排名 */
  useEffect(() => {
    if (qid === null) {
      setItems([]);
      return;
    }
    (async () => {
      try {
        const r = await teacherApi.rank(qid, filter);
        setItems(r.items ?? []);
        setErr(null);
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "读不到排名");
      }
    })();
  }, [qid, filter]);

  /* 名次：得分降序；**同分时用时短的靠前**（只有分数与用时都相同才并列） */
  const ranked = useMemo(() => {
    const arr = items.slice();
    arr.sort((a, b) =>
      by === "score"
        ? // 同分 → 比用时；分与时都相同 → 按姓名兜底，保证刷新时行序不跳
          b.score - a.score ||
          a.seconds - b.seconds ||
          a.student.localeCompare(b.student, "zh")
        : a.seconds - b.seconds ||
          b.score - a.score ||
          a.student.localeCompare(b.student, "zh"),
    );
    // ★ 名次规则（2026-11 机房二次反馈）：
    //   ① 得分高者靠前；得分相同则用时短者靠前 —— 所以"全对 5 秒"必然是第 1，
    //      "全对 6 秒"是第 2，不能都算第 1；
    //   ② **只有"得分 + 用时"都完全一致才算真并列**（同名次，下一名跳号）。
    //   之前名次算对了，但渲染时仍用"分数相同"来加"并列"两字，
    //   于是 10/10 的一整列全显示成"并列 2 / 并列 3…" —— 名次号看着像并列。
    //   现在把"是否真并列"算进数据里（tied），渲染只看这个标记。
    const rows: (TeacherRankItem & { rank: number; tied: boolean; key: string })[] = [];
    let lastKey = "";
    let lastRank = 0;
    arr.forEach((it, i) => {
      const key = `${it.score}|${it.seconds}`; // 同分且同用时 = 同一个名次
      if (i > 0 && key === lastKey) {
        lastRank = rows[i - 1].rank; // 与上一行完全一致 → 同名次
      } else {
        lastRank = i + 1; // 名次按"位次"给：1,2,3…；并列后跳号（1,2,2,4）
        lastKey = key;
      }
      rows.push({ ...it, rank: lastRank, tied: false, key });
    });
    // 真并列 = 与**前一行或后一行**完全同分同用时（两人并列时两行都要标）
    return rows.map((it, i) => ({
      ...it,
      tied: (i > 0 && rows[i - 1].key === it.key) ||
            (i + 1 < rows.length && rows[i + 1].key === it.key),
    }));
  }, [items, by]);

  if (loading) {
    return (
      <div className="py-16 text-center text-[13px] text-ink-faint">正在读取…</div>
    );
  }

  if (questions.length === 0) {
    return (
      <Empty
        title="还没有学生交卷，暂时没有可排名的题"
        hint="学生在题库里做完题点「评分上报」后，这里会出现题目清单"
      />
    );
  }

  return (
    <>
      <div className="mb-3 flex items-center gap-2">
        <span className="text-[13px] text-ink-sub">按题排名</span>
        <Select
          value={qid === null ? "" : String(qid)}
          onChange={(v) => setQid(v ? Number(v) : null)}
          placeholder="选择题目"
          ariaLabel="选择要排名的题目"
          options={questions.map((q) => ({
            value: String(q.qid),
            // ★ 题面文字**不显示**（用户要求：选题控件里只要 ID）。
            label: String(q.qid),
          }))}
          className="w-[320px]"
        />
        <div className="flex overflow-hidden rounded-[8px] border border-line">
          <button
            type="button"
            aria-pressed={by === "score"}
            onClick={() => setBy("score")}
            className={cn(
              "px-2.5 py-1.5 text-[12px] font-medium",
              by === "score" ? "bg-brand-soft text-brand-dark" : "bg-card text-ink-sub",
            )}
          >
            按得分
          </button>
          <button
            type="button"
            aria-pressed={by === "seconds"}
            onClick={() => setBy("seconds")}
            className={cn(
              "px-2.5 py-1.5 text-[12px] font-medium",
              by === "seconds" ? "bg-brand-soft text-brand-dark" : "bg-card text-ink-sub",
            )}
          >
            按用时
          </button>
        </div>
        <span className="ml-auto text-[13px] font-medium text-ink-sub">
          {qid === null ? "先选一道题" : `${ranked.length} 人参与`}
        </span>
      </div>

      {err ? (
        <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] text-danger">
          {err}
        </div>
      ) : null}

      {qid !== null && ranked.length === 0 ? (
        <Empty compact title="这道题还没有人交卷" />
      ) : null}

      {ranked.length > 0 ? (
        <Card className="overflow-hidden">
          {/* ★ 5.8.3 审查修复：6 列表格加横向滚动兜底，窄窗口不再挤压换行 */}
          <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-[13px]">
            <thead>
              <tr className="border-b border-line bg-card-alt text-left text-[12px] text-ink-sub">
                <th className="w-[64px] px-3 py-2 font-medium">名次</th>
                <th className="w-[88px] px-3 py-2 font-medium">班级</th>
                <th className="px-3 py-2 font-medium">姓名</th>
                <th className="px-3 py-2 text-right font-medium">得分</th>
                <th className="px-3 py-2 text-right font-medium">用时</th>
                <th className="px-3 py-2 text-right font-medium">交卷时间</th>
              </tr>
            </thead>
            <tbody>
              {ranked.map((r, i) => {
                const full = r.total > 0 && r.score >= r.total;
                return (
                  <tr
                    key={`${r.klass}-${r.student}-${i}`}
                    className={cn(
                      "border-b border-line last:border-b-0",
                      i % 2 === 1 ? "bg-card-alt" : "",
                    )}
                  >
                    <td className="tnum px-3 py-1.5">
                      {r.tied ? (
                        <span className="text-ink-faint">并列 {r.rank}</span>
                      ) : (
                        r.rank
                      )}
                    </td>
                    <td className="tnum px-3 py-1.5 text-ink-sub">{r.klass}</td>
                    <td className="px-3 py-1.5">{r.student}</td>
                    <td
                      className={cn(
                        "tnum px-3 py-1.5 text-right font-medium",
                        full ? "text-ok" : "",
                      )}
                    >
                      {r.score}
                      <span className="text-[11px] font-normal text-ink-faint">/{r.total}</span>
                    </td>
                    <td className="tnum px-3 py-1.5 text-right text-ink-sub">
                      {fmtDur(r.seconds)}
                    </td>
                    <td className="tnum px-3 py-1.5 text-right text-ink-faint">
                      {fmtTime(r.ts)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        </Card>
      ) : null}
    </>
  );
}

function fmtDur(sec: number): string {
  if (!sec) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function fmtTime(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

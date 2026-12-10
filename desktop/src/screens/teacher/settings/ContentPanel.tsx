/* 设置页 · 题库与判分（5.4.0 重写）
 *
 * ★ 架构变更说明（老师能看懂的话）：
 *   5.2.0 曾把题库与判分搬到教师端（学生端瘦壳 + 教师端集中判分），
 *   2026-12-10 课堂上出现「全班同时评分 → 全班不能评分 / 不能结束下发」的故障，
 *   根因是 20 台机同时挤教师端一条成绩库连接。
 *   5.4.0 起题库与判分回到**每台学生机本机**：学生端安装包自带题库与判分算子，
 *   做一题、判一题都在自己机器上完成，只有成绩通过 19100 报给教师端。
 *
 * 所以这个面板不再有「内容包 / 版本历史 / 增量补丁 / 判分题型开关」，
 * 只回答老师三个问题：
 *   1) 本机题库读出来没有（题库名 / 题数 / 题型分布）；
 *   2) 读不出来怎么办（题库路径 + 重新读取）；
 *   3) 换题库怎么换（重装学生端 / 替换安装目录下的「题库」后点重新读取）。
 */

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import { Alert } from "@/components/ui/feedback";
import { ApiError, api } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { BankInfo } from "@/lib/api";

/** 题型展示顺序与中文名（与题目树左栏口径一致）。 */
const SUBJECTS: { key: keyof BankInfo["stats"]; label: string }[] = [
  { key: "word", label: "Word" },
  { key: "excel", label: "Excel" },
  { key: "ppt", label: "PPT" },
  { key: "win", label: "Windows" },
  { key: "net", label: "网络" },
  { key: "single", label: "单选" },
  { key: "judge", label: "判断" },
];

export default function ContentPanel() {
  const [bank, setBank] = useState<BankInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const h = await api.health();
      setBank(h.bank);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读取题库状态失败");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const reload = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await teacherApi.bankReload();
      setMsg(r.message || "已重新读取题库");
      await load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "重新读取失败，请确认题库文件完整");
    } finally {
      setBusy(false);
    }
  };

  const loaded = !!bank?.loaded;
  const total = bank?.total ?? 0;
  const stats = bank?.stats;

  return (
    <div className="flex flex-col gap-4">
      {err ? <Alert tone="danger" title="题库读取失败">{err}</Alert> : null}
      {msg ? <Alert tone="ok" title="已更新">{msg}</Alert> : null}

      <Card className="px-4 py-3.5">
        <div className="mb-1 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">本机题库</h3>
          <span className="flex-1" />
          <Badge tone={loaded ? "ok" : "danger"}>
            {loaded ? `已就绪 · ${total} 题` : "未加载"}
          </Badge>
        </div>
        <p className="mb-3 text-[11.5px] leading-[1.7] text-ink-faint">
          学生端安装包自带题库与判分规则；这里显示的是教师机自己这份。
        </p>

        <div className="grid grid-cols-3 gap-3">
          <Metric k="题库名" v={bank?.name || "—"} small />
          <Metric k="题量" v={loaded ? String(total) : "0"} />
          <Metric k="读取耗时" v={bank ? `${bank.load_ms} ms` : "—"} />
        </div>

        <div className="mt-3 rounded-[8px] border border-line bg-card-alt px-3 py-2.5">
          <div className="text-[11px] text-ink-faint">题库位置</div>
          <div className="mt-1 break-all font-mono text-[11.5px] text-ink-sub">
            {bank?.path || "—"}
          </div>
        </div>

        {loaded ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {SUBJECTS.map((s) => {
              const n = Number(stats?.[s.key] ?? 0);
              return (
                <span
                  key={String(s.key)}
                  className={
                    n > 0
                      ? "rounded-full border border-ok/30 bg-ok-soft px-2.5 py-0.5 text-[11px] text-ok"
                      : "rounded-full border border-line-strong px-2.5 py-0.5 text-[11px] text-ink-faint"
                  }
                  title={`${s.label}：${n} 题`}
                >
                  {s.label} {n}
                </span>
              );
            })}
          </div>
        ) : (
          <div className="mt-3 rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[11.5px] leading-[1.7] text-warn">
            {bank?.message ||
              "题库目录里没找到 question.mdb。请检查安装目录下的「题库」文件夹是否完整。"}
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void reload()}>
            {busy ? "读取中…" : "重新读取题库"}
          </Button>
          <span className="text-[11px] text-ink-faint">
            替换了题库文件后点这里，不用重启软件。
          </span>
        </div>
      </Card>

      <Card className="px-4 py-3.5">
        <h3 className="mb-1 text-[13px] font-semibold">判分在哪台机器上算</h3>
        <p className="mb-2.5 text-[11.5px] text-ink-faint">这决定了换题库时要不要动学生端</p>
        <div className="flex flex-col gap-2 text-[12px] leading-[1.75] text-ink-sub">
          <p>
            <b className="text-ink">判分在学生机上完成。</b>
            每台学生端安装包都自带题库与评分算子，学生点「评分」后在本机算出得分，
            再把成绩通过 19100 报给教师端。教师端只存成绩、做统计，不参与判分。
          </p>
          <p>
            <b className="text-ink">好处：</b>全班同时评分不会再互相排队，
            也不会出现「一台机器卡住、全班都不能评分」。
          </p>
          <p>
            <b className="text-ink">换题库要注意：</b>题库随学生端安装包走。
            换题后需要给每台学生机重装学生端，或把新的「题库」文件夹复制到学生机安装目录后，
            让学生端点一次「重新读取题库」。
          </p>
        </div>
      </Card>
    </div>
  );
}

function Metric({ k, v, small }: { k: string; v: string; small?: boolean }) {
  return (
    <div className="rounded-[8px] border border-line bg-card px-3 py-2.5">
      <div className="text-[11px] text-ink-faint">{k}</div>
      <div
        className={
          small
            ? "mt-1 truncate text-[12px] text-ink"
            : "mt-1 truncate text-[15px] font-semibold text-ink tnum"
        }
        title={v}
      >
        {v}
      </div>
    </div>
  );
}

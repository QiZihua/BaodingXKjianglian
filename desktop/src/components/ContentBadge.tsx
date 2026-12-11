/* 教师端顶栏「本机题库状态」徽标（5.4.0）
 *
 * ★ 为什么重写：5.2.0 的徽标读的是教师端内容服务（content_status），
 *   显示「内容包构建进度」，配套「学生端远程拉题库 + 教师端集中判分」。
 *   5.4.0 判分与题库回到学生端本机，内容服务整体下线 —— 但老师仍然需要
 *   一眼看出「这台机器的题库读出来没有」，所以徽标保留、数据源换成 /health。
 *
 *   · 已加载 → 绿胶囊 + 题数，悬停看题库名与路径；
 *   · 未加载 → 红胶囊 + 人话原因（题库目录缺 question.mdb / 读取失败）。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/kit";
import { CheckIcon } from "@/components/icons";
import { cn } from "@/lib/cn";
import { api } from "@/lib/api";
import type { BankInfo } from "@/lib/api";

const GAP_MS = 5000;

/** 把内核错误信息翻成老师看得懂的话（不暴露 Python 异常类名）。 */
function humanError(err: string): string {
  const s = err || "";
  if (/question\.mdb|没有可用题库|找不到题库|未找到题库/.test(s))
    return "题库目录里找不到 question.mdb，请检查安装目录下的「题库」文件夹是否完整。";
  if (/Access|odbc|driver/i.test(s))
    return "读取题库失败：题库转储 data/bankcache 可能缺失，请重装或联系管理员。";
  if (/读取题库失败/.test(s)) return s.replace(/^读取题库失败：/, "");
  return s || "题库未加载，请到「设置 → 题库与判分」查看原因。";
}

export default function ContentBadge() {
  const [bank, setBank] = useState<BankInfo | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const h = await api.health();
      if (alive.current) setBank(h.bank);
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

  // 内核未返回：不显示徽标，避免误导
  if (!bank) return null;

  if (bank.loaded) {
    return (
      <Badge
        tone="ok"
        className="shrink-0"
        tooltipSide="bottom"
        tooltipAlign="end"
        title={`题库已就绪：${bank.total} 题\n题库：${bank.name || "—"}\n位置：${bank.path}\n判分在每台学生机本机完成`}
      >
        <CheckIcon className="h-3.5 w-3.5" />
        题库已就绪 · {bank.total} 题
      </Badge>
    );
  }

  return (
    <Badge
      tone="danger"
      className="shrink-0"
      title={humanError(bank.message || "")}
      tooltipSide="bottom"
      tooltipAlign="end"
    >
      <span className="h-1.5 w-1.5 rounded-full bg-danger" />
      题库未加载
    </Badge>
  );
}

/** 顶栏下方的题型分布条：常驻一行，点题量最直观。
 *
 *  ★ 5.4.0：不再是「内容包构建进度」，就是本机题库各题型有多少题。
 *    题库没加载时才显示错误条（带原因），加载正常时不占高度以外的空间。
 */
export function ContentDetailBar({
  onGoSettings,
  showStats = true,
}: {
  onGoSettings?: () => void;
  /** ★ 2026-12-11：题型统计只在"正在上课"的页面显示。
   *  设置页/宠物页顶着一行题库数量纯属噪声（它一学期都不变）。
   *  注意：**加载失败的红条不受此开关影响** —— 那是在设置页最需要看到的。 */
  showStats?: boolean;
}) {
  const [bank, setBank] = useState<BankInfo | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const h = await api.health();
      if (alive.current) setBank(h.bank);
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

  if (!bank) return null;

  if (!bank.loaded) {
    return (
      <div className="flex shrink-0 items-center gap-3 border-b border-danger/20 bg-danger-soft px-4 py-2">
        <div className="min-w-0 flex-1 text-[12px] leading-relaxed text-danger">
          本机题库没能加载：{humanError(bank.message || "")}
        </div>
        {onGoSettings ? (
          <button
            type="button"
            onClick={onGoSettings}
            className="shrink-0 rounded-md border border-danger/30 px-2.5 py-1 text-[12px] text-danger hover:bg-danger/10"
          >
            去设置查看
          </button>
        ) : null}
      </div>
    );
  }

  const items: { key: keyof BankInfo["stats"]; label: string }[] = [
    { key: "word", label: "Word" },
    { key: "excel", label: "Excel" },
    { key: "ppt", label: "PPT" },
    { key: "win", label: "Windows" },
    { key: "net", label: "网络" },
    { key: "single", label: "单选" },
    { key: "judge", label: "判断" },
  ];
  // ★ 2026-12-11 视觉审查：题库题型分布**不再常驻一行**。
  //   原来的做法是 7 个绿色胶囊横排，占掉 32px 高度，但：
  //   ① 题型题量是整个学期不变的数据，不是课堂实时状态；
  //   ② 7 个全用「成功绿」，把绿色语义稀释成普通信息色；
  //   ③ 总数与顶栏「题库已就绪 · N 题」完全重复。
  //   现在收成顶栏徽标的一个悬浮明细：不占高度，需要时看得到。
  if (!showStats) return null;
  return (
    <div
      title={items
        .map((t) => `${t.label} ${Number(bank.stats?.[t.key] ?? 0)} 题`)
        .join(" · ")}
      className="flex h-8 shrink-0 items-center gap-2 border-b border-line bg-card-alt px-4 text-[11px]"
    >
      <span className="shrink-0 text-ink-sub">题库</span>
      {items.map((t) => {
        const n = Number(bank.stats?.[t.key] ?? 0);
        return (
          <span
            key={String(t.key)}
            className={cn(
              "shrink-0 tnum",
              n > 0 ? "text-ink-sub" : "text-ink-faint",
            )}
          >
            {t.label} {n}
          </span>
        );
      })}
      <span className="ml-auto shrink-0 tnum text-ink-sub">共 {bank.total} 题</span>
    </div>
  );
}

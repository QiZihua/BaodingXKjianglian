/* 「使用方法」页（5.0.3 重排）
 *
 * 原来这一页是内核下发的 `info.usage` 原文，一整块 13px 文本墙：
 * 单行接近 90 个字符、只有【】硬分段，1366 宽的屏幕上根本读不下去。
 *
 * 现在拆成两层：
 *   ① 六张功能卡 —— 一句话说明 + 一个直达链接（老师要的是"这件事在哪做"）
 *   ② 「完整说明」折叠区 —— 原文一个字不改地留着（老教师认的就是那段话）
 *
 * 文案与原文保持同源：卡片只做摘要，原文仍是内核下发的真源，不复制第二份。
 */

import { useState } from "react";
import { Card } from "@/components/ui/kit";
import { ChevronIcon } from "@/components/icons";
import { cn } from "@/lib/cn";
import type { PageKey } from "@/screens/TeacherMain";

type Item = {
  n: string;
  title: string;
  desc: string;
  /** 直达哪一页；空 = 只给说明不给跳转 */
  page?: PageKey;
  goto?: string;
};

const ITEMS: Item[] = [
  {
    n: "①",
    title: "一堂课怎么走",
    desc: "上课选班 → 讲题下发 → 看进度讲评 → 下课归档，四步走完一堂课；界面顶部那条「课堂主线」会一直提示下一步。",
    page: "learn",
    goto: "看「学情 → 进度」",
  },
  {
    n: "②",
    title: "达标线怎么算",
    desc: "默认等于本轮下发题数，可手动改。学生卡上「零作答 / 未达标 / 达标」一眼可见，下课写进成绩归档。",
    page: "students",
    goto: "看「学生」页",
  },
  {
    n: "③",
    title: "题目下发",
    desc: "只发给本班；勾几道发几道，全班做满分会自动结束；每轮全对记 1 分（粉红五角星）。",
    page: "teach",
    goto: "去「讲题」页",
  },
  {
    n: "④",
    title: "学情追踪",
    desc: "按班跨课堂聚合：能力域热力图看「哪科最弱」，右侧红层名单看「谁要管」，两者同屏。",
    page: "learn",
    goto: "看「学情」页",
  },
  {
    n: "⑤",
    title: "错题与归档",
    desc: "下课时自动生成三份归档（扣分 / 成绩 / 错题清单），错题清单不点名、按机号认领。",
    page: "wrong",
    goto: "看「错题」页",
  },
  {
    n: "⑥",
    title: "网络与排障",
    desc: "学生端连教师机的成绩端口与内容端口（开机取题库用后者）；电子教室若开了「限制网络」会连不上；两端版本必须一致。",
    page: "settings",
    goto: "去「网络设置」",
  },
];

export default function UsagePanel({
  text,
  onGoPage,
  onGoNet,
}: {
  /** 内核下发的原文（真源），原样收在「完整说明」里 */
  text?: string | null;
  onGoPage?: (p: PageKey) => void;
  /** 网络那条要跳到本页的另一个分页 */
  onGoNet?: () => void;
}) {
  const [openAll, setOpenAll] = useState(false);

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {ITEMS.map((it) => (
          <Card key={it.n} className="flex flex-col px-4 py-3">
            <div className="flex items-baseline gap-2">
              <span className="tnum shrink-0 text-[15px] font-semibold text-brand">
                {it.n}
              </span>
              <span className="text-[15px] font-semibold">{it.title}</span>
            </div>
            <div className="mt-1.5 flex-1 text-[12px] leading-5 text-ink-sub">
              {it.desc}
            </div>
            {it.goto ? (
              <button
                type="button"
                onClick={() => {
                  if (it.n === "⑥") {
                    onGoNet?.();
                    return;
                  }
                  if (it.page) onGoPage?.(it.page);
                }}
                className="mt-2 inline-flex w-fit items-center gap-1 rounded-[8px] px-1.5 py-0.5 text-[12px] font-medium text-brand-dark transition-colors dur-fast hover:bg-brand-soft"
              >
                {it.goto} →
              </button>
            ) : null}
          </Card>
        ))}
      </div>

      <Card className="px-4 py-2">
        <button
          type="button"
          onClick={() => setOpenAll((v) => !v)}
          className="flex w-full items-center gap-2 py-1 text-left text-[13px] font-medium text-ink-sub hover:text-ink"
        >
          <ChevronIcon open={openAll} className="h-3 w-3 text-ink-faint" />
          完整说明（原文）
          <span className="ml-auto text-[11px] font-normal text-ink-faint">
            {openAll ? "收起" : "展开"}
          </span>
        </button>
        {openAll ? (
          <pre
            className={cn(
              "thin-scroll mt-1 mb-2 max-h-[420px] overflow-y-auto whitespace-pre-wrap break-words",
              "border-t border-line pt-3 font-sans text-[12px] leading-[1.7] text-ink-sub",
            )}
          >
            {text ?? ""}
          </pre>
        ) : null}
      </Card>
    </div>
  );
}

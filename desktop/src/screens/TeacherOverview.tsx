import { Badge, Button, Card, Progress, Switch } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { appLabel } from "@/lib/version";

const nav = [
  { key: "overview", label: "概览", icon: "▤" },
  { key: "students", label: "学生", icon: "▦" },
  { key: "rank", label: "排名", icon: "▲" },
  { key: "wrong", label: "错题", icon: "✕" },
  { key: "settings", label: "设置", icon: "⚙" },
];

const kpi = [
  { label: "当前在线", value: "42", unit: "/ 56", tone: "text-ink" },
  { label: "已交卷", value: "36", unit: "人", tone: "text-ink" },
  { label: "平均分", value: "7.8", unit: "分", tone: "text-brand-dark" },
  { label: "满分数", value: "5", unit: "人", tone: "text-ok" },
];

const progress = [
  { id: "301001", name: "设置字体和段落格式", done: 42, total: 56 },
  { id: "301002", name: "插入表格与页面边框", done: 36, total: 56 },
  { id: "302001", name: "计算总分与平均分", done: 28, total: 56 },
  { id: "303001", name: "幻灯片母版与切换", done: 12, total: 56 },
];

const recent = [
  { no: "03", name: "张小明", qid: "301001", score: 10, total: 10, at: "14:22" },
  { no: "11", name: "李思远", qid: "301001", score: 8, total: 10, at: "14:21" },
  { no: "27", name: "王佳怡", qid: "301001", score: 6, total: 10, at: "14:21" },
  { no: "05", name: "赵子豪", qid: "301002", score: 9, total: 10, at: "14:20" },
  { no: "38", name: "陈雨桐", qid: "301001", score: 10, total: 10, at: "14:19" },
];

export default function TeacherOverview() {
  return (
    <div className="flex h-full w-full bg-bg text-ink">
      {/* 侧栏 */}
      <aside className="flex w-[200px] shrink-0 flex-col bg-nav text-nav-ink">
        <div className="px-4 pt-4 pb-3">
          <div className="text-[15px] font-semibold text-white">信考讲练</div>
          <div className="mt-0.5 text-[12px] text-nav-ink/70">{appLabel("教师端")}</div>
        </div>

        <nav className="mt-1 space-y-0.5 px-2">
          {nav.map((n) => (
            <div
              key={n.key}
              className={cn(
                "flex h-9 items-center gap-2.5 rounded-[8px] px-3 text-[13px]",
                n.key === "overview"
                  ? "bg-nav-active font-medium text-white"
                  : "hover:bg-nav-hover",
              )}
            >
              <span className="w-4 text-center text-[12px] opacity-80">{n.icon}</span>
              {n.label}
            </div>
          ))}
        </nav>

        <div className="mx-2 mt-3 border-t border-white/8 pt-3">
          <div className="flex items-center gap-2 rounded-[8px] px-3 py-2 text-[13px]">
            <span className="flex-1">演示浮窗</span>
            <Switch on />
          </div>
          <div className="flex h-9 items-center gap-2.5 rounded-[8px] px-3 text-[13px] hover:bg-nav-hover">
            <span className="w-4 text-center text-[12px] opacity-80">▶</span>
            讲题窗口
          </div>
        </div>

        <div className="mt-auto px-4 py-3 text-[12px] text-nav-ink/70">
          <div className="flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-ok" />
            监听中 · 19100
          </div>
          <div className="mt-1">本机 192.168.1.10</div>
        </div>
      </aside>

      {/* 主区 */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-card px-4">
          <div>
            <div className="text-[15px] font-semibold">初二(3)班 · 信息技术</div>
            <div className="text-[12px] text-ink-faint">第 3 节 · 301001 练习</div>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" variant="ghost">
              刷新
            </Button>
            <Button size="sm" variant="secondary">
              一键归档
            </Button>
            <div className="flex overflow-hidden rounded-[8px] border border-line">
              <span className="bg-brand-soft px-2.5 py-1.5 text-[12px] font-medium text-brand-dark">
                网格
              </span>
              <span className="px-2.5 py-1.5 text-[12px] text-ink-sub">表格</span>
            </div>
            <Button size="sm" variant="ghost">
              只看当前在线
            </Button>
            <Button size="sm" variant="danger">
              禁止请教
            </Button>
          </div>
        </header>

        <main className="thin-scroll min-h-0 flex-1 overflow-y-auto p-4">
          {/* KPI */}
          <div className="grid grid-cols-4 gap-3">
            {kpi.map((k) => (
              <Card key={k.label} className="px-4 py-3">
                <div className="text-[12px] text-ink-faint">{k.label}</div>
                <div className="mt-1 flex items-baseline gap-1">
                  <span className={cn("tnum text-[40px] leading-none font-semibold", k.tone)}>
                    {k.value}
                  </span>
                  <span className="text-[12px] text-ink-faint">{k.unit}</span>
                </div>
              </Card>
            ))}
          </div>

          <div className="mt-4 grid grid-cols-[1.15fr_1fr] gap-3">
            {/* 题目进度 */}
            <Card className="px-4 py-3">
              <div className="mb-3 flex items-center">
                <span className="text-[13px] font-semibold">题目进度</span>
                <span className="ml-2 text-[12px] text-ink-faint">
                  按已交卷人数
                </span>
                <span className="ml-auto text-[12px] text-brand-dark">查看错题</span>
              </div>
              <div className="space-y-3">
                {progress.map((p) => (
                  <div key={p.id}>
                    <div className="mb-1 flex items-center gap-2">
                      <span className="tnum text-[12px] text-ink-faint">{p.id}</span>
                      <span className="truncate text-[13px]">{p.name}</span>
                      <span className="tnum ml-auto text-[12px] text-ink-sub">
                        {p.done}/{p.total}
                      </span>
                    </div>
                    <Progress
                      value={(p.done / p.total) * 100}
                      tone={p.done / p.total > 0.7 ? "ok" : "brand"}
                    />
                  </div>
                ))}
              </div>
            </Card>

            {/* 最近提交 */}
            <Card className="flex flex-col px-4 py-3">
              <div className="mb-2 flex items-center">
                <span className="text-[13px] font-semibold">最近提交</span>
                <Badge tone="warn" className="ml-2">
                  1 人求助
                </Badge>
                <span className="ml-auto text-[12px] text-ink-faint">实时</span>
              </div>
              <div className="divide-y divide-line">
                {recent.map((r) => (
                  <div key={r.no + r.at} className="flex items-center gap-2 py-1.5">
                    <span className="tnum w-6 text-[12px] text-ink-faint">{r.no}</span>
                    <span className="w-[64px] text-[13px]">{r.name}</span>
                    <span className="tnum text-[12px] text-ink-faint">{r.qid}</span>
                    <span
                      className={cn(
                        "tnum ml-auto text-[13px] font-semibold",
                        r.score === r.total ? "text-ok" : "text-ink",
                      )}
                    >
                      {r.score}
                      <span className="text-[11px] font-normal text-ink-faint">
                        /{r.total}
                      </span>
                    </span>
                    <span className="tnum w-8 text-right text-[11px] text-ink-faint">
                      {r.at}
                    </span>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          {/* 分数段分布 */}
          <Card className="mt-3 px-4 py-3">
            <div className="mb-3 flex items-center">
              <span className="text-[13px] font-semibold">分数段分布</span>
              <span className="ml-2 text-[12px] text-ink-faint">已交卷 36 人</span>
              <span className="ml-auto text-[12px] text-ink-faint">
                平均 7.8 · 满分 5 人
              </span>
            </div>
            <div className="flex h-[88px] items-end gap-6 px-2">
              {[
                ["0-2", 1, "var(--color-viz-1)"],
                ["3-4", 3, "#F59E0B"],
                ["5-6", 9, "#3B82F6"],
                ["7-8", 15, "#3B82F6"],
                ["9-10", 8, "#10B981"],
              ].map(([label, n, color]) => (
                <div key={String(label)} className="flex flex-1 flex-col items-center gap-1">
                  <span className="tnum text-[12px] text-ink-sub">{n} 人</span>
                  <div
                    className="w-full rounded-t-[4px]"
                    style={{
                      height: Math.max(4, Number(n) * 4),
                      background: String(color),
                      opacity: 0.85,
                    }}
                  />
                  <span className="tnum text-[11px] text-ink-faint">{label}</span>
                </div>
              ))}
            </div>
          </Card>

          {/* 求助提示条 */}
          <Card className="mt-3 flex items-center gap-3 border-danger/20 bg-danger-soft/60 px-4 py-2.5">
            <span className="text-[13px]">🔔</span>
            <span className="text-[13px] font-medium text-ink">
              11 号机 李思远 请求指教
            </span>
            <span className="text-[13px] text-ink-sub">301001 · 设置字体和段落格式</span>
            <div className="ml-auto flex gap-2">
              <Button size="sm" variant="primary">
                回复
              </Button>
              <Button size="sm" variant="secondary">
                忽略
              </Button>
            </div>
          </Card>
        </main>
      </div>
    </div>
  );
}

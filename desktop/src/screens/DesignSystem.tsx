import { Badge, Button, Card, Input, Progress, Switch } from "@/components/ui/kit";

/* 设计系统 · 令牌与组件走查（1366×860） */

const skeleton = [
  ["bg", "#F4F6FB", "内容区底色"],
  ["card", "#FFFFFF", "卡片"],
  ["card-alt", "#F7F9FD", "次级卡片/斑马纹"],
  ["line", "#E6EAF2", "分割线"],
  ["ink", "#1B2233", "主文字"],
  ["ink-sub", "#5B6474", "次要文字"],
  ["ink-faint", "#8A93A5", "说明文字"],
  ["nav", "#1B2130", "教师端侧栏"],
];

const semantic = [
  ["brand", "#3B82F6", "#E8F0FE", "主操作/选中"],
  ["ok", "#10B981", "#E6F7F1", "已交卷/正确"],
  ["warn", "#F59E0B", "#FEF4E3", "提醒/低分"],
  ["danger", "#EF4444", "#FDECEC", "求助/错误"],
];

const subjects = [
  ["Word", "#2563EB", "#E8F0FE"],
  ["Excel", "#059669", "#E6F7F1"],
  ["PPT", "#D97706", "#FEF4E3"],
  ["Windows", "#7C3AED", "#F2EDFE"],
  ["因特网", "#0891B2", "#E4F8FB"],
  ["单选题", "#DB2777", "#FDEBF4"],
];

function Swatch({
  name,
  hex,
  note,
  soft,
}: {
  name: string;
  hex: string;
  note?: string;
  soft?: string;
}) {
  return (
    <div className="min-w-0 rounded-[8px] border border-line bg-card p-2">
      <div className="flex gap-1">
        <div className="h-9 flex-1 rounded-[8px]" style={{ background: hex }} />
        {soft ? (
          <div className="h-9 w-8 shrink-0 rounded-[8px]" style={{ background: soft }} />
        ) : null}
      </div>
      <div className="mt-1.5 flex items-baseline gap-1">
        <span className="truncate text-[12px] font-medium">{name}</span>
        <span className="tnum ml-auto shrink-0 text-[11px] text-ink-faint">{hex}</span>
      </div>
      {note ? (
        <div className="truncate text-[11px] leading-4 text-ink-faint">{note}</div>
      ) : null}
    </div>
  );
}

export default function DesignSystem() {
  return (
    <div className="thin-scroll h-full w-full overflow-y-auto bg-bg p-5">
      <div className="mb-4">
        <div className="text-[20px] font-semibold">设计令牌</div>
        <div className="mt-0.5 text-[13px] text-ink-sub">
          全部派生自 3.x 的 theme.py，只做规范化（4px 栅格、统一阴影），不做风格跳变
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <Card className="p-4">
          <div className="mb-2 text-[13px] font-semibold">骨架色（占画面 80%）</div>
          <div className="grid grid-cols-4 gap-2">
            {skeleton.map(([n, hex, note]) => (
              <Swatch key={n} name={n} hex={hex} note={note} />
            ))}
          </div>
        </Card>

        <Card className="p-4">
          <div className="mb-2 text-[13px] font-semibold">语义色（只用于状态）</div>
          <div className="grid grid-cols-4 gap-2">
            {semantic.map(([n, hex, soft, note]) => (
              <Swatch key={n} name={n} hex={hex} soft={soft} note={note} />
            ))}
          </div>
        </Card>
      </div>

      <Card className="mt-4 p-4">
        <div className="mb-2 flex items-center">
          <span className="text-[13px] font-semibold">科目色（与 3.x 完全一致）</span>
          <span className="ml-2 text-[12px] text-ink-faint">
            只用于标识科目，不做大面积背景
          </span>
        </div>
        <div className="grid grid-cols-6 gap-2">
          {subjects.map(([n, hex, soft]) => (
            <Swatch key={n} name={n} hex={hex} soft={soft} />
          ))}
        </div>
      </Card>

      <div className="mt-4 grid grid-cols-[1.1fr_1fr] gap-4">
        <Card className="p-4">
          <div className="mb-3 text-[13px] font-semibold">字号阶梯</div>
          <div className="space-y-2">
            {[
              ["KPI", "40px", "概览大数字", "text-[40px]"],
              ["H1", "24px", "页面标题", "text-[28px]"],
              ["H2", "20px", "卡片标题", "text-[20px]"],
              ["H3", "16px", "分组标题", "text-[15px]"],
              ["正文", "14px", "默认", "text-[13px]"],
              ["次要", "13px", "辅助信息", "text-[13px]"],
              ["极小", "12px", "徽标/单位", "text-[12px]"],
            ].map(([n, px, note, cls]) => (
              <div
                key={n}
                className="grid grid-cols-[44px_1fr_46px_78px] items-baseline gap-2"
              >
                <span className="text-[12px] text-ink-faint">{n}</span>
                <span className={`${cls} truncate font-semibold leading-none`}>
                  信考讲练 123
                </span>
                <span className="tnum text-right text-[11px] text-ink-faint">{px}</span>
                <span className="text-right text-[11px] text-ink-faint">{note}</span>
              </div>
            ))}
          </div>
        </Card>

        <Card className="p-4">
          <div className="mb-3 text-[13px] font-semibold">圆角 / 阴影 / 间距</div>
          <div className="flex items-center gap-3">
            <div className="grid h-14 w-24 place-items-center rounded-[12px] border border-line bg-card text-[12px] text-ink-sub">
              卡片 14
            </div>
            <div className="grid h-9 w-20 place-items-center rounded-[8px] border border-line bg-card text-[12px] text-ink-sub">
              控件 10
            </div>
            <div className="grid h-7 w-16 place-items-center rounded-full bg-brand-soft text-[12px] text-brand-dark">
              胶囊
            </div>
          </div>
          <div className="mt-3 space-y-1 text-[12px] text-ink-sub">
            <div>卡片阴影：0 1px 2px rgba(27,34,51,.04) + 0 4px 12px rgba(27,34,51,.05)</div>
            <div>间距栅格：8 / 12 / 16 / 24（卡片间距用 12 或 16）</div>
            <div>数字统一 tabular-nums，刷新不跳动</div>
          </div>
        </Card>
      </div>

      <Card className="mt-4 p-4">
        <div className="mb-3 text-[13px] font-semibold">组件</div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary">主操作</Button>
          <Button variant="secondary">次操作</Button>
          <Button variant="outline">描边</Button>
          <Button variant="ghost">文字按钮</Button>
          <Button variant="danger">危险</Button>
          <Button variant="secondary" disabled>
            禁用态
          </Button>
          <span className="mx-2 h-6 w-px bg-line" />
          <Badge tone="brand">进行中</Badge>
          <Badge tone="ok">已交卷</Badge>
          <Badge tone="warn">待订正</Badge>
          <Badge tone="danger">🔔 求助</Badge>
          <Badge tone="muted">离线</Badge>
          <span className="mx-2 h-6 w-px bg-line" />
          <Switch on />
          <Switch />
          <div className="w-[140px]">
            <Progress value={68} />
          </div>
          <div className="w-[160px]">
            <Input value="192.168.1.10" />
          </div>
        </div>
      </Card>

      <div className="mt-4 grid grid-cols-3 gap-4">
        {[
          ["空态", "还没有成绩记录 —— 先做一道题", "空态必须给一句下一步，不是「暂无数据」"],
          ["错误态", "素材缺失：请重新发卷，或联系老师", "错误要说清哪一步 + 怎么办，可复制详情"],
          ["禁用态", "评分上报（未打开本题）", "禁用 + tooltip 说明原因，不要直接隐藏"],
        ].map(([t, demo, note]) => (
          <Card key={t} className="p-4">
            <div className="text-[12px] font-medium text-ink-faint">{t}</div>
            <div className="mt-2 rounded-[8px] border border-dashed border-line-strong px-3 py-6 text-center text-[13px] text-ink-sub">
              {demo}
            </div>
            <div className="mt-2 text-[11px] leading-5 text-ink-faint">{note}</div>
          </Card>
        ))}
      </div>
    </div>
  );
}

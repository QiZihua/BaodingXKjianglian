import { Badge, Button, Card, Progress } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { appLabel } from "@/lib/version";

/* 教师端 · 学生网格 + 详情抽屉（1920×1080，8 列 × 7 行） */

const NAMES = [
  "张小明", "李思远", "王佳怡", "赵子豪", "陈雨桐", "刘一诺", "孙浩宇", "周欣怡",
  "吴梓萱", "郑博文", "冯雨泽", "陈嘉懿", "褚天佑", "卫子涵", "蒋雨欣", "沈嘉豪",
  "韩雨萌", "杨子轩", "朱雅静", "秦浩轩", "尤佳琪", "许文博", "何欣妍", "吕昊天",
  "施雨涵", "张子墨", "孔令仪", "曹俊熙", "严思远", "华雨轩", "金泽宇", "魏佳宁",
  "陶思源", "姜雨欣", "戚浩然", "谢子涵", "邹雨桐", "喻嘉诚", "柏思彤", "水亦寒",
  "窦雨薇", "章泽楷", "云舒然", "苏子墨", "潘雨桐", "葛俊杰", "奚梦瑶", "范志远",
  "彭雨欣", "郎浩宇", "鲁佳琪", "韦思远", "昌明轩", "马雨涵", "苗子豪", "凤雅琳",
];

type Stu = {
  no: string;
  name: string;
  qid: string;
  score: number;
  total: number;
  online: boolean;
  help?: boolean;
  active?: boolean;
};

const students: Stu[] = NAMES.map((name, i) => {
  const online = i % 4 !== 3; // 42 在线 / 14 离线
  const done = online && i % 3 !== 1;
  return {
    no: String(i + 1).padStart(2, "0"),
    name,
    qid: i % 3 === 0 ? "301001" : "301002",
    score: done ? [10, 9, 8, 7, 6][i % 5] : 0,
    total: 10,
    online,
    help: i === 10,
    active: i === 2,
  };
});

function StuCard({ s }: { s: Stu }) {
  const done = s.score > 0;
  const full = s.score === s.total;
  return (
    <div
      className={cn(
        "relative flex h-[92px] flex-col rounded-[12px] border bg-card px-2.5 py-2",
        s.help
          ? "border-danger/40 ring-1 ring-danger/15"
          : s.active
            ? "border-brand/50 ring-1 ring-brand/20"
            : "border-line",
        !s.online && "opacity-55",
      )}
    >
      <div className="flex items-center gap-1.5">
        <span className="tnum text-[12px] font-semibold text-ink-faint">{s.no}</span>
        <span className="truncate text-[13px] font-medium">{s.name}</span>
        {s.help ? <span className="ml-auto text-[13px]">🔔</span> : null}
        <span
          className={cn(
            "h-1.5 w-1.5 rounded-full",
            s.online ? "bg-ok" : "bg-line-strong",
            s.help && "ml-auto",
          )}
        />
      </div>

      <div className="mt-1 flex items-center gap-1 text-[11px] text-ink-faint">
        <span className="tnum">{s.qid}</span>
        <span>·</span>
        <span>{s.online ? (done ? "已交卷" : "做题中") : "离线"}</span>
      </div>

      <div className="mt-auto flex items-end gap-1">
        <span
          className={cn(
            "tnum text-[20px] leading-none font-semibold",
            full ? "text-ok" : done ? "text-ink" : "text-ink-faint",
          )}
        >
          {done ? s.score : "—"}
        </span>
        <span className="text-[11px] text-ink-faint">/ {s.total}</span>
      </div>
      <Progress
        value={(s.score / s.total) * 100}
        tone={full ? "ok" : "brand"}
        className="mt-1.5"
      />
    </div>
  );
}

export default function TeacherStudents() {
  return (
    <div className="flex h-full w-full bg-bg text-ink">
      <aside className="flex w-[200px] shrink-0 flex-col bg-nav text-[#BCC8DD]">
        <div className="px-4 pt-4 pb-3">
          <div className="text-[15px] font-semibold text-white">信考讲练</div>
          <div className="mt-0.5 text-[12px] text-[#7C89A3]">{appLabel("教师端")}</div>
        </div>
        <nav className="mt-1 space-y-0.5 px-2">
          {[
            ["概览", "▤"],
            ["学生", "▦"],
            ["排名", "▲"],
            ["错题", "✕"],
            ["设置", "⚙"],
          ].map(([label, icon]) => (
            <div
              key={label}
              className={cn(
                "flex h-9 items-center gap-2.5 rounded-[8px] px-3 text-[13px]",
                label === "学生"
                  ? "bg-nav-active font-medium text-white"
                  : "hover:bg-nav-hover",
              )}
            >
              <span className="w-4 text-center text-[12px] opacity-80">{icon}</span>
              {label}
            </div>
          ))}
        </nav>
        <div className="mx-2 mt-3 border-t border-white/8 pt-3">
          <div className="flex items-center gap-2 rounded-[8px] px-3 py-2 text-[13px]">
            <span className="flex-1">演示浮窗</span>
            <span className="relative inline-flex h-5 w-9 items-center rounded-full bg-brand">
              <span className="absolute left-[18px] h-4 w-4 rounded-full bg-white" />
            </span>
          </div>
          <div className="flex h-9 items-center gap-2.5 rounded-[8px] px-3 text-[13px] hover:bg-nav-hover">
            <span className="w-4 text-center text-[12px] opacity-80">▶</span>
            讲题窗口
          </div>
        </div>
        <div className="mt-auto px-4 py-3 text-[12px] text-[#7C89A3]">
          <div className="flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-[#34D399]" />
            监听中 · 19100
          </div>
          <div className="mt-1">本机 192.168.1.10</div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-card px-4">
          <div>
            <div className="text-[15px] font-semibold">初二(3)班 · 信息技术</div>
            <div className="text-[12px] text-ink-faint">
              在线 42 · 已交 36 · 平均 7.8
            </div>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <div className="flex overflow-hidden rounded-[8px] border border-line">
              <span className="bg-brand-soft px-2.5 py-1.5 text-[12px] font-medium text-brand-dark">
                网格
              </span>
              <span className="px-2.5 py-1.5 text-[12px] text-ink-sub">表格</span>
            </div>
            <Button size="sm" variant="ghost">
              只看当前在线
            </Button>
            <Button size="sm" variant="secondary">
              刷新
            </Button>
          </div>
        </header>

        <main className="thin-scroll flex min-h-0 flex-1 gap-3 overflow-y-auto p-4">
          {/* 网格 */}
          <div className="min-w-0 flex-1">
            <div className="grid grid-cols-8 gap-2.5">
              {students.map((s) => (
                <StuCard key={s.no} s={s} />
              ))}
            </div>
            <div className="mt-3 flex items-center gap-3 text-[12px] text-ink-faint">
              <span className="flex items-center gap-1">
                <i className="h-1.5 w-1.5 rounded-full bg-ok" /> 已交卷
              </span>
              <span className="flex items-center gap-1">
                <i className="h-1.5 w-1.5 rounded-full bg-line-strong" /> 离线
              </span>
              <span className="flex items-center gap-1">🔔 求助</span>
              <span className="ml-auto">点击卡片打开详情 · 双击可直接回复</span>
            </div>
          </div>

          {/* 抽屉 */}
          <Card className="flex w-[420px] shrink-0 flex-col overflow-hidden">
            <div className="flex items-center gap-2 border-b border-line px-4 py-3">
              <span className="tnum rounded-[8px] bg-brand-soft px-2 py-0.5 text-[12px] font-semibold text-brand-dark">
                03
              </span>
              <span className="text-[15px] font-semibold">张小明</span>
              <Badge tone="ok">在线</Badge>
              <Badge tone="muted">初二(3)班</Badge>
              <span className="ml-auto text-[12px] text-ink-faint">192.168.1.23</span>
            </div>

            <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-4 py-3">
              <div className="text-[12px] font-medium text-ink-faint">最近提交</div>
              <div className="mt-1.5 divide-y divide-line">
                {[
                  ["301001", 10, 10, "14:22"],
                  ["301002", 8, 10, "14:10"],
                  ["301003", 9, 10, "13:58"],
                ].map(([qid, s, t, at]) => (
                  <div key={String(qid)} className="flex items-center gap-2 py-1.5">
                    <span className="tnum text-[12px] text-ink-faint">{qid}</span>
                    <span
                      className={cn(
                        "tnum text-[13px] font-semibold",
                        s === t ? "text-ok" : "text-ink",
                      )}
                    >
                      {s}
                      <span className="text-[11px] font-normal text-ink-faint">
                        /{t}
                      </span>
                    </span>
                    <span className="tnum ml-auto text-[11px] text-ink-faint">{at}</span>
                  </div>
                ))}
              </div>

              <div className="mt-4 text-[12px] font-medium text-ink-faint">薄弱考点</div>
              <div className="mt-1.5 space-y-1">
                {[
                  ["段落缩进", 3],
                  ["行距设置", 2],
                  ["边框和底纹", 1],
                ].map(([name, n]) => (
                  <div
                    key={String(name)}
                    className="flex items-center gap-2 rounded-[8px] bg-card-alt px-2.5 py-1.5"
                  >
                    <span className="text-[13px]">{name}</span>
                    <span className="tnum ml-auto text-[12px] text-danger">×{n}</span>
                  </div>
                ))}
              </div>

              <div className="mt-4 text-[12px] font-medium text-ink-faint">班级与姓名</div>
              <div className="mt-1.5 flex gap-2">
                <span className="flex h-9 flex-1 items-center rounded-[8px] border border-line px-2.5 text-[13px]">
                  初二(3)班
                </span>
                <span className="flex h-9 flex-1 items-center rounded-[8px] border border-line px-2.5 text-[13px]">
                  张小明
                </span>
                <Button size="md" variant="secondary">
                  保存
                </Button>
              </div>
            </div>

            <div className="border-t border-line bg-card-alt px-4 py-3">
              <div className="mb-2 text-[12px] font-medium text-ink-faint">呼叫</div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="primary">
                  点名提问
                </Button>
                <Button size="sm" variant="secondary">
                  发送指导
                </Button>
                <Button size="sm" variant="secondary">
                  标记已处理
                </Button>
                <Button size="sm" variant="ghost">
                  关闭
                </Button>
              </div>
            </div>
          </Card>
        </main>
      </div>
    </div>
  );
}

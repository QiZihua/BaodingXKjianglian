/* 页面内范围条（6.2）
 *
 * 为什么把顶栏的「全部班级 / 全部日期」两个下拉撤掉：
 *   1. 上课时它本来就被收起（顶栏只显示本堂），最高频的场景根本不用它；
 *   2. 同一个软件两套选范围的逻辑：进度页自己选班、其余页吃顶栏全局筛选；
 *   3. 全局状态会串味：在错题页切到 3 班，转到学情页还是 3 班，而老师想看全年级。
 *
 * 现在每个数据页在页头自己放一条，默认「全部」，只影响本页。
 * 样式统一走进度页那套分段按钮（3px 圆角小按钮、选中填品牌色）——
 * 不用下拉：下拉要先展开才知道有哪些班，按钮一眼看全，少一次点击。
 * 上课中不给改，只显示「本堂 · X 班」。
 */
import { cn } from "@/lib/cn";

function Chip({
  active,
  onClick,
  children,
  title,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      aria-pressed={active}
      className={cn(
        "h-[26px] shrink-0 rounded-[7px] border px-2 text-[12px] transition-colors",
        active
          ? "border-brand bg-brand font-medium text-white"
          : "border-line bg-card text-ink-sub hover:bg-card-alt",
      )}
    >
      {children}
    </button>
  );
}

export default function ScopeBar({
  klass,
  day,
  classes,
  days,
  onKlass,
  onDay,
  inClass = false,
  sessionKlass = "",
  showDay = true,
}: {
  klass: string;
  day: string;
  classes: string[];
  days: string[];
  onKlass: (v: string) => void;
  onDay: (v: string) => void;
  inClass?: boolean;
  sessionKlass?: string;
  showDay?: boolean;
}) {
  if (inClass) {
    return (
      <span
        title="上课后只看本堂、本班的成绩；下课归档后恢复"
        className="flex shrink-0 items-center gap-1.5 rounded-full border border-brand/25 bg-brand-soft px-2.5 py-1 text-[12px] font-medium text-brand-dark"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-brand" />
        本堂 · {sessionKlass ? `${sessionKlass} 班` : "进行中"}
      </span>
    );
  }
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
      <div className="flex min-w-0 items-center gap-1.5">
        <span className="shrink-0 text-[11.5px] text-ink-faint">班级</span>
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          <Chip active={!klass} onClick={() => onKlass("")} title="全部班级">
            全部
          </Chip>
          {classes.map((c) => (
            <Chip key={c} active={klass === c} onClick={() => onKlass(c)} title={`只看 ${c} 班`}>
              {c} 班
            </Chip>
          ))}
        </div>
      </div>
      {showDay ? (
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="shrink-0 text-[11.5px] text-ink-faint">时间</span>
          <div className="flex min-w-0 items-center gap-1 overflow-x-auto">
            <Chip active={!day} onClick={() => onDay("")} title="全部日期">
              全部
            </Chip>
            {days.map((d) => (
              <Chip key={d} active={day === d} onClick={() => onDay(d)} title={`只看 ${d}`}>
                {d}
              </Chip>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
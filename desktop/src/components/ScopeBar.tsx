/* 页面内范围条
 *
 * 为什么把顶栏的「全部班级 / 全部日期」两个下拉撤掉：
 *   1. 上课时它本来就被收起（顶栏只显示本堂），最高频的场景根本不用它；
 *   2. 同一个软件两套选范围的逻辑：进度页自己选班、其余页吃顶栏全局筛选；
 *   3. 全局状态会串味：在错题页切到 3 班，转到学情页还是 3 班，而老师想看全年级。
 *
 * 样式照 5.9.0 进度页顶部那组「全部班级 / 本班」：一条描边容器里若干分段按钮，
 * 选中填品牌色、未选灰字悬停浅底，圆角 8px、字 12px。不用下拉——按钮一眼看全。
 * 上课中班级段锁定在本堂，末尾挂一句「本堂只显示 X 班」；时间维度此时无意义，不再显示。
 */
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";

function Seg({
  active,
  onClick,
  children,
  title,
  disabled,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  title?: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-pressed={active}
      className={cn(
        "shrink-0 whitespace-nowrap px-3 py-1 text-[12px] transition-colors",
        active ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
        disabled && "cursor-not-allowed text-ink-faint/60 hover:bg-transparent",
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
  const cur = inClass && sessionKlass ? sessionKlass : klass;
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
      <div className="flex min-w-0 items-center gap-1.5">
        <span className="shrink-0 text-[11.5px] text-ink-faint">班级</span>
        <div className="flex min-w-0 flex-wrap overflow-hidden rounded-[8px] border border-line bg-card">
          <Seg
            active={!cur}
            disabled={inClass}
            onClick={() => onKlass("")}
            title={inClass ? "上课中只看本班" : "看全部班级"}
          >
            全部班级
          </Seg>
          {classes.map((c) => (
            <Seg
              key={c}
              active={cur === c}
              disabled={inClass && c !== sessionKlass}
              onClick={() => onKlass(c)}
              title={`只看 ${klassLabel(c)}`}
            >
              {klassLabel(c)}
            </Seg>
          ))}
        </div>
        {inClass && sessionKlass ? (
          <span className="shrink-0 rounded-full border border-warn/40 bg-warn-soft px-2.5 py-[3px] text-[11px] text-warn">
            本堂只显示 {klassLabel(sessionKlass)}（已上课）
          </span>
        ) : null}
      </div>
      {showDay && !inClass ? (
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="shrink-0 text-[11.5px] text-ink-faint">时间</span>
          <div className="flex min-w-0 overflow-x-auto rounded-[8px] border border-line bg-card">
            <Seg active={!day} onClick={() => onDay("")} title="全部日期">
              全部
            </Seg>
            {days.map((d) => (
              <Seg key={d} active={day === d} onClick={() => onDay(d)} title={`只看 ${d}`}>
                {d}
              </Seg>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
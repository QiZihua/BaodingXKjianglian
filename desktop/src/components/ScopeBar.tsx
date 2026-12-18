/* 页面内「班级 / 时间」切换条 + 「全部班级」卡片网格
 *
 * ★ 6.2.2：照抄 5.9.0 进度页那一套（别再自己发明）——
 *   · 两段按钮：「全部班级」「本班」（选了班就显示班名）；
 *   · 点「全部班级」= 切到该页的班级卡片网格（每张卡一个班，点卡片进那个班）；
 *   · 点「本班」= 切回当前选中班的明细页（还没选过班时，课中取授课班，否则取第一个班）；
 *   · 上课中不再禁用 —— 课中照样能点「全部班级」看卡片、点别的班看它的数据。
 *   · 时间维度（错题 / 排名 / 宠物 用）：课中多一项「本堂」（值 "session"，默认选中），
 *     选「全部」传 "all"/"" 给后端表示这次是主动选的全部，不再套本堂。
 */
import { cn } from "@/lib/cn";
import { klassLabel } from "@/lib/format";

export type ScopeView = "all" | "class";

export default function ScopeBar({
  view,
  klass,
  classes,
  onView,
  onPick,
  day,
  days = [],
  onDay,
  showDay = false,
  inClass = false,
  sessionKlass = "",
  extra,
}: {
  view: ScopeView;
  klass: string;
  classes: string[];
  onView: (v: ScopeView) => void;
  /** 「本班」段落 / 网格里选中某个班 */
  onPick: (k: string) => void;
  day?: string;
  days?: string[];
  onDay?: (v: string) => void;
  showDay?: boolean;
  inClass?: boolean;
  sessionKlass?: string;
  /** 跟在这条后面的其它小标签（如「操作题 73 题」「刷新」） */
  extra?: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
      <div className="flex overflow-hidden rounded-[8px] border border-line bg-card">
        <button
          type="button"
          aria-pressed={view === "all"}
          onClick={() => onView("all")}
          title="看全部班级（每个班一张卡片）"
          className={cn(
            "px-3 py-1 text-[12px] transition-colors",
            view === "all" ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
          )}
        >
          全部班级
        </button>
        <button
          type="button"
          aria-pressed={view === "class"}
          onClick={() => {
            if (view === "class") return;
            const k = klass || (inClass ? sessionKlass : "") || classes[0] || "";
            if (k) onPick(k);
            onView("class");
          }}
          title={klass ? `当前看 ${klassLabel(klass)}` : "看某个班的明细"}
          className={cn(
            "px-3 py-1 text-[12px] transition-colors",
            view === "class" ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
          )}
        >
          {klass && view === "class" ? klassLabel(klass) : "本班"}
        </button>
      </div>

      {showDay && onDay ? (
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="shrink-0 text-[11.5px] text-ink-faint">时间</span>
          <div className="flex min-w-0 overflow-x-auto rounded-[8px] border border-line bg-card">
            {inClass ? (
              <button
                type="button"
                aria-pressed={day === "session"}
                onClick={() => onDay("session")}
                title="只看本堂课（上课以来）"
                className={cn(
                  "shrink-0 whitespace-nowrap px-3 py-1 text-[12px] transition-colors",
                  day === "session" ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
                )}
              >
                本堂
              </button>
            ) : null}
            <button
              type="button"
              aria-pressed={!day || day === "all"}
              onClick={() => onDay("")}
              title="全部日期"
              className={cn(
                "shrink-0 whitespace-nowrap px-3 py-1 text-[12px] transition-colors",
                !day || day === "all" ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
              )}
            >
              全部
            </button>
            {days.map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={day === d}
                onClick={() => onDay(d)}
                title={`只看 ${d}`}
                className={cn(
                  "shrink-0 whitespace-nowrap px-3 py-1 text-[12px] transition-colors",
                  day === d ? "bg-brand font-medium text-white" : "text-ink-sub hover:bg-card-alt",
                )}
              >
                {d}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {extra}
    </div>
  );
}

/* 「全部班级」视图的卡片网格（进度页另有自己的富卡片，其余页用这个） */
export function ClassGrid({
  classes,
  active,
  onPick,
  meta,
  showAll,
  allLabel = "全部班级",
  allHint = "各班合计",
  allActive = false,
  onAll,
}: {
  classes: string[];
  active?: string;
  onPick: (k: string) => void;
  meta?: (k: string) => React.ReactNode;
  /** 第一张「全部班级 · 各班合计」卡（错题 / 排名这类有合班口径的页用） */
  showAll?: boolean;
  allLabel?: string;
  allHint?: string;
  allActive?: boolean;
  onAll?: () => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-3 xl:grid-cols-4">
      {showAll && onAll ? (
        <button
          type="button"
          onClick={onAll}
          className={cn(
            "group rounded-[12px] border bg-card px-3 py-2.5 text-left transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-[1px] hover:shadow-[0_4px_14px_rgba(20,30,50,.06)]",
            allActive ? "border-brand" : "border-line hover:border-brand/40",
          )}
        >
          <div className="flex items-center gap-1.5">
            <i className="h-[7px] w-[7px] rounded-full bg-line-strong" />
            <span className="text-[13px] font-semibold">{allLabel}</span>
            <span className="ml-auto text-[11px] text-ink-faint opacity-0 transition-opacity group-hover:opacity-100">
              进入 →
            </span>
          </div>
          <div className="mt-1 text-[11.5px] text-ink-faint">{allHint}</div>
        </button>
      ) : null}
      {classes.map((c) => (
        <button
          key={c}
          type="button"
          onClick={() => onPick(c)}
          className={cn(
            "group rounded-[12px] border bg-card px-3 py-2.5 text-left transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-[1px] hover:shadow-[0_4px_14px_rgba(20,30,50,.06)]",
            active === c ? "border-brand" : "border-line hover:border-brand/40",
          )}
        >
          <div className="flex items-center gap-1.5">
            <i className="h-[7px] w-[7px] rounded-full bg-line-strong" />
            <span className="text-[13px] font-semibold">{klassLabel(c)}</span>
            <span className="ml-auto text-[11px] text-ink-faint opacity-0 transition-opacity group-hover:opacity-100">
              进入 →
            </span>
          </div>
          <div className="mt-1 min-h-[16px] text-[11.5px] text-ink-faint">{meta ? meta(c) : " "}</div>
        </button>
      ))}
      {!classes.length ? (
        <div className="col-span-full rounded-[12px] border border-line bg-card px-4 py-10 text-center text-[12px] text-ink-faint">
          还没有班级。先上课或导入名单，这里会按班列出。
        </div>
      ) : null}
    </div>
  );
}
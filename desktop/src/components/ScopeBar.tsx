/* 页面内范围条
 *
 * 为什么把顶栏的「全部班级 / 全部日期」两个下拉撤掉：
 *   1. 上课时它本来就被收起（顶栏只显示本堂），最高频的场景根本不用它；
 *   2. 同一个软件两套选范围的逻辑：进度页自己选班、其余页吃顶栏全局筛选；
 *   3. 全局状态会串味：在错题页切到 3 班，转到学情页还是 3 班，而老师想看全年级。
 *
 * 形态照 5.9.0 进度页：一条描边容器里两段——「全部班级」「本班」。
 * 点「全部班级」弹出班级卡片面板，卡片列表里点某个班进那个班；
 * 点「本班」也弹同一块面板（换班不用先回全部）。
 * 进度页传 allInline：它的「全部班级」本身就是页面里的卡片网格，不弹面板。
 *
 * 上课中班级段锁定在本堂，末尾挂一句「本堂只显示 X 班」；时间维度此时无意义，不再显示。
 */
import { useEffect, useRef, useState } from "react";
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
  allInline = false,
  meta,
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
  /** 「全部班级」直接切到全局视图，不弹班级面板（进度页用） */
  allInline?: boolean;
  /** 班级卡片上的第二行说明，例如「错 12 题」；不给就只显示班名 */
  meta?: (k: string) => string;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement | null>(null);
  const cur = inClass && sessionKlass ? sessionKlass : klass;

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const pick = (k: string) => {
    onKlass(k);
    setOpen(false);
  };

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
      <div className="flex min-w-0 items-center gap-1.5">
        <span className="shrink-0 text-[11.5px] text-ink-faint">班级</span>
        <div className="relative" ref={box}>
          <div className="flex overflow-hidden rounded-[8px] border border-line bg-card">
            <Seg
              active={!cur}
              disabled={inClass}
              onClick={() => {
                if (allInline) {
                  onKlass("");
                  setOpen(false);
                } else {
                  setOpen((v) => !v);
                }
              }}
              title={inClass ? "上课中只看本班" : "换班 / 看全部班级"}
            >
              全部班级
            </Seg>
            <Seg
              active={!!cur}
              disabled={inClass || !classes.length}
              onClick={() => setOpen((v) => !v)}
              title={cur ? `当前看 ${klassLabel(cur)}，点这里换班` : "选一个班级"}
            >
              {cur ? klassLabel(cur) : "本班"}
            </Seg>
          </div>

          {open ? (
            <div className="absolute left-0 top-[calc(100%+6px)] z-40 w-[470px] max-w-[86vw] rounded-[12px] border border-line bg-card p-2 shadow-[0_12px_32px_rgba(20,30,50,.16)]">
              <div className="px-1 pb-1.5 text-[11px] text-ink-faint">选一个班级</div>
              <div className="grid max-h-[320px] grid-cols-3 gap-1.5 overflow-y-auto">
                <button
                  type="button"
                  onClick={() => pick("")}
                  className={cn(
                    "rounded-[8px] border px-2.5 py-2 text-left transition-colors",
                    !cur ? "border-brand bg-brand-soft" : "border-line hover:border-brand/50 hover:bg-card-alt",
                  )}
                >
                  <span className="text-[13px] font-semibold">全部班级</span>
                  <div className="mt-0.5 text-[11px] text-ink-faint">各班合计</div>
                </button>
                {classes.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => pick(c)}
                    className={cn(
                      "group rounded-[8px] border px-2.5 py-2 text-left transition-colors",
                      cur === c ? "border-brand bg-brand-soft" : "border-line hover:border-brand/50 hover:bg-card-alt",
                    )}
                  >
                    <div className="flex items-center gap-1">
                      <span className="text-[13px] font-semibold">{klassLabel(c)}</span>
                      <span className="ml-auto text-[11px] text-ink-faint opacity-0 transition-opacity group-hover:opacity-100">
                        进入 →
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-[11px] text-ink-faint">{meta ? meta(c) : " "}</div>
                  </button>
                ))}
              </div>
            </div>
          ) : null}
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
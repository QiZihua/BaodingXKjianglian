/* 网格视图：固定机位网格（5.2.2）
 *
 * 口径（与老师确认）：
 *   · 一行 9 个机位，默认 6 行 = 54 个卡片；超过 54 号机向下加行；
 *   · 卡片位置只由**机号**决定：1 号在第一行第一个，10 号在第二行第一个；
 *   · 空机位不递补，插一张虚线占位卡；未登录也保留在原位；
 *   · 侧栏折叠/展开只改变可用宽度 → 9 列不变，卡片横向变宽/变窄。
 *
 * 这意味着网格**不再使用历史拖拽顺序**，也不再按"在线/姓名/得分"排序；
 * 那些排序只作用于列表视图。网格是座位图，顺序必须和机房一致。
 */

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { TeacherCall, TeacherStudent } from "@/lib/apiTeacher";
import { StuCard, keyOf, seatOf, seatText } from "./StuCard";

const GAP = 10;
const COLS = 9;
const SLOT_H = 104;
const MIN_W = 168;
const DEFAULT_SEATS = 54;

type Props = {
  list: TeacherStudent[];
  callOf: Map<string, TeacherCall>;
  /** 刚刚有提交、需要闪一下的学生 key */
  freshOf: Set<string>;
  onOpen: (s: TeacherStudent) => void;
  /** 本堂配置的机号范围（1-56 这类）；没配置时默认 54 */
  seatMax?: number;
  /** 卡片黄铃一键结束呼叫 */
  onCloseCall?: (s: TeacherStudent) => void;
};

function EmptySeatCard({ seat, slotW }: { seat: number; slotW: number }) {
  return (
    <div
      className="flex h-full w-full select-none flex-col items-center justify-center rounded-[12px] border border-dashed border-line-strong/60 bg-card-alt/25 text-ink-faint"
      style={{ width: slotW }}
      title={`${seatText(seat)} 号机还没有学生登录（固定机位占位）`}
    >
      <span className="tnum text-[15px] font-semibold leading-none text-ink-faint/80">
        {seatText(seat)}
      </span>
      <span className="mt-1 text-[10.5px] leading-none">号机 · 未登录</span>
    </div>
  );
}

export default function GridBoard({
  list,
  callOf,
  freshOf,
  onOpen,
  seatMax = 0,
  onCloseCall,
}: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  useLayoutEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? el.clientWidth;
      setWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  /* 9 列固定；宽度变化只改每张卡的横向长度，不改变列数。 */
  const slotW = width > 0
    ? Math.max(1, (width - GAP * (COLS - 1)) / COLS)
    : MIN_W;

  const { bySeat, unseated, maxSeat } = useMemo(() => {
    const map = new Map<number, TeacherStudent[]>();
    const noSeat: TeacherStudent[] = [];
    let maxNo = DEFAULT_SEATS;
    for (const s of list) {
      const { no } = seatOf(s.ip);
      if (no >= 1 && no <= 99) {
        const arr = map.get(no);
        if (arr) arr.push(s);
        else map.set(no, [s]);
        if (no > maxNo) maxNo = no;
      } else {
        noSeat.push(s);
      }
    }
    if (seatMax > maxNo) maxNo = Math.min(99, seatMax);
    /* 同一机号有多个班/重名时，优先显示在线的那一个；其余用角标提示走列表。 */
    for (const [no, arr] of map) {
      arr.sort((a, b) => Number(b.online) - Number(a.online) || keyOf(a).localeCompare(keyOf(b)));
      map.set(no, arr);
    }
    return { bySeat: map, unseated: noSeat, maxSeat: maxNo };
  }, [list, seatMax]);

  const rows = Math.max(1, Math.ceil(maxSeat / COLS));
  const height = rows * SLOT_H + (rows - 1) * GAP;
  const showKlass = new Set(list.map((s) => s.klass)).size > 1;

  return (
    <div ref={wrapRef} className="min-w-0">
      <div className="relative" style={{ height }}>
        {Array.from({ length: maxSeat }, (_, i) => {
          const seat = i + 1;
          const candidates = bySeat.get(seat);
          const s = candidates?.[0];
          const x = (i % COLS) * (slotW + GAP);
          const y = Math.floor(i / COLS) * (SLOT_H + GAP);

          if (!s) {
            return (
              <div
                key={`seat-${seat}`}
                className="absolute left-0 top-0"
                style={{
                  width: slotW,
                  height: SLOT_H,
                  transform: `translate3d(${x}px, ${y}px, 0)`,
                }}
              >
                <EmptySeatCard seat={seat} slotW={slotW} />
              </div>
            );
          }

          const extra = (candidates?.length ?? 1) - 1;
          return (
            <button
              key={`seat-${seat}`}
              type="button"
              onClick={() => onOpen(s)}
              title={`${seatText(seat)} 号机 · ${s.klass} ${s.student}${extra > 0 ? `（同机号还有 ${extra} 人，见列表）` : ""}　　点击查看详情`}
              aria-label={`${seatText(seat)} 号机 ${s.klass} ${s.student}`}
              className="glow-off absolute left-0 top-0 block cursor-pointer rounded-[12px] text-left"
              style={{
                width: slotW,
                height: SLOT_H,
                transform: `translate3d(${x}px, ${y}px, 0)`,
              }}
            >
              <StuCard
                s={s}
                call={callOf.get(keyOf(s))}
                fresh={freshOf.has(keyOf(s))}
                showKlass={showKlass}
                onCloseCall={onCloseCall}
              />
              {extra > 0 ? (
                <span className="pointer-events-none absolute right-1.5 top-1.5 rounded-full border border-warn/30 bg-warn-soft px-1.5 py-[1px] text-[9px] font-semibold text-warn shadow-sm">
                  +{extra}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      {unseated.length > 0 ? (
        <div className="mt-2 rounded-[8px] border border-warn/30 bg-warn-soft px-3 py-2 text-[11px] leading-5 text-warn">
          另有 {unseated.length} 人没有取到机号，无法放进固定机位：
          <span className="ml-1 font-medium">
            {unseated.map((s) => `${s.student}（${s.klass}）`).join("、")}
          </span>
          。请在「列表」视图查看或检查学生端 IP。
        </div>
      ) : null}
    </div>
  );
}

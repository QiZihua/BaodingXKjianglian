/* 网格视图：不可见槽位对齐（定稿 T07）
 *
 * ★ 4.1.6：**网格不再支持拖动排序**（老师反馈网格卡片拖动容易误触，
 *   而且网格本来就是"按机号看全班"，顺序应该由数据决定）。
 *   现在卡片只做一件事：点击打开该学生详情。
 *   需要手动调位置时去「分组」视图拖 —— 那里拖拽的语义是"换组"，更明确。
 *
 * 槽位尺寸必须和 **4.1.3 的网格一致**（168×120、间距 10）：
 *   机房教师机要一屏看全班 56 人，1920 宽时是 9 列 × 7 行；
 *   槽位放大到 232/264 就只能排 6 列，一屏只看到 30 来人，老师得来回滚。
 */

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { TeacherCall, TeacherStudent } from "@/lib/apiTeacher";
import { StuCard, keyOf } from "./StuCard";
import Empty from "@/components/ui/Empty";

/* 与 4.1.3 的 `repeat(auto-fill,minmax(168px,1fr)) gap-2.5` + `h-[120px]` 对齐 */
const GAP = 10;
/* ★ 5.0.3：卡片从 4 行小字压到 3 层，120 的高度会剩一条空白带。
   收到 104 —— 1366×768 下一屏从 5 行变 6 行，多看到 6 个学生。 */
const SLOT_H = 104;
const MIN_W = 168;

type Props = {
  list: TeacherStudent[];
  callOf: Map<string, TeacherCall>;
  /** 刚刚有提交、需要闪一下的学生 key */
  freshOf: Set<string>;
  onOpen: (s: TeacherStudent) => void;
  /** 历史遗留的手动顺序（老版本拖出来的）：仍然生效，避免升级后顺序突然变 */
  order: string[];
  /** 卡片黄铃一键结束呼叫 */
  onCloseCall?: (s: TeacherStudent) => void;
};

export default function GridBoard({
  list, callOf, freshOf, onOpen, order, onCloseCall,
}: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  /* 列数随容器宽度变：168 宽起步，1920 宽时 9 列、一屏放完 56 人 */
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

  const cols = Math.max(1, Math.floor((width + GAP) / (MIN_W + GAP)) || 1);
  const slotW = cols > 0 ? Math.max(MIN_W, (width - GAP * (cols - 1)) / cols) : MIN_W;

  /* 渲染顺序：老的手动顺序优先，没在 order 里的（新连上来的学生）补在末尾 */
  const ordered = useMemo(() => {
    const byKey = new Map(list.map((s) => [keyOf(s), s]));
    const out: TeacherStudent[] = [];
    for (const k of order) {
      const s = byKey.get(k);
      if (s) {
        out.push(s);
        byKey.delete(k);
      }
    }
    for (const s of byKey.values()) out.push(s);
    return out;
  }, [list, order]);

  /* 只有"全部班级"时才逐卡显示班级 —— 一屏 56 张卡重复同一个班名是纯噪音 */
  const showKlass = new Set(ordered.map((s) => s.klass)).size > 1;

  const rows = Math.max(1, Math.ceil(ordered.length / cols));
  const height = rows * SLOT_H + (rows - 1) * GAP;

  if (ordered.length === 0) {
    return (
      <Empty
        title="当前没有符合条件的学生"
        hint="把「只看当前在线」关掉，就能看到全部学生"
      />
    );
  }

  return (
    <div ref={wrapRef} className="relative" style={{ height }}>
      {ordered.map((s, i) => {
        const k = keyOf(s);
        const x = (i % cols) * (slotW + GAP);
        const y = Math.floor(i / cols) * (SLOT_H + GAP);
        return (
          <button
            key={k}
            type="button"
            onClick={() => onOpen(s)}
            title={`${s.klass} ${s.student}　　点击查看详情`}
            /* 与卡片同圆角：透明包装按钮不该再画一圈方形光晕（4.3.1） */
            className="glow-off absolute left-0 top-0 block cursor-pointer rounded-[12px] text-left"
            style={{
              width: slotW,
              height: SLOT_H,
              transform: `translate3d(${x}px, ${y}px, 0)`,
            }}
          >
            <StuCard
              s={s}
              call={callOf.get(k)}
              fresh={freshOf.has(k)}
              showKlass={showKlass}
              onCloseCall={onCloseCall}
            />
          </button>
        );
      })}
    </div>
  );
}

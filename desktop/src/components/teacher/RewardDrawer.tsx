/* 发礼包抽屉（5.5.0）
 *
 * ★ 为什么从一级导航降到抽屉：
 *   "激励"这个页签只剩奖励一项（宠物已降级进学情页），而发礼包是**上课时**的动作 ——
 *   选中几个学生/一个组，发完继续看卡片。原来要切走一整页、选完对象再切回来，
 *   动线被切断两次。
 *
 * ★ 实现上原样复用 RewardPage（655 行，含选对象 / 逐份预览 / 发放历史），
 *   只把外壳换成 720px 宽的抽屉 —— 左右分栏在这个宽度下不挤，也不需要重写任何逻辑。
 */

import { useEffect } from "react";
import RewardPage from "@/features/teacher/RewardPage";
import type { TeacherStudent } from "@/lib/apiTeacher";

export default function RewardDrawer({
  students,
  loading,
  klass,
  initialStudents,
  onClose,
}: {
  students: TeacherStudent[];
  loading: boolean;
  klass: string;
  /** 预选名单（从学生抽屉 / 宠物页进来时带上姓名） */
  initialStudents?: string[];
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <>
      <div
        onClick={onClose}
        className="anim-mask-in fixed inset-0 z-[var(--z-drawer-mask)] scrim-base"
        aria-hidden
      />
      <aside
        className="anim-drawer-in fixed top-0 right-0 z-[var(--z-drawer)] flex h-full w-[min(1000px,92vw)] max-w-[96vw] flex-col border-l border-line bg-card shadow-[-8px_0_24px_rgba(27,34,51,.10)]"
        role="dialog"
        aria-label="发礼包"
      >
        <header className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold">发礼包</div>
            <div className="text-[12px] text-ink-faint">
              选对象、填内容、发送；下面能看每份是否送达
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="h-7 shrink-0 rounded-[8px] border border-line px-2.5 text-[12px] text-ink-sub transition-colors dur-fast hover:border-brand/40 hover:text-ink"
          >
            关闭
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <RewardPage
            students={students}
            loading={loading}
            klass={klass}
            initialStudents={initialStudents}
          />
        </div>
      </aside>
    </>
  );
}

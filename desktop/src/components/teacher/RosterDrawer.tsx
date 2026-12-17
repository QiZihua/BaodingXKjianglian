/* 名单抽屉（5.5.0）
 *
 * ★ 为什么从一级导航降成抽屉：
 *   名单是"配置"，不是上课时常盯的东西。原来它占一个侧边栏项，老师上课时
 *   要切走一整页才能改一个名字。现在挂在学生页工具条上 —— 打开、改完、关掉，
 *   底下还是刚才看的那批学生卡片，动线不中断。
 *
 * ★ 实现上直接复用 RosterPage（744 行原样），不重写任何名单逻辑。
 */

import { useEffect } from "react";
import RosterPage from "@/features/teacher/RosterPage";

export default function RosterDrawer({
  klass,
  onClose,
}: {
  klass: string;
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
        className="anim-drawer-in fixed top-0 right-0 z-[var(--z-drawer)] flex h-full w-[980px] max-w-[94vw] flex-col border-l border-line bg-card shadow-[-8px_0_24px_rgba(27,34,51,.10)]"
        role="dialog"
        aria-label="名单管理"
      >
        <header className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold">名单管理</div>
            <div className="text-[12px] text-ink-faint">
              导入花名册、改姓名与机位；改完关掉即可，学生卡片会跟着刷新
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

        {/* ★ 5.5.0：容器必须是 flex 列（不是 overflow-y-auto）。
            原来包在滚动容器里，RosterPage 内部的 min-h-0/flex-1 拿不到确定高度，
            右栏名单表的滚动区高度塌陷 —— 表现为"点了从已有成绩生成没反应"。 */}
        <div className="flex min-h-0 flex-1 flex-col p-4">
          <RosterPage klass={klass} compact />
        </div>
      </aside>
    </>
  );
}

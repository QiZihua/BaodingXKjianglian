import { useId, type ReactNode } from "react";
import { Button } from "@/components/ui/kit";
import { useFocusTrap } from "@/components/ui/focusTrap";

/* 通用模态外壳 —— 2026-11-12 交互规范：**仅用于不可逆重大操作**。

   · 轻确认请用 Popconfirm，边看边编辑请用 Drawer，成功结果请用 Toast，
     长表单多步骤请开独立页面。
   · ★ 点蒙层**永不关闭**（原来 dismissible=true 时会关，导致上课 / 请教 /
     填 IP / 扣分 / 抽屉里填到一半的输入全部丢失）。关闭只能靠明确的按钮。
   · ★ Modal 不响应 ESC（登记框等不可关闭场景必须拦住）；ESC 只由
     Popconfirm / Drawer / Tooltip 处理，且它们的草稿会自动保存。
   · dismissible 现在的语义是「是否显示头部关闭按钮」：身份登记（register）
     传 false，连关闭按钮一起隐藏，只能提交。

   进场动效按定稿 S04：遮罩淡入 240ms、卡片轻微上浮 + 放大到 100%。 */

export default function Modal({
  title,
  subtitle,
  children,
  footer,
  onClose,
  width = 480,
  dismissible = true,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  footer?: ReactNode;
  /** 关闭按钮回调；点蒙层与 ESC 一律不触发它 */
  onClose?: () => void;
  /** 数字 = px；字符串 = 任意 CSS 宽度（如 "min(1180px, 92vw)"） */
  width?: number | string;
  /** false = 连头部关闭按钮也隐藏（身份登记等不可跳过场景） */
  dismissible?: boolean;
}) {
  /* ★ 5.8.3 审查修复：补全对话框语义 + 焦点陷阱。
     以前 Modal 只是视觉覆盖层，没有 role=dialog / aria-modal，键盘 Tab 能跑到
     被遮住的侧栏和列表上（27 个调用点全受影响）。这里补齐语义，并用
     useFocusTrap 把焦点锁在弹窗内，关闭时归还给触发按钮。 */
  const titleId = useId();
  const dialogRef = useFocusTrap<HTMLDivElement>(true);
  return (
    <div className="anim-fade-in absolute inset-0 z-30 flex items-center justify-center bg-overlay/40 p-6">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="anim-pop-in flex max-h-[86%] w-full flex-col overflow-hidden rounded-[12px] border border-line bg-card shadow-[0_18px_60px_rgba(27,34,51,.28)] outline-none"
        style={{ width: "100%", maxWidth: width }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <div id={titleId} className="text-[15px] font-semibold tracking-tight">{title}</div>
            {subtitle ? (
              <div className="mt-1 text-[12px] leading-5 text-ink-sub">
                {subtitle}
              </div>
            ) : null}
          </div>
          {dismissible && (
            <Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>
              关闭
            </Button>
          )}
        </div>

        <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {children}
        </div>

        {footer ? (
          <div className="flex items-center gap-2 border-t border-line bg-card-alt px-5 py-3">
            {footer}
          </div>
        ) : null}
      </div>
    </div>
  );
}

import { useEffect, type ReactNode } from "react";
import Modal from "@/components/Modal";
import { Button } from "@/components/ui/kit";

/* 通用确认框（3.x ui_dialogs.ask_confirm 的 4.0 版）。

   3.x 的确认框有两种语气：
     · danger=True  → 按钮写「继续 / 清除」这类动词，标题是事情名；
     · danger=False → 按钮写「确定 / 取消」。
   这里保持同一口径：**按钮上写动词**（不是"确定"），让人一眼知道点了会发生什么。 */

export default function ConfirmDialog({
  title,
  body,
  okText,
  cancelText = "取消",
  danger = false,
  onOk,
  onCancel,
  children,
}: {
  title: string;
  /** 正文（可多行） */
  body: string;
  /** 可选补充内容（例如归档名称输入框） */
  children?: ReactNode;
  /** 必填：写具体动作（「重置」「归档并结束本堂课」），不要「确定 / 是」 */
  okText: string;
  cancelText?: string;
  danger?: boolean;
  onOk: () => void;
  onCancel: () => void;
}) {
  /* ★ 5.8.3 审查修复：确认框是"可取消"的，键盘用户按 ESC 应当等同点「取消」。
     Modal 本身刻意不响应 ESC（身份登记等不可关闭场景要拦住），所以这一层单独补。 */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  return (
    <Modal
      title={title}
      width={440}
      onClose={onCancel}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel}>
            {cancelText}
          </Button>
          <Button
            variant={danger ? "danger" : "primary"}
            className="ml-auto"
            onClick={onOk}
          >
            {okText}
          </Button>
        </>
      }
    >
      <div className="whitespace-pre-wrap text-[13px] leading-6 text-ink">{body}</div>
      {children}
    </Modal>
  );
}

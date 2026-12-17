import { useState } from "react";
import Modal from "@/components/Modal";
import { Button } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import type { AboutInfo } from "@/lib/api";
import { APP_VERSION } from "@/lib/version";

/* 「关于」窗口。
   4.0 里由 3.x 的「设置」改名而来，内容沿用 3.x 的四页（功能 / 使用方法 / 致谢 / 免责声明）。
   ★ 用户拍板：4.0 里**去掉「使用方法」一页**（操作步骤在界面里一步步有提示，
     另立一册反而过时），只留 功能 / 致谢 / 免责声明 三页。
   正文由内核 /api/about 下发（内容真源是 3.x 的 src/version.py，两端共用），
   前端不复制一份文案，避免两边说法不一致。 */

const TABS = [
  { key: "features", label: "功能" },
  { key: "thanks", label: "致谢" },
  { key: "disclaimer", label: "免责声明" },
] as const;

export default function AboutDialog({
  info,
  onClose,
}: {
  info: AboutInfo | null;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("features");
  const [copied, setCopied] = useState(false);

  const copyContact = async () => {
    if (!info) return;
    try {
      await navigator.clipboard.writeText(info.contact);
    } catch {
      /* 剪贴板不可用（权限/非安全上下文）：下面的提示里仍然有邮箱 */
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2500);
  };

  const body = (): string => {
    if (!info) return "";
    if (tab === "features") {
      // 功能页后面接一段「4.0 变化」：原「使用方法」页里的这段说明不能跟着删掉
      return info.changes
        ? `${info.features}\n\n${info.changes}`
        : info.features;
    }
    if (tab === "thanks") return info.thanks;
    return info.disclaimer + "\n\n开发者联系方式\n邮箱：" + info.contact;
  };

  return (
    <Modal
      title="关于"
      size="L"
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={copyContact} title={info?.contact}>
            {copied ? "已复制联系方式" : "复制联系方式"}
          </Button>
          <span className="text-[12px] text-ink-faint">
            {copied ? `邮箱：${info?.contact ?? ""}` : info?.contact ?? ""}
          </span>
          <Button variant="primary" className="ml-auto" onClick={onClose}>
            关闭
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <div className="text-[20px] font-semibold tracking-tight">
            {info?.app ?? "信考讲练学生端"}
          </div>
          <div className="mt-1 text-[12px] text-brand">
            版本 v{info?.version ?? APP_VERSION}　内核 {info?.kernel_version ?? "—"}　
            默认练习环境：{info?.office ?? "—"}
            {info?.bank_name ? `　当前题库：${info.bank_name}` : "　当前题库：（未找到）"}
            {info?.content_label ? `（内容版 ${info.content_label}）` : ""}
          </div>
        </div>

        <div className="flex items-center gap-1 border-b border-line">
          {TABS.map((t) => (
            <button type="button"
              key={t.key}
              onClick={() => setTab(t.key)}
              className={cn(
                "rounded-t-[8px] px-3 py-1.5 text-[13px] transition-colors",
                tab === t.key
                  ? "border-b-2 border-brand font-medium text-brand-dark"
                  : "text-ink-sub hover:bg-card-alt",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="max-h-[46vh] overflow-y-auto whitespace-pre-wrap text-[12px] leading-6 text-ink">
          {body()}
        </div>
      </div>
    </Modal>
  );
}

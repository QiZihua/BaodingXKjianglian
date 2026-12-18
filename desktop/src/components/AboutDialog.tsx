import { useState } from "react";
import Modal from "@/components/Modal";
import { Button, TextInput } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { post, type AboutInfo } from "@/lib/api";
import { invoke, isShell } from "@/lib/tauri";
import { APP_VERSION } from "@/lib/version";

/* 「关于」窗口。
   4.0 里由 3.x 的「设置」改名而来，内容沿用 3.x 的四页（功能 / 使用方法 / 致谢 / 免责声明）。
   ★ 用户拍板：4.0 里**去掉「使用方法」一页**（操作步骤在界面里一步步有提示，
     另立一册反而过时），只留 功能 / 致谢 / 免责声明 三页。
   正文由内核 /api/about 下发（内容真源是 3.x 的 src/version.py，两端共用），
   前端不复制一份文案，避免两边说法不一致。

   ★ 6.1：这一页多了一个「导出运行日志」。
     学生端导出前要填开发者邮箱当门禁（src/support.py），防止好奇的学生
     反复点这个功能。邮箱仍然显示在页脚，但做成**不可复制**——
     学生要手抄 liyang_lssz@outlook.com 这 20 多个字符，够麻烦了；
     门禁挡的是「顺手点一下」，不是有心破解的人，所以不必把地址藏起来。 */

/** 可见但不可复制的一段文字：挡住选中、右键、拖拽和 Ctrl+C。
    用 CSS 之外再拦一次事件，是因为 select-none 在部分 WebView 里
    仍能被「全选页面」带出去。 */
function LockedText({ text }: { text: string }) {
  return (
    <span
      className="select-none font-medium text-ink"
      draggable={false}
      onCopy={(e) => e.preventDefault()}
      onCut={(e) => e.preventDefault()}
      onContextMenu={(e) => e.preventDefault()}
      onDragStart={(e) => e.preventDefault()}
    >
      {text}
    </span>
  );
}

const TABS = [
  { key: "features", label: "功能" },
  { key: "thanks", label: "致谢" },
  { key: "disclaimer", label: "免责声明" },
] as const;

const fmtKb = (n?: number) => {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1048576) return `${(v / 1024).toFixed(0)} KB`;
  return `${(v / 1048576).toFixed(1)} MB`;
};

export default function AboutDialog({
  info,
  onClose,
}: {
  info: AboutInfo | null;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("features");

  // 导出运行日志（6.1）
  const [expOpen, setExpOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState("");
  const [done, setDone] = useState<{ path: string; name: string; size: number } | null>(null);

  const runExport = async () => {
    if (busy) return;
    const mail = email.trim();
    if (!mail) {
      setHint("请填写开发者邮箱");
      return;
    }
    setHint("");
    let dir = "";
    if (isShell()) {
      try {
        dir = (await invoke<string | null>("pick_folder", {
          title: "选择日志存放位置",
        })) || "";
      } catch {
        dir = "";
      }
    }
    if (!dir) return;
    setBusy(true);
    try {
      const r = await post<{ path: string; name: string; size: number }>(
        "/api/diag/export", { dir, email: mail });
      setDone(r);
      setExpOpen(false);
    } catch (e) {
      setHint((e as Error).message || "导出失败，换个位置再试");
    } finally {
      setBusy(false);
    }
  };

  const reveal = async () => {
    if (!done) return;
    try {
      await invoke("reveal_path", { path: done.path });
    } catch {
      /* 打不开就靠路径本身 */
    }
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
    return info.disclaimer;
  };

  return (
    <Modal
      title="关于"
      size="L"
      onClose={onClose}
      footer={
        <>
          <span className="text-[12px] text-ink-faint">
            遇到问题：<LockedText text={info?.contact ?? ""} />
            　也可以用上面的「导出运行日志」把日志交给老师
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

        {/* ------------------------------------------------ 导出运行日志（6.1） */}
        <div className="rounded-[8px] border border-dashed border-line-strong px-3 py-2.5">
          {done ? (
            <div className="rounded-[8px] bg-ok-soft px-3 py-2">
              <div className="text-[12px] font-medium text-ok">
                已导出 · {done.name} · {fmtKb(done.size)}
              </div>
              <div className="mt-1 break-all text-[12px] text-ink-sub">{done.path}</div>
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <Button size="sm" variant="secondary" onClick={() => void reveal()}>
                  打开所在文件夹
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setDone(null)}>
                  再导一份
                </Button>
              </div>
              <div className="mt-2 text-[12px] text-ink-sub">
                把这个 zip 交给老师，或发到：<LockedText text={info?.contact ?? ""} />
              </div>
            </div>
          ) : !expOpen ? (
            <div className="flex items-center gap-3">
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium">导出运行日志</div>
                <div className="mt-0.5 text-[12px] text-ink-faint">
                  把这台电脑的运行状态和日志打包，交给老师排查问题
                </div>
              </div>
              <Button size="sm" variant="secondary" onClick={() => setExpOpen(true)}>
                导出
              </Button>
            </div>
          ) : (
            <div>
              <div className="text-[13px] font-medium">导出运行日志</div>
              <div className="mt-1 text-[12px] leading-relaxed text-ink-sub">
                这个功能需要老师在场。请填写开发者邮箱后再导出 ——
                连续填错 3 次会被暂停 1 分钟。
              </div>
              <div className="mt-2 flex items-center gap-2">
                <TextInput
                  value={email}
                  onChange={(v) => setEmail(v)}
                  placeholder="开发者邮箱"
                  className="flex-1"
                  autoFocus
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void runExport();
                  }}
                />
                <Button size="sm" variant="primary" disabled={busy} onClick={() => void runExport()}>
                  {busy ? "正在打包…" : "导出"}
                </Button>
                <Button size="sm" variant="ghost" disabled={busy}
                  onClick={() => { setExpOpen(false); setHint(""); }}>
                  取消
                </Button>
              </div>
              {hint ? (
                <div className="mt-1.5 rounded-[8px] bg-danger-soft px-2.5 py-1.5 text-[12px] text-danger">
                  {hint}
                </div>
              ) : null}
            </div>
          )}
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

        <div className="max-h-[40vh] overflow-y-auto whitespace-pre-wrap text-[12px] leading-6 text-ink">
          {body()}
        </div>
      </div>
    </Modal>
  );
}
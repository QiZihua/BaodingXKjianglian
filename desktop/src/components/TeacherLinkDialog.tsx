import { useState } from "react";
import { useDraft } from "@/components/ui/feedback";
import Modal from "@/components/Modal";
import { Button, Switch, TextInput } from "@/components/ui/kit";

/* 教师机连接设置（3.x「设置 → 网络设置」搬过来的）。

   3.x 那一页在设置窗口里；4.0 没有设置窗口，所以改成**点顶栏那个「教师机」徽标**
   就开这个窗 —— 找不到教师机时最自然的入口就是那个状态位本身。

   字段与 3.x 一致：
     · 教师机 IP（自动发现不到时手填；留空 = 回到自动发现）
     · 上报开关（关掉后判分只存本机，不往教师端发） */

export default function TeacherLinkDialog({
  status,
  connected,
  host,
  port,
  enabled,
  busy,
  onSave,
  onCancel,
}: {
  status: string;
  connected: boolean;
  host: string;
  port: number;
  enabled: boolean;
  busy?: boolean;
  onSave: (v: { host: string; port: number; enabled: boolean }) => void;
  onCancel: () => void;
}) {
  /* 2026-11-12 交互规范：表单草稿自动保存。关掉再开不丢填过的 IP / 端口，
     提交成功后清掉。保留原有 setIp/setP/setOn 形态，下面的表单不用改。 */
  const [draft, setDraft, clearDraft] = useDraft("teacher-link", {
    host,
    port: port ? String(port) : "",
    enabled,
  });
  const ip = draft.host;
  const p = draft.port;
  const on = draft.enabled;
  const setIp = (v: string) => setDraft((d) => ({ ...d, host: v }));
  const setP = (v: string) => setDraft((d) => ({ ...d, port: v }));
  const setOn = (v: boolean) => setDraft((d) => ({ ...d, enabled: v }));
  const [touched, setTouched] = useState(false);
  const portError = p.trim()
    ? !/^\d+$/.test(p.trim()) || Number(p) < 1 || Number(p) > 65535
      ? "端口需为 1–65535 的数字"
      : ""
    : "";

  const save = () => {
    setTouched(true);
    if (portError) return;
    const num = Number(p);
    onSave({
      host: ip.trim(),
      port: p.trim() && Number.isFinite(num) ? num : 0,
      enabled: on,
    });
    clearDraft();
  };

  return (
    <Modal
      title="教师机连接"
      subtitle="机房内学生端会自动发现教师机；发现不到时可手填教师机 IP。"
      width={440}
      onClose={onCancel}
      footer={
        <>
          <Button variant="ghost" disabled={busy} onClick={onCancel}>
            取消
          </Button>
          <Button variant="primary" className="ml-auto" disabled={busy} onClick={save}>
            {busy ? "连接中…" : "保存并连接"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="flex items-center gap-2 rounded-[8px] bg-card-alt px-3 py-2 text-[13px]">
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${connected ? "bg-ok" : "bg-warn"}`}
          />
          <span className="text-ink">{status}</span>
        </div>

        <label className="flex items-center gap-3">
          <span className="w-[92px] shrink-0 text-[13px] text-ink-sub">教师机 IP：</span>
          <TextInput
            value={ip}
            onChange={setIp}
            placeholder="留空 = 自动发现"
            ariaLabel="教师机 IP（留空自动发现）"
            className="flex-1"
          />
        </label>

        <div className="flex items-start gap-3">
          <span className="w-[92px] shrink-0 pt-2 text-[13px] text-ink-sub">端口：</span>
          <div className="min-w-0 flex-1">
            <TextInput
              value={p}
              onChange={setP}
              placeholder="默认 19100"
              ariaLabel="教师端端口"
              inputMode="numeric"
              invalid={touched && !!portError}
              ariaDescribedBy={touched && portError ? "teacher-link-port-error" : undefined}
              className="tnum w-[140px]"
              onBlur={() => setTouched(true)}
            />
            {touched && portError ? (
              <div id="teacher-link-port-error" role="alert" className="mt-1 text-[11px] text-danger">
                {portError}
              </div>
            ) : (
              <div className="mt-1 text-[10.5px] text-ink-faint">默认 19100；留空 = 使用默认端口。</div>
            )}
          </div>
        </div>

        <div className="flex items-start gap-3">
          <span className="w-[92px] shrink-0 pt-0.5 text-[13px] text-ink-sub">上报开关：</span>
          <Switch
            on={on}
            onChange={setOn}
            label={on ? "已开启（教师端开着就自动生效）" : "已关闭（成绩只存本机）"}
            ariaLabel="上报开关"
          />
        </div>

        <div className="text-[12px] leading-5 text-ink-faint">
          在家练习连不上教师端时，本功能自动跳过，做题、判分、成绩记录完全不受影响。
        </div>
      </div>
    </Modal>
  );
}

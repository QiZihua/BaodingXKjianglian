/* 顶栏与步骤条之间的三根"细条"（5.9.0 P1 · 从 StudentMain 搬出）
 *
 *   TeacherLinkStrip    教师端连接状态 + 四步链路（讲题/离线版不出现）
 *   OfflineStrip        内核未连接、当前是演示数据
 *   TeachProgressBanner 讲题接续：换班后一眼看到上次讲到哪（含"标记讲到此处"）
 *
 * 三根都是"不弹窗、不挡操作"的常驻条，任何一根挡住做题都会被现场骂，
 * 所以它们的显示条件写在这里，改的时候一并看条件。
 */
import { Badge, Button } from "@/components/ui/kit";
import type { TeachProgress } from "@/lib/apiTeacher";
import { klassLabel } from "@/lib/format";
import { cn } from "@/lib/cn";

export function TeacherLinkStrip({
  visible,
  connected,
  status,
  host,
  total,
  step,
}: {
  /** 非讲题、非离线时才显示 */
  visible: boolean;
  connected: boolean;
  status: string;
  host: string;
  total: number;
  step: number;
}) {
  if (!visible) return null;
  const current = step >= 3 ? 3 : step >= 2 ? 2 : 0;
  return (
    <div
      className={cn(
        "flex h-8 shrink-0 items-center gap-3 border-b px-4 text-[12px]",
        connected
          ? "border-ok/20 bg-ok-soft text-ok"
          : "border-danger/20 bg-danger-soft text-danger",
      )}
    >
      {connected ? (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="h-3.5 w-3.5 shrink-0">
          <path d="M5 12.5a10 10 0 0114 0M8.5 16a5 5 0 017 0M12 20h.01" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="h-3.5 w-3.5 shrink-0">
          <path d="M2 8.8a15 15 0 0111-4.8c2.2 0 4.3.5 6.1 1.5M5 12.5a10 10 0 0111.5-1.7M8.5 16a5 5 0 014.8-.6M12 20h.01M2 2l20 20" />
        </svg>
      )}
      <span className="min-w-0 truncate">
        {connected
          ? `已连接教师端 · ${host || "自动发现"} · 本机题库 ${total} 题`
          : `教师端暂时连不上（${status}） · 判分在本机，成绩恢复后补交`}
      </span>
      <span className="ml-auto flex shrink-0 items-center gap-1 text-[11px] opacity-90">
        {["看题面", "拉素材", "做题", "交卷判分"].map((label, i) => (
          <span
            key={label}
            className={cn(
              "rounded-full px-2 py-0.5",
              i === current && "bg-card font-semibold",
              i < current && "opacity-70",
            )}
          >
            {i + 1} {label}
          </span>
        ))}
      </span>
    </div>
  );
}

export function OfflineStrip({ visible, error }: { visible: boolean; error: string }) {
  if (!visible) return null;
  return (
    <div className="flex h-8 shrink-0 items-center gap-2 border-b border-warn/20 bg-warn-soft px-4 text-[12px] text-ink-sub">
      <span className="text-warn">●</span>
      内核未连接：{error} 当前显示演示数据，接上内核后自动切换为真实题库。
    </div>
  );
}

export function TeachProgressBanner({
  progress,
  noteOpen,
  note,
  busy,
  onToggleNote,
  onChangeNote,
  onSave,
  onJump,
}: {
  progress: TeachProgress | null;
  noteOpen: boolean;
  note: string;
  busy: boolean;
  onToggleNote: () => void;
  onChangeNote: (v: string) => void;
  onSave: () => void;
  onJump: (qid: number) => void;
}) {
  if (!progress) return null;
  return (
    <div className="shrink-0 border-b border-brand/20 bg-info px-4 py-2 text-[12px]">
      <div className="flex items-center justify-between gap-3">
        <span className="flex min-w-0 items-center gap-2">
          <span className="shrink-0 font-semibold">{klassLabel(progress.klass)}</span>
          <span className="truncate text-ink-sub">
            上次讲到 <b>{progress.qtitle || `题目 #${progress.qid}`}</b> #{progress.qid}
          </span>
          {progress.note ? (
            <span className="truncate text-ink-faint">· {progress.note}</span>
          ) : null}
          {progress.source === "auto" ? <Badge tone="warn">自动推断</Badge> : null}
        </span>
        <span className="flex shrink-0 gap-1.5">
          <Button size="sm" variant="ghost" onClick={onToggleNote}>
            标记讲到此处
          </Button>
          <Button size="sm" variant="secondary" onClick={() => onJump(progress.qid)}>
            跳到这题 →
          </Button>
        </span>
      </div>
      {noteOpen ? (
        <div className="mt-2 flex items-center gap-2">
          <input
            value={note}
            onChange={(e) => onChangeNote(e.target.value)}
            placeholder="备注（选填，如：下次从排序继续）"
            className="h-8 min-w-0 flex-1 rounded-[8px] border border-line bg-card px-2 text-[12px]"
          />
          <Button size="sm" variant="primary" disabled={busy} onClick={onSave}>
            {busy ? "保存中…" : "保存"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
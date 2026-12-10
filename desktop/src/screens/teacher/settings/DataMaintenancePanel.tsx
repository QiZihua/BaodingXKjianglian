/* 教师端 · 数据源维护（5.3.5）：体检 / 预览 / 备份 / 回收站 / 审计。 */
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import {
  dataMaintenanceApi, type Finding, type Inventory, type LogItem,
  type QuarantineItem, type RowItem,
} from "@/lib/dataMaintenanceApi";

const COL_LABELS: Record<string, string> = {
  id: "ID", klass: "班级", student: "姓名", student_raw: "原始姓名",
  label: "节次", ts: "时间", started_at: "开始", ended_at: "结束",
  created_at: "录入时间", reports: "作答数", seen: "在座数", calls: "呼叫数",
  demo: "演示", qid: "题号", subject: "科目", score: "得分", total: "满分",
  source: "来源", batch: "批次", updated_at: "更新时间", seat: "机位",
};
const colLabel = (c: string) => COL_LABELS[c] || c;
const fmt = (ts?: number) => ts ? new Date(ts * 1000).toLocaleString("zh-CN") : "—";
const cell = (v: unknown) => {
  if (v === null || v === undefined || v === "") return "—";
  const s = typeof v === "object" ? JSON.stringify(v) : String(v);
  return s.length > 42 ? s.slice(0, 42) + "…" : s;
};

export default function DataMaintenancePanel() {
  const [inv, setInv] = useState<Inventory | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [kind, setKind] = useState("");
  const [rows, setRows] = useState<RowItem[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [reason, setReason] = useState("");
  const [sub, setSub] = useState<"scan" | "trash" | "log">("scan");
  const [trash, setTrash] = useState<QuarantineItem[]>([]);
  const [logs, setLogs] = useState<LogItem[]>([]);
  const [purgeId, setPurgeId] = useState<number | null>(null);
  const [confirm, setConfirm] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const loadRows = useCallback(async (k: string, preserve = false) => {
    if (!k) { setRows([]); setColumns([]); return; }
    try {
      const r = await dataMaintenanceApi.rows(k);
      setRows(r.items || []); setColumns(r.columns || []);
      if (!preserve) setSelected(new Set());
      else setSelected((prev) => new Set([...prev].filter((id) => (r.items || []).some((x) => Number(x.id) === id))));
    } catch (e) { setMsg((e as Error).message); }
  }, []);

  const load = useCallback(async (opts?: { silent?: boolean; preserve?: boolean }) => {
    const silent = !!opts?.silent;
    const preserve = !!opts?.preserve;
    if (!silent) setBusy(true);
    try {
      const [i, s, q, l] = await Promise.all([
        dataMaintenanceApi.inventory(), dataMaintenanceApi.scan(),
        dataMaintenanceApi.quarantineList(), dataMaintenanceApi.log(),
      ]);
      setInv(i); setFindings(s.findings || []); setTrash(q.items || []); setLogs(l.items || []);
      if (preserve) {
        await loadRows(kind, true);
      } else {
        const first = (s.findings || []).find((f) => f.actionable && f.count > 0);
        const k = first?.type || kind || "";
        setKind(k);
        await loadRows(k);
      }
    } catch (e) { setMsg((e as Error).message); }
    finally { if (!silent) setBusy(false); }
  }, [kind, loadRows]);

  useEffect(() => { void load(); }, []);
  // 5.3.7：维护页 5 秒静默刷新；老师切换别的页面操作时也能看到数据变化。
  useEffect(() => {
    const id = window.setInterval(() => {
      if (!busy && document.visibilityState === "visible") void load({ silent: true, preserve: true });
    }, 5000);
    return () => window.clearInterval(id);
  }, [busy, load]);

  const backup = async () => {
    setBusy(true);
    try {
      const r = await dataMaintenanceApi.backup();
      setMsg(`已备份：${r.path}`);
    } catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  };

  const quarantine = async () => {
    if (!selected.size) { setMsg("请先勾选需要清理的记录。"); return; }
    if (selected.size > 10 && !reason.trim()) {
      setMsg("一次清理超过 10 条，请填写清理原因。");
      return;
    }
    setBusy(true);
    try {
      const items = Array.from(selected).map((id) => ({ type: kind, refId: id }));
      const r = await dataMaintenanceApi.quarantine(items, reason);
      setMsg(`已隔离 ${r.moved.length} 条；拒绝 ${r.refused.length} 条。备份：${r.backup.path}`);
      await load();
    } catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  };

  const restore = async (id: number) => {
    setBusy(true);
    try {
      const r = await dataMaintenanceApi.restore([id]);
      setMsg(`已恢复 ${r.restored.length} 条。`);
      await load();
    } catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  };

  const purge = async (id: number) => {
    if (confirm !== "PURGE") { setMsg("请输入 PURGE 确认永久删除。"); return; }
    setBusy(true);
    try {
      await dataMaintenanceApi.purge([id], "PURGE");
      setPurgeId(null); setConfirm(""); setMsg("已永久删除。");
      await load();
    } catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  };

  const toggle = (id: number) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    setSelected(next);
  };

  const active = findings.find((f) => f.type === kind);

  return (
    <div className="space-y-3 text-[12px]">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-[15px] font-semibold">数据源维护</h2>
        <span className="text-ink-sub">体检只读 · 删除先备份 · 回收站可恢复</span>
        <Badge tone="ok">自动刷新 5s</Badge>
        <div className="ml-auto flex gap-2">
          <Button size="sm" disabled={busy} onClick={() => void backup()}>导出备份</Button>
          <Button size="sm" variant="warn" disabled={busy} onClick={() => void load()}>重新体检</Button>
        </div>
      </div>

      <div className="grid grid-cols-4 gap-3">
        <Card><div className="text-ink-sub">数据库</div><b className="break-all">{inv?.path || "—"}</b><div className="text-[11px] text-ink-sub">{inv?.size ?? 0} 字节</div></Card>
        <Card><div className="text-ink-sub">表 / 行数</div><b>{inv?.tables.length ?? 0} / {inv?.totalRows ?? 0}</b></Card>
        <Card><div className="text-ink-sub">风险项</div><b className="text-warn">{findings.reduce((n, f) => n + f.count, 0)}</b></Card>
        <Card><div className="text-ink-sub">回收站</div><b>{trash.length}</b><div className="text-[11px] text-ink-sub">待处理</div></Card>
      </div>

      <div className="flex gap-2">
        {([
          ["scan", "风险清单"], ["trash", "回收站"], ["log", "审计日志"],
        ] as const).map(([k, label]) => (
          <button key={k} type="button" aria-pressed={sub === k} disabled={busy} onClick={() => setSub(k)}
            className={`rounded-[8px] border px-3 py-1.5 text-[12px] disabled:cursor-not-allowed disabled:opacity-55 ${sub === k
              ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-sub"}`}>
            {label}
          </button>
        ))}
      </div>

      {sub === "scan" ? (
        <>
          <div className="flex flex-wrap gap-1.5">
            {findings.map((f) => (
              <button key={f.type} type="button" aria-pressed={kind === f.type} disabled={busy} onClick={() => { setKind(f.type); void loadRows(f.type); }}
                className={`rounded-full border px-2.5 py-1 text-[11.5px] disabled:cursor-not-allowed disabled:opacity-55 ${kind === f.type
                  ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-sub"}`}>
                {f.label} {f.count}
              </button>
            ))}
          </div>
          {active && !active.actionable ? (
            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2 text-ink-sub">
              这类数据只提示、默认不清理，避免误删名单。
            </div>
          ) : null}
          <div className="overflow-x-auto rounded-[10px] border border-line">
            <table className="w-full text-left">
              <thead className="text-[11px] text-ink-sub">
                <tr>
                  <th>
                    <input type="checkbox" aria-label="全选当前页"
                      checked={!!rows.length && selected.size === rows.length}
                      onChange={() => setSelected(selected.size === rows.length ? new Set() : new Set(rows.map((r) => Number(r.id))))} />
                  </th>
                  {columns.slice(0, 6).map((c) => <th key={c}>{colLabel(c)}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={String(r.id)} className="border-t border-line">
                    <td><input type="checkbox" checked={selected.has(Number(r.id))}
                      onChange={() => toggle(Number(r.id))} /></td>
                    {columns.slice(0, 6).map((c) => <td key={c}>{cell(r[c])}</td>)}
                  </tr>
                ))}
                {!rows.length ? <tr><td colSpan={7} className="py-4 text-center text-ink-sub">未发现该类风险记录</td></tr> : null}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <TextInputInline value={reason} onChange={setReason} placeholder="清理原因（>10 条必填）" />
            <Button size="sm" variant="warn" disabled={busy || !selected.size}
              onClick={() => void quarantine()}>批量移入回收站</Button>
            <span className="text-ink-sub">已选 {selected.size} 条 · 系统自动生成备份</span>
          </div>
        </>
      ) : null}

      {sub === "trash" ? (
        <div className="space-y-2">
          {trash.map((t) => (
            <Card key={t.id} className="flex flex-wrap items-center gap-2">
              <Badge>{t.table}</Badge><span>#{t.refId}</span>
              <span className="text-ink-sub">{t.klass || "—"} · {t.student || "—"}</span>
              <span className="text-ink-sub">{fmt(t.deletedAt)} · {t.reason || "无原因"}</span>
              <div className="ml-auto flex gap-2">
                <Button size="sm" disabled={busy} onClick={() => void restore(t.id)}>恢复</Button>
                <Button size="sm" variant="danger" disabled={busy}
                  onClick={() => { setPurgeId(t.id); setConfirm(""); }}>永久删除</Button>
              </div>
              {purgeId === t.id ? (
                <div className="flex w-full items-center gap-2 border-t border-line pt-2">
                  <span className="text-danger">输入 PURGE 确认：</span>
                  <TextInputInline value={confirm} onChange={setConfirm} placeholder="PURGE" />
                  <Button size="sm" variant="danger" disabled={busy}
                    onClick={() => void purge(t.id)}>确认永久删除</Button>
                  <Button size="sm" disabled={busy} onClick={() => setPurgeId(null)}>取消</Button>
                </div>
              ) : null}
            </Card>
          ))}
          {!trash.length ? <div className="rounded-[10px] border border-line bg-card-alt p-4 text-center text-ink-sub">回收站为空</div> : null}
        </div>
      ) : null}

      {sub === "log" ? (
        <div className="overflow-x-auto rounded-[10px] border border-line">
          <table className="w-full text-left">
            <thead className="text-[11px] text-ink-sub"><tr><th>时间</th><th>操作</th><th>详情</th><th>操作人</th></tr></thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.id} className="border-t border-line">
                  <td>{fmt(l.createdAt)}</td><td>{l.action}</td>
                  <td>{cell(l.detail)}</td><td>{l.operator}</td>
                </tr>
              ))}
              {!logs.length ? <tr><td colSpan={4} className="py-4 text-center text-ink-sub">暂无操作记录</td></tr> : null}
            </tbody>
          </table>
        </div>
      ) : null}

      {msg ? <div className="break-all rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-sub">{msg}</div> : null}
      <div className="text-[11px] text-ink-faint">保护规则：进行中的课堂、近 7 天作答、含记录的归档、班级簿与系统设置不可删除。</div>
    </div>
  );
}

function TextInputInline({ value, onChange, placeholder }: {
  value: string; onChange: (v: string) => void; placeholder?: string;
}) {
  return <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder}
    className="h-8 rounded-[7px] border border-line bg-card px-2 text-[12px]" />;
}

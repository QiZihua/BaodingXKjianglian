/* 教师端 · 数据源维护（5.5.0 重写：体检 / 预览 / 备份 / 回收站 / 审计）
 *
 * ★ 这次重写解决了两个具体抱怨：
 *
 *   ①「删除了条目 依然存在」—— 真相不是删除没生效，是**后端拒绝了**。
 *      `_protect()` 有保护规则（近 7 天作答、进行中的课堂、含记录的归档、
 *      系统设置…），旧前端完全不知道哪些行受保护：勾上点清理 → 后端
 *      `moved=0, refused=[{reason:"近 7 天数据不可删除"}]` → 列表没变，
 *      而拒绝原因只在页面底部一行小字里。老师看到的就是"我删了它还在"。
 *      现在 `data_rows` 把每行的 `_protected` 原因一起返回：
 *      受保护行勾选框禁用、行淡出、右侧标「受保护」并悬停说明原因；
 *      全选只选可删的；清理后结果走 toast，明确区分"已移入"和"被拒绝"。
 *
 *   ②「界面太简陋」—— 旧版四处是裸 `<Card>` 直接塞文字、表格无内边距、
 *      分段控件是手搓的圆角按钮。这版统一到软件其它页面的语言：
 *      muted 指标卡、Tabs 组件、带 hover 与斑马纹的表格、Empty 空态。
 */

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Tabs, TextInput } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { useToast } from "@/components/ui/feedback";
import {
  dataMaintenanceApi, type Finding, type Inventory, type LogItem,
  type QuarantineItem, type RowItem,
} from "@/lib/dataMaintenanceApi";
import { cn } from "@/lib/cn";

const COL_LABELS: Record<string, string> = {
  id: "ID", klass: "班级", student: "姓名", student_raw: "原始姓名",
  label: "节次", ts: "时间", started_at: "开始", ended_at: "结束",
  created_at: "录入时间", reports: "作答数", seen: "在座数", calls: "呼叫数",
  demo: "演示", qid: "题号", subject: "科目", score: "得分", total: "满分",
  source: "来源", batch: "批次", updated_at: "更新时间", seat: "机位",
};
/** 右对齐的数值列（表格里数字左对齐最难扫） */
const NUM_COLS = new Set(["id", "reports", "seen", "calls", "qid", "score", "total", "demo", "seat"]);

const colLabel = (c: string) => COL_LABELS[c] || c;
const fmt = (ts?: number) => (ts ? new Date(ts * 1000).toLocaleString("zh-CN") : "—");
const cell = (v: unknown) => {
  if (v === null || v === undefined || v === "") return "—";
  const s = typeof v === "object" ? JSON.stringify(v) : String(v);
  return s.length > 42 ? s.slice(0, 42) + "…" : s;
};
const fmtSize = (n?: number) => {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1048576) return `${(v / 1024).toFixed(0)} KB`;
  return `${(v / 1048576).toFixed(1)} MB`;
};

const SUBS = [
  { key: "scan", label: "风险清单" },
  { key: "trash", label: "回收站" },
  { key: "log", label: "审计日志" },
];

export default function DataMaintenancePanel() {
  const toast = useToast();
  const [inv, setInv] = useState<Inventory | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [kind, setKind] = useState("");
  const [rows, setRows] = useState<RowItem[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [reason, setReason] = useState("");
  const [sub, setSub] = useState<string>("scan");
  const [trash, setTrash] = useState<QuarantineItem[]>([]);
  const [logs, setLogs] = useState<LogItem[]>([]);
  const [purgeId, setPurgeId] = useState<number | null>(null);
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);

  const loadRows = useCallback(async (k: string, preserve = false) => {
    if (!k) {
      setRows([]);
      setColumns([]);
      return;
    }
    try {
      const r = await dataMaintenanceApi.rows(k);
      const items = r.items || [];
      setRows(items);
      setColumns(r.columns || []);
      if (!preserve) {
        setSelected(new Set());
      } else {
        // 只保留「仍存在且仍可删」的勾选，避免勾着被保护行去点清理
        setSelected((prev) => new Set(
          [...prev].filter((id) => items.some((x) => Number(x.id) === id && !x._protected)),
        ));
      }
    } catch (e) {
      toast.push({ message: (e as Error).message || "读取记录失败", tone: "danger" });
    }
  }, [toast]);

  const load = useCallback(async (opts?: { silent?: boolean; preserve?: boolean }) => {
    const silent = !!opts?.silent;
    const preserve = !!opts?.preserve;
    if (!silent) setBusy(true);
    try {
      const [i, s, q, l] = await Promise.all([
        dataMaintenanceApi.inventory(), dataMaintenanceApi.scan(),
        dataMaintenanceApi.quarantineList(), dataMaintenanceApi.log(),
      ]);
      setInv(i);
      setFindings(s.findings || []);
      setTrash(q.items || []);
      setLogs(l.items || []);
      if (preserve) {
        await loadRows(kind, true);
      } else {
        const first = (s.findings || []).find((f) => f.actionable && f.count > 0);
        const k = first?.type || kind || "";
        setKind(k);
        await loadRows(k);
      }
    } catch (e) {
      if (!silent) toast.push({ message: (e as Error).message || "体检失败", tone: "danger" });
    } finally {
      if (!silent) setBusy(false);
    }
  }, [kind, loadRows, toast]);

  useEffect(() => { void load(); }, []);
  useEffect(() => {
    const id = window.setInterval(() => {
      if (!busy && document.visibilityState === "visible") {
        void load({ silent: true, preserve: true });
      }
    }, 5000);
    return () => window.clearInterval(id);
  }, [busy, load]);

  const backup = async () => {
    setBusy(true);
    try {
      const r = await dataMaintenanceApi.backup();
      toast.push({ message: `已备份到 ${r.path}`, detail: fmtSize(r.size), tone: "ok" });
    } catch (e) {
      toast.push({ message: (e as Error).message || "备份失败", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const quarantine = async () => {
    if (!selected.size) return;
    if (selected.size > 10 && !reason.trim()) {
      toast.push({ message: "一次清理超过 10 条，请先填写清理原因", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      const items = Array.from(selected).map((id) => ({ type: kind, refId: id }));
      const r = await dataMaintenanceApi.quarantine(items, reason);
      const moved = r.moved?.length ?? 0;
      const refused = (r.refused as { reason?: string }[]) || [];
      if (moved > 0) {
        toast.push({
          message: `已移入回收站 ${moved} 条`,
          detail: `备份：${r.backup?.path || "—"}`,
          tone: "ok",
        });
      }
      if (refused.length) {
        // ★ 这条以前只写在页面底部小字里 —— 现在必须显式告诉老师为什么没删掉
        const why = [...new Set(refused.map((x) => String(x.reason || "不允许清理")))];
        toast.push({
          message: `${refused.length} 条被拒绝：${why.join("；")}`,
          tone: moved > 0 ? "warn" : "danger",
        });
      }
      setReason("");
      setSelected(new Set());
      await load({ preserve: true });
    } catch (e) {
      toast.push({ message: (e as Error).message || "清理失败", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const restore = async (id: number) => {
    setBusy(true);
    try {
      const r = await dataMaintenanceApi.restore([id]);
      toast.push({ message: `已恢复 ${r.restored.length} 条`, tone: "ok" });
      await load({ preserve: true });
    } catch (e) {
      toast.push({ message: (e as Error).message || "恢复失败", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const purge = async (id: number) => {
    if (confirm !== "PURGE") {
      toast.push({ message: "请输入 PURGE 确认永久删除", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      await dataMaintenanceApi.purge([id], "PURGE");
      setPurgeId(null);
      setConfirm("");
      toast.push({ message: "已永久删除，不可恢复", tone: "ok" });
      await load({ preserve: true });
    } catch (e) {
      toast.push({ message: (e as Error).message || "删除失败", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const active = findings.find((f) => f.type === kind) || null;
  const totalRisk = findings.reduce((n, f) => n + (f.actionable ? f.count : 0), 0);
  const deletable = rows.filter((r) => !r._protected);
  const protectedCount = rows.length - deletable.length;
  const allChosen = deletable.length > 0 && selected.size === deletable.length;

  const toggle = (id: number) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };

  const shownCols = columns.slice(0, 6);

  return (
    <div className="flex flex-col gap-4 text-[12px]">
      {/* ---------------- 顶部：标题 + 操作 ---------------- */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold">数据源维护</h2>
          <p className="mt-0.5 text-[11.5px] text-ink-faint">
            体检只读，清理前自动备份；移入回收站可恢复，永久删除需输入 PURGE
          </p>
        </div>
        <Badge tone="ok" className="ml-1">每 5 秒自动刷新</Badge>
        <div className="ml-auto flex gap-2">
          <Button size="sm" disabled={busy} onClick={() => void backup()}>导出备份</Button>
          <Button size="sm" variant="warn" disabled={busy} onClick={() => void load()}>
            重新体检
          </Button>
        </div>
      </div>

      {/* ---------------- 指标 ---------------- */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label="数据库体积" value={fmtSize(inv?.size)} hint={inv?.path || "—"} small />
        <Metric label="表 / 总行数" value={`${inv?.tables?.length ?? 0} / ${inv?.totalRows ?? 0}`} hint="本次体检口径" />
        <Metric label="可清理风险" value={String(totalRisk)} hint="仅统计可操作的类别" tone={totalRisk > 0 ? "warn" : "ok"} />
        <Metric label="回收站待处理" value={String(trash.length)} hint="可恢复或永久删除" />
      </div>

      <Tabs tabs={SUBS} active={sub} onChange={setSub} />

      {/* ---------------- 风险清单 ---------------- */}
      {sub === "scan" ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap gap-1.5">
            {findings.map((f) => {
              const on = kind === f.type;
              const empty = f.count === 0;
              return (
                <button
                  key={f.type}
                  type="button"
                  aria-pressed={on}
                  disabled={busy}
                  onClick={() => { setKind(f.type); void loadRows(f.type); }}
                  className={cn(
                    "rounded-full border px-2.5 py-1 text-[11.5px] transition-colors dur-fast",
                    on
                      ? "border-brand bg-brand-soft text-brand-dark"
                      : "border-line text-ink-sub hover:border-brand/40 hover:text-ink",
                    empty && !on && "opacity-55",
                  )}
                  title={f.actionable ? "可清理" : "只提示、不提供清理"}
                >
                  {f.label}
                  <span className="ml-1 tnum opacity-75">{f.count}</span>
                </button>
              );
            })}
          </div>

          {active && !active.actionable ? (
            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] leading-[1.7] text-ink-sub">
              这一类只做提示、不提供一键清理（避免误删名单）。需要处理时请在「名单」里手工修改。
            </div>
          ) : null}

          {protectedCount > 0 ? (
            <div className="rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[11.5px] leading-[1.7] text-warn">
              本页 {protectedCount} 条受保护，<b>不能清理</b>：近 7 天作答、进行中的课堂、
              含记录的归档、班级簿与系统设置都会保留。受保护行的勾选框已置灰，悬停可看原因。
            </div>
          ) : null}

          <div className="overflow-hidden rounded-[10px] border border-line bg-card">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[12px]">
                <thead className="bg-card-alt text-[11px] text-ink-sub">
                  <tr>
                    <th className="w-9 px-3 py-2">
                      <input
                        type="checkbox"
                        aria-label="全选可清理项"
                        checked={allChosen}
                        disabled={!deletable.length}
                        onChange={() => setSelected(
                          allChosen ? new Set() : new Set(deletable.map((r) => Number(r.id))),
                        )}
                      />
                    </th>
                    {shownCols.map((c) => (
                      <th key={c} className={cn("px-3 py-2 font-medium", NUM_COLS.has(c) && "text-right")}>
                        {colLabel(c)}
                      </th>
                    ))}
                    <th className="px-3 py-2 font-medium">状态</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => {
                    const why = String(r._protected || "");
                    const on = selected.has(Number(r.id));
                    return (
                      <tr
                        key={String(r.id)}
                        className={cn(
                          "border-t border-line transition-colors dur-fast",
                          why ? "bg-card-alt/40 text-ink-faint" : "hover:bg-card-alt",
                          i % 2 === 1 && !why && "bg-card-alt/30",
                        )}
                      >
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            checked={on}
                            disabled={!!why || busy}
                            onChange={() => toggle(Number(r.id))}
                            aria-label={why ? `受保护：${why}` : "选择此行"}
                          />
                        </td>
                        {shownCols.map((c) => (
                          <td key={c} className={cn("px-3 py-2", NUM_COLS.has(c) && "text-right tnum")}>
                            {cell(r[c])}
                          </td>
                        ))}
                        <td className="px-3 py-2">
                          {why ? (
                            <span title={why}>
                              <Badge tone="muted">受保护</Badge>
                            </span>
                          ) : (
                            <Badge tone="warn">可清理</Badge>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {!rows.length ? (
                    <tr>
                      <td colSpan={shownCols.length + 2} className="py-10 text-center text-ink-sub">
                        这一类没有风险记录
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </div>

          {/* 底部操作条：把「能删几条 / 几条受保护」说清楚 */}
          <div className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-card px-3 py-2.5">
            <TextInput
              value={reason}
              onChange={setReason}
              placeholder="清理原因（超过 10 条必填）"
              className="h-8 w-[220px] text-[12px]"
              ariaLabel="清理原因"
            />
            <Button
              size="sm"
              variant="warn"
              disabled={busy || !selected.size}
              onClick={() => void quarantine()}
            >
              移入回收站 {selected.size ? `(${selected.size})` : ""}
            </Button>
            <span className="text-[11.5px] text-ink-faint">
              已选 <b className="tnum text-ink-sub">{selected.size}</b> 条
              {protectedCount > 0 ? ` · 本页 ${protectedCount} 条受保护不可选` : ""}
              {" · "}清理前自动备份
            </span>
          </div>
        </div>
      ) : null}

      {/* ---------------- 回收站 ---------------- */}
      {sub === "trash" ? (
        <div className="flex flex-col gap-2">
          {trash.map((t) => (
            <Card key={t.id} className="px-3.5 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="muted">{t.table}</Badge>
                <span className="tnum text-ink-sub">#{t.refId}</span>
                <span className="text-ink">{t.klass || "—"} · {t.student || "—"}</span>
                <span className="text-[11.5px] text-ink-faint">{fmt(t.deletedAt)}</span>
                {t.reason ? (
                  <span className="rounded-[4px] bg-card-alt px-1.5 py-0.5 text-[11px] text-ink-sub">
                    {t.reason}
                  </span>
                ) : null}
                <div className="ml-auto flex gap-2">
                  <Button size="sm" disabled={busy} onClick={() => void restore(t.id)}>恢复</Button>
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={busy}
                    onClick={() => { setPurgeId(t.id); setConfirm(""); }}
                  >
                    永久删除
                  </Button>
                </div>
              </div>
              {purgeId === t.id ? (
                <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-line pt-2.5">
                  <span className="text-[11.5px] text-danger">永久删除不可恢复，输入 PURGE 确认：</span>
                  <TextInput
                    value={confirm}
                    onChange={setConfirm}
                    placeholder="PURGE"
                    className="h-8 w-[140px] text-[12px]"
                    ariaLabel="输入 PURGE 确认"
                  />
                  <Button size="sm" variant="danger" disabled={busy} onClick={() => void purge(t.id)}>
                    确认删除
                  </Button>
                  <Button size="sm" disabled={busy} onClick={() => setPurgeId(null)}>取消</Button>
                </div>
              ) : null}
            </Card>
          ))}
          {!trash.length ? (
            <Empty title="回收站是空的" hint="在「风险清单」里移入的记录会出现在这里，可随时恢复" />
          ) : null}
        </div>
      ) : null}

      {/* ---------------- 审计日志 ---------------- */}
      {sub === "log" ? (
        <div className="overflow-hidden rounded-[10px] border border-line bg-card">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="bg-card-alt text-[11px] text-ink-sub">
                <tr>
                  <th className="px-3 py-2 font-medium">时间</th>
                  <th className="px-3 py-2 font-medium">操作</th>
                  <th className="px-3 py-2 font-medium">详情</th>
                  <th className="px-3 py-2 font-medium">操作人</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((l, i) => (
                  <tr
                    key={l.id}
                    className={cn("border-t border-line", i % 2 === 1 && "bg-card-alt/30")}
                  >
                    <td className="whitespace-nowrap px-3 py-2 tnum text-ink-sub">{fmt(l.createdAt)}</td>
                    <td className="px-3 py-2">{l.action}</td>
                    <td className="px-3 py-2 text-ink-sub" title={String(l.detail || "")}>
                      {cell(l.detail)}
                    </td>
                    <td className="px-3 py-2 text-ink-sub">{l.operator || "—"}</td>
                  </tr>
                ))}
                {!logs.length ? (
                  <tr>
                    <td colSpan={4} className="py-10 text-center text-ink-sub">还没有操作记录</td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      <p className="text-[11px] leading-[1.7] text-ink-faint">
        保护规则：进行中的课堂、近 7 天作答、含记录的归档、班级簿与系统设置不可删除。
        清理一律先做在线备份（SQLite backup API，不锁读写）。
      </p>
    </div>
  );
}

function Metric({
  label, value, hint, small, tone,
}: {
  label: string;
  value: string;
  hint: string;
  small?: boolean;
  tone?: "ok" | "warn";
}) {
  return (
    <div className="rounded-[10px] bg-muted px-3.5 py-2.5">
      <div className="text-[11px] text-ink-faint">{label}</div>
      <div
        className={cn(
          "mt-0.5 font-semibold tnum",
          small ? "text-[13px]" : "text-[19px]",
          tone === "warn" && "text-warn",
          tone === "ok" && "text-ok",
        )}
        title={value}
      >
        <span className="block truncate">{value}</span>
      </div>
      <div className="mt-0.5 truncate text-[10.5px] text-ink-faint" title={hint}>{hint}</div>
    </div>
  );
}

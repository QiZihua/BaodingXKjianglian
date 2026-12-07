/* 考点 → 能力模块映射维护（4.3.4 · 学情模块配套）
 *
 * 把零散的官方考点名（failed_items.label）归并到教研口径的「能力模块」。
 * 未映射的考点暂落「待映射」，绝不丢数据；映射变更即时影响所有历史诊断
 * （诊断按 module 实时聚合）。
 *
 * 数据来自 /api/teacher/diagnosis/kpoints，保存走 /api/teacher/diagnosis/kpoint。
 */

import { useCallback, useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { useDraft } from "@/components/ui/feedback";
import { Badge, Button, Select, TextInput } from "@/components/ui/kit";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";

type KItem = { label: string; count: number; module: string };

export default function KpointMapDialog({
  klass,
  onClose,
  onChanged,
}: {
  klass: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [items, setItems] = useState<KItem[]>([]);
  const [modules, setModules] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [newFor, setNewFor] = useState<string | null>(null);
  /* 新建模块名草稿：关掉弹窗下次还在 */
  const [newModule, setNewModule] = useDraft("kpoint-new-module", "");

  const refresh = useCallback(async () => {
    try {
      const r = await teacherApi.diagnosisKpoints(klass);
      setItems(Array.isArray(r.items) ? r.items : []);
      setModules(Array.isArray(r.modules) ? r.modules : []);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到考点映射");
    } finally {
      setLoading(false);
    }
  }, [klass]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const options = (cur: string) =>
    [
      ...(cur ? [] : [{ value: "", label: "（待映射）" }]),
      ...modules.filter((m) => !!m).map((m) => ({ value: m, label: m })),
      { value: "__new__", label: "＋ 新建模块…" },
    ];

  const save = useCallback(
    async (label: string, module: string) => {
      setSaving(label);
      try {
        await teacherApi.diagnosisKpointSet(label, module);
        setItems((arr) =>
          arr.map((it) => (it.label === label ? { ...it, module } : it)),
        );
        setNewFor(null);
        setNewModule("");
        onChanged();
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "保存失败");
      } finally {
        setSaving(null);
      }
    },
    [onChanged],
  );

  const onPick = (label: string, v: string) => {
    if (v === "__new__") {
      setNewFor(label);
      setNewModule("");
      return;
    }
    if (v === "") return;
    void save(label, v);
  };

  const confirmNew = (label: string) => {
    const m = newModule.trim();
    if (!m) return;
    if (!modules.includes(m)) setModules((arr) => [...arr, m]);
    void save(label, m);
  };

  const unmapped = items.filter((it) => !it.module).length;

  return (
    <Modal
      title="考点 → 能力模块映射维护"
      subtitle="把零散的官方考点名归并到教研口径的「能力模块」。未映射的考点暂落「待映射」，绝不丢数据；映射变更即时影响所有历史诊断（诊断按 module 实时聚合）。"
      onClose={onClose}
      width={720}
    >
      {err ? (
        <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[12px] text-danger">
          {err}
        </div>
      ) : null}

      <div className="mb-3 flex items-center gap-2 text-[12px] text-ink-sub">
        <Badge tone="brand">已映射 {items.length - unmapped}</Badge>
        <Badge tone={unmapped ? "warn" : "ok"}>待映射 {unmapped}</Badge>
        <span className="ml-auto text-ink-faint">
          考点按出现频次排序，优先映射高频考点
        </span>
      </div>

      {loading ? (
        <div className="py-10 text-center text-[12px] text-ink-faint">读取中…</div>
      ) : items.length === 0 ? (
        <div className="py-10 text-center text-[12px] text-ink-faint">
          这个班还没有出现过错题考点。
        </div>
      ) : (
        <div className="space-y-1">
          <div className="flex items-center gap-2 border-b border-line px-2 pb-1.5 text-[11px] font-medium text-ink-faint">
            <span className="min-w-0 flex-1">考点（来自题库，出现过的 label）</span>
            <span className="w-[72px] shrink-0 text-right">频次</span>
            <span className="w-[200px] shrink-0">映射到模块</span>
          </div>
          {items.map((it) => (
            <div
              key={it.label}
              className="flex items-center gap-2 px-2 py-1.5 text-[12px]"
            >
              <span className="min-w-0 flex-1 truncate" title={it.label}>
                {it.label}
              </span>
              <span className="tnum w-[72px] shrink-0 text-right text-ink-faint">
                ×{it.count}
              </span>
              <span className="w-[200px] shrink-0">
                {newFor === it.label ? (
                  <span className="flex items-center gap-1">
                    <TextInput
                      value={newModule}
                      onChange={setNewModule}
                      placeholder="新模块名"
                      ariaLabel={`为「${it.label}」新建模块名`}
                      className="h-8 text-[12px]"
                      autoFocus
                      onKeyDown={(e) => {
                        if (e.key === "Enter") confirmNew(it.label);
                      }}
                    />
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={!newModule.trim() || saving === it.label}
                      onClick={() => confirmNew(it.label)}
                    >
                      创建模块
                    </Button>
                  </span>
                ) : (
                  <Select
                    value={it.module}
                    onChange={(v) => onPick(it.label, v)}
                    options={options(it.module)}
                    className="w-full"
                    ariaLabel={`把「${it.label}」映射到模块`}
                    disabled={saving === it.label}
                  />
                )}
              </span>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
}

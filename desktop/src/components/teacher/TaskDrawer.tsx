/* 5.6.0 布置课堂任务抽屉（720px）。
 *
 * 任务随本堂课生效、下课自动结束；老师只选模板 / 目标 / 对象 / 奖励，
 * 完成判定与发奖都在内核。抽屉右侧直接看本班完成进度，不另开页面。
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Badge, Button, Checkbox, Field, Progress, Select, Skeleton, TextInput,
} from "@/components/ui/kit";
import { Drawer, Popconfirm, useToast } from "@/components/ui/feedback";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type {
  TeacherStudent, TeacherTask, TeacherTaskProgress, TeacherTaskTemplate,
} from "@/lib/apiTeacher";

type TemplateKey = TeacherTaskTemplate;

const TEMPLATES: {
  key: TemplateKey;
  label: string;
  hint: string;
  targetLabel: string;
  targetDefault: string;
  icon: "target" | "trend" | "bolt" | "check";
}[] = [
  { key: "correct_n", label: "答对 N 题", hint: "累计答对指定题数即完成", targetLabel: "答对题数", targetDefault: "5", icon: "target" },
  { key: "streak", label: "连续答对", hint: "中途答错会重置连续计数", targetLabel: "连对题数", targetDefault: "3", icon: "trend" },
  { key: "accuracy", label: "正确率达标", hint: "按本堂已答题数计算百分比", targetLabel: "正确率（%）", targetDefault: "80", icon: "bolt" },
  { key: "question", label: "完成指定题", hint: "完成指定题号即完成", targetLabel: "题号", targetDefault: "1", icon: "check" },
];

const ICONS: Record<string, ReactNode> = {
  target: <><circle cx="8" cy="8" r="5.4" /><circle cx="8" cy="8" r="2.2" /><path d="M8 1.2v2M8 12.8v2M1.2 8h2M12.8 8h2" /></>,
  trend: <><path d="M2 11.4l3.6-4.2 3 2.7L13.8 4" /><path d="M10.6 4h3.2v3.2" /></>,
  bolt: <path d="M9.2 1.8 3.8 9h3.2l-.8 5.2L12.2 7H9l.2-5.2Z" strokeLinejoin="round" />,
  check: <><circle cx="8" cy="8" r="5.6" /><path d="m5.3 8.2 1.9 1.9 3.6-4" strokeLinejoin="round" /></>,
  list: <><path d="M5.6 4.4h7.8M5.6 8h7.8M5.6 11.6h7.8" /><path d="M2.6 4.4h.2M2.6 8h.2M2.6 11.6h.2" /></>,
};

/** 统一 16×16 / stroke 1.5 / currentColor，零 emoji、零新增依赖。 */
function MiniIcon({ name, className = "h-4 w-4" }: { name: string; className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor"
      strokeWidth="1.5" strokeLinecap="round" aria-hidden>
      {ICONS[name] ?? ICONS.list}
    </svg>
  );
}

function rewardOf(t: TeacherTask) {
  const r = t.reward || {};
  return {
    points: Number(r.points ?? t.rewardPoints ?? 0),
    shards: Number(r.shards ?? t.rewardShards ?? 0),
    eggs: Number(r.eggs ?? t.rewardEggs ?? 0),
  };
}

export default function TaskDrawer({
  klass,
  students = [],
  onClose,
  onCreated,
}: {
  klass: string;
  students?: TeacherStudent[];
  onClose: () => void;
  onCreated?: () => void;
}) {
  const toast = useToast();
  const [template, setTemplate] = useState<TemplateKey>("correct_n");
  const [name, setName] = useState("");
  const [target, setTarget] = useState("5");
  const [audienceType, setAudienceType] = useState<"all" | "students">("all");
  const [picked, setPicked] = useState<string[]>([]);
  const [points, setPoints] = useState("5");
  const [shards, setShards] = useState("0");
  const [eggs, setEggs] = useState("0");

  const [tasks, setTasks] = useState<TeacherTask[]>([]);
  const [progress, setProgress] = useState<TeacherTaskProgress[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [t, p] = await Promise.all([
        teacherApi.tasks(klass),
        teacherApi.taskProgress(klass),
      ]);
      setTasks(Array.isArray(t?.items) ? t.items : []);
      setProgress(Array.isArray(p?.items) ? p.items : []);
      setError("");
    } catch (e) {
      // 内核没连上就静默：保留上一次读到的数据，不弹打扰老师的错误框。
      if (e instanceof ApiError && e.code === "OFFLINE") return;
      setError((e as Error).message || "任务读取失败，请重试");
    } finally {
      setLoading(false);
    }
  }, [klass]);

  useEffect(() => { void load(); }, [load]);

  const active = TEMPLATES.find((t) => t.key === template) ?? TEMPLATES[0];
  const chosenTemplate = useCallback((key: TemplateKey) => {
    setTemplate(key);
    const meta = TEMPLATES.find((t) => t.key === key);
    if (meta) setTarget(meta.targetDefault);
    setFormError("");
  }, []);

  const progressOf = useMemo(() => {
    const m = new Map<string, TeacherTaskProgress[]>();
    for (const row of progress) {
      const key = String(row?.taskId ?? "");
      if (!key) continue;
      const arr = m.get(key) ?? [];
      arr.push(row);
      m.set(key, arr);
    }
    return m;
  }, [progress]);

  const submit = async () => {
    if (busy) return;
    const taskName = name.trim();
    if (!taskName) { setFormError("给任务起个名字，学生端才知道要做什么。"); return; }
    const n = Number(target);
    if (!Number.isInteger(n) || n < 1) {
      setFormError(`${active.targetLabel}必须是正整数。`);
      return;
    }
    if (template === "accuracy" && n > 100) {
      setFormError("正确率不能超过 100%。");
      return;
    }
    if (audienceType === "students" && picked.length === 0) {
      setFormError("至少勾选一名学生；发全班请切回「全班」。");
      return;
    }
    if (!klass) { setFormError("先选择班级或开始上课，再布置任务。"); return; }
    setBusy(true); setFormError("");
    try {
      await teacherApi.taskCreate({
        klass,
        template,
        name: taskName,
        target: n,
        reward_points: Math.max(0, Number(points) || 0),
        reward_shards: Math.max(0, Number(shards) || 0),
        reward_eggs: Math.max(0, Number(eggs) || 0),
        audience: audienceType === "all" ? "all" : picked,
      });
      setName("");
      setPicked([]);
      toast.push({ message: `已布置「${taskName}」，学生下次轮询即可看到`, tone: "ok" });
      await load();
      onCreated?.();
    } catch (e) {
      setFormError((e as Error).message || "任务没发出去，请检查内核是否在运行");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer
      open
      onClose={onClose}
      width={720}
      title="布置课堂任务"
      subtitle="任务随本堂课生效、下课自动清空；奖励从学生钱包直接发放"
      footer={
        <div className="flex items-center gap-2">
          <span className="mr-auto text-[11px] text-ink-faint">
            完成度由内核在交卷时判定，无需手工核销
          </span>
          <Button variant="ghost" onClick={onClose}>关闭</Button>
          <Button variant="primary" loading={busy} disabled={busy}
            title={busy ? "正在布置，请稍候" : undefined}
            onClick={() => void submit()}>
            {busy ? "布置中…" : "布置任务"}
          </Button>
        </div>
      }
    >
      <div className="grid grid-cols-[minmax(0,1fr)_238px] gap-4">
        {/* 左侧：表单 */}
        <div className="min-w-0 space-y-3.5">
          <Field label="任务模板" required hint={active.hint}>
            <div className="grid grid-cols-2 gap-1.5">
              {TEMPLATES.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  aria-pressed={template === t.key}
                  onClick={() => chosenTemplate(t.key)}
                  className={
                    "flex h-8 items-center gap-1.5 rounded-[8px] border px-2 text-left text-[12px] transition-colors dur-fast "
                    + (template === t.key
                      ? "border-brand/45 bg-brand-soft text-brand-dark"
                      : "border-line bg-card text-ink-sub hover:border-brand/35 hover:text-ink")
                  }
                >
                  <MiniIcon name={t.icon} />
                  <span className="truncate">{t.label}</span>
                </button>
              ))}
            </div>
          </Field>

          <Field label="任务名称" required htmlFor="task-name">
            <TextInput id="task-name" value={name} onChange={setName}
              maxLength={40} placeholder="例如：本节课答对 5 题"
              ariaLabel="任务名称" />
          </Field>

          <Field label="目标与对象" required>
            <div className="flex items-center gap-2">
              <Badge tone="brand">目标 {target || "—"}</Badge>
              <Select
                value={audienceType}
                onChange={(v) => setAudienceType(v === "students" ? "students" : "all")}
                options={[{ value: "all", label: "全班" }, { value: "students", label: "部分学生" }]}
                className="w-[112px]"
                ariaLabel="任务对象"
              />
              <span className="text-[11px] text-ink-faint">
                {audienceType === "all" ? `${students.length} 人` : `已选 ${picked.length} 人`}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              <Field label={active.targetLabel} required htmlFor="task-target">
                <TextInput
                  id="task-target"
                  value={target}
                  onChange={(v) => setTarget(v.replace(/[^0-9]/g, "").slice(0, 4))}
                  inputMode="numeric"
                  ariaLabel={active.targetLabel}
                  title="目标必须大于 0；正确率不超过 100"
                />
              </Field>
              {audienceType === "students" ? (
                <div className="thin-scroll max-h-[92px] overflow-y-auto rounded-[8px] border border-line bg-card-alt p-2">
                  {students.length === 0 ? (
                    <span className="text-[11px] text-ink-faint">还没有学生连上来</span>
                  ) : students.slice(0, 60).map((s) => (
                    <Checkbox
                      key={`${s.klass}\u0000${s.student}`}
                      compact
                      checked={picked.includes(s.student)}
                      label={s.student}
                      onChange={(on) => setPicked((cur) =>
                        on ? [...cur, s.student] : cur.filter((n) => n !== s.student))}
                    />
                  ))}
                </div>
              ) : null}
            </div>
          </Field>

          <Field label="完成奖励" hint="与「发礼包」同一发放通道，钱包回执逐条可见">
            <div className="grid grid-cols-3 gap-2">
              <Field label="星（积分）" htmlFor="task-reward-points">
                <TextInput id="task-reward-points" value={points}
                  onChange={(v) => setPoints(v.replace(/[^0-9]/g, "").slice(0, 4))}
                  inputMode="numeric" ariaLabel="星奖励" />
              </Field>
              <Field label="碎片" htmlFor="task-reward-shards">
                <TextInput id="task-reward-shards" value={shards}
                  onChange={(v) => setShards(v.replace(/[^0-9]/g, "").slice(0, 4))}
                  inputMode="numeric" ariaLabel="碎片奖励" />
              </Field>
              <Field label="宠物蛋" htmlFor="task-reward-eggs">
                <TextInput id="task-reward-eggs" value={eggs}
                  onChange={(v) => setEggs(v.replace(/[^0-9]/g, "").slice(0, 4))}
                  inputMode="numeric" ariaLabel="宠物蛋奖励" />
              </Field>
            </div>
          </Field>

          {formError ? (
            <div role="alert" className="rounded-[8px] border border-danger/25 bg-danger-soft/50 px-3 py-2 text-[11.5px] text-danger">
              {formError}
            </div>
          ) : null}
        </div>

        {/* 右侧：本堂课任务与完成度 */}
        <aside className="min-w-0 rounded-[10px] border border-line bg-card-alt p-2.5">
          <div className="mb-2 flex items-center gap-1.5">
            <MiniIcon name="list" className="h-4 w-4 text-ink-sub" />
            <span className="text-[12px] font-semibold">本堂课任务</span>
            <span className="tnum ml-auto text-[11px] text-ink-faint">{tasks.length} 条</span>
          </div>

          {loading && tasks.length === 0 ? (
            <div className="space-y-3 py-1"><Skeleton lines={4} /><Skeleton lines={3} /></div>
          ) : tasks.length === 0 ? (
            <div className="px-1 py-6 text-center text-[11px] leading-5 text-ink-faint">
              还没有任务。左侧选模板、填目标，就能布置本堂课第一条。
            </div>
          ) : (
            <div className="thin-scroll max-h-[460px] space-y-2 overflow-y-auto pr-0.5">
              {tasks.map((t) => {
                const rows = progressOf.get(String(t.taskId)) ?? [];
                const done = rows.filter((r) => !!r.done || Number(r.progress ?? 0) >= 100).length;
                /* 分母优先用当前班级人数：一个学生没交卷时进度表里根本没有他，
                   用 rows.length 会把 31/42 错显示成 31/31。 */
                const total = students.length || rows.length;
                const pct = total ? Math.round((done / total) * 100) : 0;
                const rw = rewardOf(t);
                return (
                  <div key={String(t.taskId)} className="rounded-[9px] border border-line bg-card p-2.5">
                    <div className="flex items-start gap-1.5">
                      <span className="min-w-0 flex-1 truncate text-[12px] font-medium text-ink" title={t.name}>
                        {t.name || "未命名任务"}
                      </span>
                      {t.active === false ? <Badge tone="muted">已结束</Badge> : null}
                    </div>
                    <div className="mt-1 text-[10.5px] text-ink-faint">
                      {TEMPLATES.find((x) => x.key === t.template)?.label || "课堂任务"}
                      {" · 目标 "}{t.target}
                    </div>
                    <div className="mt-1 flex gap-1 text-[10px]">
                      {rw.points ? <Badge tone="warn">星 ×{rw.points}</Badge> : null}
                      {rw.shards ? <Badge tone="brand">碎片 ×{rw.shards}</Badge> : null}
                      {rw.eggs ? <Badge tone="ok">蛋 ×{rw.eggs}</Badge> : null}
                    </div>
                    <div className="mt-2 text-[11px] text-ink-sub">
                      <span className="tnum font-semibold text-ink">{done}</span>
                      {" / "}{total} 人达成
                    </div>
                    <Progress value={pct} tone={pct >= 80 ? "ok" : "brand"} className="mt-1" />
                  </div>
                );
              })}
            </div>
          )}

          {error ? (
            <div className="mt-2 rounded-[8px] border border-danger/25 bg-danger-soft/40 px-2 py-1.5 text-[10.5px] leading-4 text-danger">
              <span className="block">{error}</span>
              <button type="button" className="mt-1 text-brand-dark underline" onClick={() => void load()}>
                重试
              </button>
            </div>
          ) : null}

          {tasks.length > 0 ? (
            <Popconfirm
              title="结束本班当前任务？"
              description="结束后学生端不再显示该任务，未领取的奖励不再发放。"
              okText="结束任务"
              danger
              onConfirm={() => {
                void teacherApi.taskEnd(klass).then(() => load()).catch((e: Error) => {
                  toast.push({ message: e.message || "结束失败，请重试", tone: "danger" });
                });
              }}
            >
              <Button size="sm" variant="ghost" className="mt-2 w-full" title="提前结束本班当前任务">
                结束本班任务
              </Button>
            </Popconfirm>
          ) : null}
          <div className="mt-2 text-[10px] leading-4 text-ink-faint">
            完成度来自内核上报，每次交卷增量刷新；不额外轮询。
          </div>
        </aside>
      </div>
    </Drawer>
  );
}

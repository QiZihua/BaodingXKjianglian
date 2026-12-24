/* 教师端 · 清理与备份（6.1 整页重做，页签原名「数据源维护」）
 *
 * 改版理由：旧版是一张「风险清单」——33 张表的行数、6 条永远全中的规则、
 * 50 行硬上限，老师看得到问题却动不了手。实测用户的库：备份目录 138 个文件
 * 44.8 MB（库本身只有 416 KB），界面上完全看不见也删不掉；16 条课堂全是
 * 0 秒；还有一批名单里已经不存在的人留着 70 颗星。
 *
 * 新版按「老师真正想清什么」分成三个入口：
 *   ① 按课堂清理 —— 归档快照与课堂记录，空的排前面，可全选
 *   ② 名单外的人 —— 名单里已经没有、但宠物/作答还留着的人，以及空班级
 *   ③ 清理旧备份 —— 只留最近 N 份
 * 三者走同一条链：先备份 → 每行进隔离区（整行存档）→ 删除，可原样恢复。
 * 强保护只剩「正在进行的课堂」一条 —— 其余靠选中 + 二次确认 + 备份兜底。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { Drawer, Popconfirm, useToast } from "@/components/ui/feedback";
import {
  dataMaintenanceApi, type BackupsData, type ClassroomData, type CleanItem,
  type OrphansData, type Overview, type QuarantineItem,
} from "@/lib/dataMaintenanceApi";
import { cn } from "@/lib/cn";

/** 默认保留多少份备份。与后端 BACKUP_KEEP_DEFAULT 一致：
    一份约 330 KB，20 份才 6.6 MB，够罩住「上周清错、这周才发现」。 */
const KEEP_DEFAULT = 20;

const fmtSize = (n?: number) => {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1048576) return `${(v / 1024).toFixed(0)} KB`;
  return `${(v / 1048576).toFixed(1)} MB`;
};
const fmtDay = (ts?: number) => {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};
const fmtDur = (s?: number) => {
  const v = Math.max(0, Number(s || 0));
  if (!v) return "0 秒";
  if (v < 60) return `${v} 秒`;
  const m = Math.floor(v / 60);
  return `${m} 分 ${v % 60} 秒`;
};
const key = (k: string, s: string) => `${k}\u0001${s}`;

export default function DataMaintenancePanel() {
  const toast = useToast();
  const [ov, setOv] = useState<Overview | null>(null);
  const [busy, setBusy] = useState(false);

  const [drawer, setDrawer] = useState<"" | "classroom" | "orphans" | "trash" | "log">("");
  const [cls, setCls] = useState<ClassroomData | null>(null);
  const [orp, setOrp] = useState<OrphansData | null>(null);
  const [trash, setTrash] = useState<QuarantineItem[]>([]);
  const [logs, setLogs] = useState<{ id: number; action: string; detail: unknown; createdAt: number }[]>([]);

  const [pArch, setPArch] = useState<Set<number>>(new Set());
  const [pLes, setPLes] = useState<Set<number>>(new Set());
  const [pPerson, setPPerson] = useState<Set<string>>(new Set());
  const [pClass, setPClass] = useState<Set<string>>(new Set());

  const [bkOpen, setBkOpen] = useState(false);
  const [bk, setBk] = useState<BackupsData | null>(null);
  const [keep, setKeep] = useState(KEEP_DEFAULT);
  /* ★ 7.2.2 数据防呆：从整库备份恢复（正在恢复的备份名） */
  const [restoring, setRestoring] = useState("");

  const load = useCallback(async () => {
    try {
      setOv(await dataMaintenanceApi.overview());
    } catch (e) {
      toast.push({ message: (e as Error).message || "读取失败", tone: "danger" });
    }
  }, [toast]);

  useEffect(() => { void load(); }, [load]);

  /* ------------------------------------------------------------- 抽屉数据 */
  const openClassroom = async () => {
    setDrawer("classroom");
    setPArch(new Set()); setPLes(new Set());
    try { setCls(await dataMaintenanceApi.classroom()); } catch { /* 首屏已兜过 */ }
  };
  const openOrphans = async () => {
    setDrawer("orphans");
    setPPerson(new Set()); setPClass(new Set());
    try { setOrp(await dataMaintenanceApi.orphans()); } catch { /* 同上 */ }
  };
  const openTrash = async () => {
    setDrawer("trash");
    try {
      const r = await dataMaintenanceApi.quarantineList("active");
      setTrash(r.items || []);
    } catch { /* 同上 */ }
  };
  const openLog = async () => {
    setDrawer("log");
    try {
      const r = await dataMaintenanceApi.log();
      setLogs((r.items || []) as never);
    } catch { /* 同上 */ }
  };
  const openBackups = async () => {
    setBkOpen(true);
    try {
      const r = await dataMaintenanceApi.backups();
      setBk(r);
      setKeep(r.keepDefault || KEEP_DEFAULT);
    } catch { /* 同上 */ }
  };

  /* --------------------------------------------------------------- 选择 */
  const toggleSet = <T,>(set: Set<T>, v: T) => {
    const n = new Set(set);
    if (n.has(v)) n.delete(v); else n.add(v);
    return n;
  };

  const archEmpty = useMemo(
    () => (cls?.archives || []).filter((a) => a.empty), [cls]);
  const archBusy = useMemo(
    () => (cls?.archives || []).filter((a) => !a.empty), [cls]);

  const items: CleanItem[] = useMemo(() => {
    const out: CleanItem[] = [];
    pArch.forEach((id) => out.push({ kind: "archive", id }));
    pLes.forEach((id) => out.push({ kind: "lesson", id }));
    pPerson.forEach((k) => {
      const [klass, student] = k.split("\u0001");
      out.push({ kind: "orphan_person", klass, student });
    });
    pClass.forEach((klass) => out.push({ kind: "orphan_class", klass }));
    return out;
  }, [pArch, pLes, pPerson, pClass]);

  const runClean = async (reason: string) => {
    if (!items.length || busy) return;
    setBusy(true);
    try {
      const r = await dataMaintenanceApi.clean(items, reason);
      const refused = (r.refused || []).length;
      toast.push({
        message: refused
          ? `清掉 ${r.total} 行，${refused} 项没动（原因见下）`
          : `已清掉 ${r.total} 行，可随时恢复`,
        tone: refused ? "warn" : "ok",
      });
      if (refused) {
        toast.push({
          message: (r.refused || []).map((x) => x.reason).join("；"),
          tone: "warn",
        });
      }
      setDrawer("");
      await load();
    } catch (e) {
      toast.push({ message: (e as Error).message || "清理失败", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  const restore = async (ids: number[]) => {
    try {
      const r = await dataMaintenanceApi.restore(ids);
      toast.push({ message: `恢复 ${r.restored.length} 条`, tone: "ok" });
      await openTrash();
      await load();
    } catch (e) {
      toast.push({ message: (e as Error).message || "恢复失败", tone: "danger" });
    }
  };

  const purge = async (ids: number[]) => {
    try {
      await dataMaintenanceApi.purge(ids, "PURGE");
      toast.push({ message: "已彻底删除", tone: "ok" });
      await openTrash();
      await load();
    } catch (e) {
      toast.push({ message: (e as Error).message || "删除失败", tone: "danger" });
    }
  };

  const prune = async () => {
    if (!bk || busy) return;
    setBusy(true);
    try {
      const r = await dataMaintenanceApi.pruneBackups(keep);
      if (r.refused) {
        /* ★ 7.2.2 防呆：最新一份备份校验不过 → 后端拒绝删除，照实告诉老师 */
        toast.push({ message: `没删：${r.reason || "最新一份备份校验未通过"}`, tone: "warn" });
      } else {
        toast.push({
          message: r.deleted
            ? `删掉 ${r.deleted} 份，腾出 ${fmtSize(r.freed)}`
            : "没有可删的备份",
          tone: "ok",
        });
      }
      setBkOpen(false);
      await load();
    } catch (e) {
      toast.push({ message: (e as Error).message || "清理失败", tone: "danger" });
    } finally {
      setBusy(false);
    }
  };

  /** ★ 7.2.2 数据防呆：用某一份整库备份恢复（Popconfirm 二次确认后才会调到这里）。 */
  const doRestoreBackup = async (name: string) => {
    if (restoring) return;
    setRestoring(name);
    try {
      const r = await dataMaintenanceApi.restoreBackup(name, "RESTORE");
      toast.push({
        message: `已从备份恢复：名单 ${r.roster} 人 · 长期明细 ${r.lessonReports} 条（恢复前的库已另存一份）`,
        tone: "ok",
      });
      await openBackups();
      await load();
    } catch (e) {
      toast.push({ message: (e as Error).message || "恢复失败，原库未动", tone: "danger" });
    } finally {
      setRestoring("");
    }
  };

  const c = ov?.classroom;
  const o = ov?.orphans;

  const metric = (label: string, value: string, hint: string, tone?: "warn" | "danger") => (
    <Card className="px-4 py-3">
      <div className="text-[12px] text-ink-faint">{label}</div>
      <div className={cn("mt-1 text-[20px] font-semibold tabular-nums",
        tone === "warn" && "text-warn", tone === "danger" && "text-danger")}>{value}</div>
      <div className="mt-0.5 text-[12px] text-ink-faint">{hint}</div>
    </Card>
  );

  const entry = (
    title: string, desc: string, count: string, cta: string,
    onClick: () => void, tone?: "warn" | "danger",
  ) => (
    <Card className="flex flex-col gap-3 px-4 py-4">
      <div className="text-[13px] font-semibold">{title}</div>
      <div className="min-h-[36px] text-[12px] leading-relaxed text-ink-sub">{desc}</div>
      <div className="flex items-center justify-between gap-3">
        <span className={cn("text-[12px] tabular-nums text-ink-faint",
          tone === "warn" && "text-warn", tone === "danger" && "text-danger")}>{count}</span>
        <Button size="sm" variant="secondary" onClick={onClick}>{cta}</Button>
      </div>
    </Card>
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {metric("成绩库", fmtSize(ov?.db.size),
          ov ? `${ov.db.tables} 张表 · ${ov.db.rows} 行` : "读取中…")}
        {metric("课堂与归档", String(c?.archives ?? "—"),
          c ? `${c.archives} 份归档 · ${c.lessons} 条课堂` : "读取中…")}
        {metric("备份占用", fmtSize(ov?.backups.size),
          ov ? `${ov.backups.count} 份` : "读取中…",
          (ov?.backups.count || 0) > (ov?.backups.keepDefault ?? KEEP_DEFAULT) ? "warn" : undefined)}
        {metric("回收站", String(ov?.trash ?? "—"),
          "可随时恢复", ov?.trash ? "warn" : undefined)}
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        {entry(
          "按课堂清理",
          "删掉用不上的归档快照与课堂记录。删归档会连带删掉对应那节课；删课堂只删这一条记录，不动归档。",
          c ? `归档 ${c.archives} 份（空 ${c.archivesEmpty}）· 课堂 ${c.lessons} 条（0 秒 ${c.lessonsZero}）` : "读取中…",
          "打开", () => void openClassroom(),
          c?.archivesEmpty ? "warn" : undefined,
        )}
        {entry(
          "名单外的人",
          "名单里已经删掉、但宠物星币或作答还留着的人；以及名单里一个人都没有的空班级。",
          o ? `${o.people} 人（${o.peopleStars} 星）· 空班级 ${o.emptyClasses} 个` : "读取中…",
          "打开", () => void openOrphans(),
          o?.people ? "warn" : undefined,
        )}
        {entry(
          "清理旧备份",
          "每次清理前都会自动留一份备份。备份只增不减，攒多了会明显占地方。",
          ov ? `${ov.backups.count} 份 · ${fmtSize(ov.backups.size)}` : "读取中…",
          "查看", () => void openBackups(),
          (ov?.backups.count || 0) > (ov?.backups.keepDefault ?? KEEP_DEFAULT) ? "warn" : undefined,
        )}
      </div>

      <Card className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-[12px] text-ink-faint">
        <span className="font-medium text-ink-sub">保护规则</span>
        <span>正在进行的课堂不会被删</span>
        <span>·</span>
        <span>每次清理前自动备份</span>
        <span>·</span>
        <span>删掉的内容进回收站，可原样恢复</span>
        <div className="ml-auto flex gap-1">
          <Button size="sm" variant="ghost" onClick={() => void openTrash()}>
            回收站{ov?.trash ? `（${ov.trash}）` : ""}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void openLog()}>操作记录</Button>
        </div>
      </Card>

      {/* -------------------------------------------------- 抽屉：按课堂清理 */}
      <Drawer
        open={drawer === "classroom"}
        onClose={() => setDrawer("")}
        title="按课堂清理"
        subtitle="勾选要删掉的归档与课堂，删掉后可在回收站恢复"
        width={496}
        footer={
          <div className="flex items-center justify-between gap-3">
            <span className="text-[12px] text-ink-faint">
              已选 {pArch.size + pLes.size} 项
            </span>
            <Popconfirm
              title={`删掉选中的 ${pArch.size + pLes.size} 项？`}
              description="会先自动备份一份，删掉的内容进回收站。"
              okText="清理"
              danger
              disabled={!pArch.size && !pLes.size}
              onConfirm={() => void runClean("按课堂清理")}
            >
              <Button size="sm" variant="danger"
                disabled={(!pArch.size && !pLes.size) || busy}>
                清理选中项
              </Button>
            </Popconfirm>
          </div>
        }
      >
        {!cls ? <Empty title="读取中…" /> : (
          <div className="flex flex-col gap-4">
            <section>
              <div className="mb-2 flex items-center justify-between">
                <div className="text-[12px] font-medium text-ink-sub">
                  归档快照 {cls.archives.length} 份
                  {archEmpty.length ? `（${archEmpty.length} 份是空的）` : ""}
                </div>
                <Button size="sm" variant="ghost"
                  onClick={() => setPArch(
                    pArch.size === archEmpty.length ? new Set() : new Set(archEmpty.map((a) => a.id)))}>
                  {pArch.size === archEmpty.length && archEmpty.length ? "取消全选" : "全选空归档"}
                </Button>
              </div>
              <div className="flex flex-col gap-1">
                {archBusy.length > 0 && (
                  <div className="text-[12px] text-ink-faint">含记录 {archBusy.length} 份（删掉会一起丢掉那节课的作答）</div>
                )}
                {cls.archives.map((a) => (
                  <label key={a.id}
                    className={cn("flex cursor-pointer items-center gap-3 rounded-[8px] border border-line px-3 py-2",
                      pArch.has(a.id) && "border-brand bg-brand-soft/60")}>
                    <input type="checkbox" className="accent-[var(--color-brand)]"
                      checked={pArch.has(a.id)}
                      onChange={() => setPArch(toggleSet(pArch, a.id))} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px]">
                        {a.label || `归档 #${a.id}`}
                      </span>
                      <span className="text-[12px] text-ink-faint">
                        {fmtDay(a.ts)} · 作答 {a.reports} · 在座 {a.seen} · 呼叫 {a.calls}
                      </span>
                    </span>
                    {a.empty && <Badge tone="ok">空</Badge>}
                  </label>
                ))}
                {!cls.archives.length && <Empty title="没有归档快照" />}
              </div>
            </section>

            <section>
              <div className="mb-2 flex items-center justify-between">
                <div className="text-[12px] font-medium text-ink-sub">
                  课堂记录 {cls.lessons.length} 条
                  {cls.counts.lessonsZero ? `（${cls.counts.lessonsZero} 条 0 秒）` : ""}
                </div>
                <Button size="sm" variant="ghost"
                  onClick={() => {
                    const zero = cls.lessons.filter((x) => x.endedAt && !x.seconds && !x.running);
                    setPLes(pLes.size === zero.length ? new Set() : new Set(zero.map((x) => x.id)));
                  }}>
                  全选 0 秒记录
                </Button>
              </div>
              <div className="flex flex-col gap-1">
                {cls.lessons.map((x) => (
                  <label key={x.id}
                    className={cn("flex items-center gap-3 rounded-[8px] border border-line px-3 py-2",
                      x.running ? "cursor-not-allowed opacity-60" : "cursor-pointer",
                      pLes.has(x.id) && "border-brand bg-brand-soft/60")}>
                    <input type="checkbox" className="accent-[var(--color-brand)]"
                      disabled={x.running}
                      checked={pLes.has(x.id)}
                      onChange={() => setPLes(toggleSet(pLes, x.id))} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px]">
                        {x.klass ? `${x.klass} 班` : "未记班级"}
                        {x.label ? ` · ${x.label}` : ""}
                      </span>
                      <span className="text-[12px] text-ink-faint">
                        {fmtDay(x.startedAt)} · {fmtDur(x.seconds)} · 作答 {x.reports}
                      </span>
                    </span>
                    {x.running && <Badge tone="warn">进行中</Badge>}
                  </label>
                ))}
                {!cls.lessons.length && <Empty title="没有课堂记录" />}
              </div>
            </section>

            <div className="rounded-[8px] bg-card-alt px-3 py-2 text-[12px] leading-relaxed text-ink-faint">
              删归档会连带删掉「这次归档对应的那节课」，两份记录一起进回收站；
              删课堂只删这一条，不动归档。
            </div>
          </div>
        )}
      </Drawer>

      {/* -------------------------------------------------- 抽屉：名单外的人 */}
      <Drawer
        open={drawer === "orphans"}
        onClose={() => setDrawer("")}
        title="名单外的人"
        subtitle="名单里已经删掉、但数据还留着的人与空班级"
        width={496}
        footer={
          <div className="flex items-center justify-between gap-3">
            <span className="text-[12px] text-ink-faint">
              已选 {pPerson.size + pClass.size} 项
            </span>
            <Popconfirm
              title={`清掉选中的 ${pPerson.size + pClass.size} 项？`}
              description="会先自动备份，删掉的内容进回收站。"
              okText="清理"
              danger
              disabled={!pPerson.size && !pClass.size}
              onConfirm={() => void runClean("名单外清理")}
            >
              <Button size="sm" variant="danger"
                disabled={(!pPerson.size && !pClass.size) || busy}>
                清理选中项
              </Button>
            </Popconfirm>
          </div>
        }
      >
        {!orp ? <Empty title="读取中…" /> : (
          <div className="flex flex-col gap-4">
            <section>
              <div className="mb-2 flex items-center justify-between">
                <div className="text-[12px] font-medium text-ink-sub">
                  名单里找不到的人 {orp.people.length} 个
                </div>
                <Button size="sm" variant="ghost"
                  onClick={() => setPPerson(
                    pPerson.size === orp.people.length
                      ? new Set()
                      : new Set(orp.people.map((p) => key(p.klass, p.student))))}>
                  {pPerson.size === orp.people.length && orp.people.length ? "取消全选" : "全选"}
                </Button>
              </div>
              <div className="flex flex-col gap-1">
                {orp.people.map((p) => {
                  const k = key(p.klass, p.student);
                  return (
                    <label key={k}
                      className={cn("flex cursor-pointer items-center gap-3 rounded-[8px] border border-line px-3 py-2",
                        pPerson.has(k) && "border-brand bg-brand-soft/60")}>
                      <input type="checkbox" className="accent-[var(--color-brand)]"
                        checked={pPerson.has(k)}
                        onChange={() => setPPerson(toggleSet(pPerson, k))} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13px]">{p.klass} 班 · {p.student}</span>
                        <span className="text-[12px] text-ink-faint">
                          {p.stars} 星 · 账本 {p.ledger} 条 · 作答 {p.attempts + p.reports} 条
                        </span>
                      </span>
                    </label>
                  );
                })}
                {!orp.people.length && <Empty title="没有名单外的人" />}
              </div>
            </section>

            <section>
              <div className="mb-2 flex items-center justify-between">
                <div className="text-[12px] font-medium text-ink-sub">
                  名单里一个人都没有的班 {orp.counts.emptyClasses} 个
                </div>
              </div>
              <div className="flex flex-col gap-1">
                {orp.classes.filter((x) => x.orphan).map((x) => (
                  <label key={x.klass}
                    className={cn("flex cursor-pointer items-center gap-3 rounded-[8px] border border-line px-3 py-2",
                      pClass.has(x.klass) && "border-brand bg-brand-soft/60")}>
                    <input type="checkbox" className="accent-[var(--color-brand)]"
                      checked={pClass.has(x.klass)}
                      onChange={() => setPClass(toggleSet(pClass, x.klass))} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px]">{x.klass} 班</span>
                      <span className="text-[12px] text-ink-faint">
                        任务 {x.tasks} · 课堂 {x.lessons} · 进度 {x.progress}
                      </span>
                    </span>
                  </label>
                ))}
                {!orp.counts.emptyClasses && <Empty title="没有空班级" />}
              </div>
            </section>

            <div className="rounded-[8px] bg-card-alt px-3 py-2 text-[12px] leading-relaxed text-ink-faint">
              清空班级会把它的课堂任务、讲课进度和这个班里的人一起带走 ——
              班都不存在了，这些数据再留着也没人认领。班名册里也会一并摘掉。
            </div>
          </div>
        )}
      </Drawer>

      {/* ------------------------------------------------------ 抽屉：回收站 */}
      <Drawer
        open={drawer === "trash"}
        onClose={() => setDrawer("")}
        title="回收站"
        subtitle="删掉的内容都在这里，可以原样恢复"
        width={560}
      >
        <div className="flex flex-col gap-1">
          {trash.map((t) => (
            <div key={t.id}
              className="flex items-center gap-3 rounded-[8px] border border-line px-3 py-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13px]">
                  {t.table}{t.klass ? ` · ${t.klass}` : ""}{t.student ? ` · ${t.student}` : ""}
                </span>
                <span className="text-[12px] text-ink-faint">
                  {fmtDay(t.deletedAt)} · {t.reason || "手动清理"}
                </span>
              </span>
              <Button size="sm" variant="ghost" onClick={() => void restore([t.id])}>恢复</Button>
              <Popconfirm title="彻底删除这条？" description="彻底删除后无法恢复。"
                okText="彻底删除" danger onConfirm={() => void purge([t.id])}>
                <Button size="sm" variant="ghost">删除</Button>
              </Popconfirm>
            </div>
          ))}
          {!trash.length && <Empty title="回收站是空的" />}
        </div>
      </Drawer>

      {/* ------------------------------------------------------ 抽屉：操作记录 */}
      <Drawer
        open={drawer === "log"}
        onClose={() => setDrawer("")}
        title="操作记录"
        subtitle="最近 100 条数据维护动作"
        width={560}
      >
        <div className="flex flex-col gap-1">
          {logs.map((l) => (
            <div key={l.id} className="rounded-[8px] border border-line px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px]">{l.action}</span>
                <span className="text-[12px] text-ink-faint">{fmtDay(l.createdAt)}</span>
              </div>
              <div className="mt-0.5 break-all text-[12px] text-ink-faint">
                {typeof l.detail === "object" ? JSON.stringify(l.detail) : String(l.detail)}
              </div>
            </div>
          ))}
          {!logs.length && <Empty title="还没有操作记录" />}
        </div>
      </Drawer>

      {/* -------------------------------------------------- 弹窗：清理旧备份 */}
      {bkOpen && (
        <>
          <div className="fixed inset-0 z-[var(--z-drawer-mask)] scrim-base"
            onClick={() => { if (!busy && !restoring) setBkOpen(false); }} />
          <div className="fixed left-1/2 top-1/2 z-[var(--z-drawer)] w-[min(100vw-32px,600px)] -translate-x-1/2 -translate-y-1/2">
            <Card className="px-5 py-4">
              <div className="text-[14px] font-semibold">清理旧备份 / 从备份恢复</div>
              <div className="mt-1 text-[12px] text-ink-faint">
                保留最近几份，更早的删掉。只删备份，不碰成绩库。
                {bk?.autoKeepDaily
                  ? `自动备份每天一份，保留最近 ${bk.autoKeepDaily} 份 + 最近 ${bk.autoKeepWeekly ?? 8} 周每周保底 1 份。`
                  : ""}
              </div>
              {bk?.mirrorDir ? (
                <div className="mt-1 break-all text-[12px] text-ink-faint">
                  第二份备份：{bk.mirrorDir}（{bk.mirrorCount ?? 0} 份 · {fmtSize(bk.mirrorSize)}）
                </div>
              ) : null}

              <div className="mt-4 grid grid-cols-3 gap-2 text-center">
                <div className="rounded-[8px] bg-card-alt py-2">
                  <div className="text-[12px] text-ink-faint">现有</div>
                  <div className="mt-0.5 text-[15px] font-semibold tabular-nums">
                    {bk?.count ?? "—"} 份
                  </div>
                  <div className="text-[12px] text-ink-faint">{fmtSize(bk?.size)}</div>
                </div>
                <div className="rounded-[8px] bg-ok-soft py-2">
                  <div className="text-[12px] text-ink-faint">保留</div>
                  <div className="mt-0.5 text-[15px] font-semibold tabular-nums">
                    {Math.min(keep, bk?.count ?? 0)} 份
                  </div>
                  <div className="text-[12px] text-ink-faint">
                    {fmtSize((bk?.items || []).slice(0, keep).reduce((s, x) => s + x.size, 0))}
                  </div>
                </div>
                <div className="rounded-[8px] bg-danger-soft py-2">
                  <div className="text-[12px] text-ink-faint">删除</div>
                  <div className="mt-0.5 text-[15px] font-semibold tabular-nums">
                    {Math.max(0, (bk?.count ?? 0) - keep)} 份
                  </div>
                  <div className="text-[12px] text-ink-faint">
                    {fmtSize((bk?.items || []).slice(keep).reduce((s, x) => s + x.size, 0))}
                  </div>
                </div>
              </div>

              <div className="mt-4">
                <div className="mb-2 text-[12px] text-ink-sub">保留数量</div>
                <div className="flex gap-2">
                  {[10, 20, 50].map((n) => (
                    <Button key={n} size="sm"
                      variant={keep === n ? "primary" : "secondary"}
                      onClick={() => setKeep(n)}>{n}</Button>
                  ))}
                </div>
              </div>

              <div className="mt-4 rounded-[8px] bg-warn-soft px-3 py-2 text-[12px] leading-relaxed text-ink-sub">
                删掉的备份不能恢复。如果最近还要拿旧备份找回数据，先别清。
              </div>

              <div className="mt-4 flex items-center justify-end gap-2">
                <Button size="sm" variant="ghost" disabled={busy || !!restoring}
                  onClick={() => setBkOpen(false)}>取消</Button>
                <Popconfirm
                  title={`删掉 ${Math.max(0, (bk?.count ?? 0) - keep)} 份旧备份？`}
                  description="只保留最近的那几份，更早的直接删除。"
                  okText="删除旧备份"
                  danger
                  disabled={busy || !!restoring || (bk?.count ?? 0) <= keep}
                  onConfirm={() => void prune()}
                >
                  <Button size="sm" variant="danger"
                    disabled={busy || !!restoring || (bk?.count ?? 0) <= keep}>
                    删除旧备份
                  </Button>
                </Popconfirm>
              </div>

              {/* ★ 7.2.2 数据防呆：从整库备份恢复（平时也能用；首页红条是它的快捷入口） */}
              <div className="mt-4 border-t border-line pt-3">
                <div className="mb-1 text-[12px] font-medium text-ink-sub">从备份恢复整个数据库</div>
                <div className="mb-2 text-[12px] leading-relaxed text-ink-faint">
                  整库替换当前数据（名单 / 成绩 / 宠物回到那份备份当时的样子）。
                  恢复前会自动把当前库另存一份到备份目录，可退回；上课进行中不能恢复。
                </div>
                <div className="flex max-h-[200px] flex-col gap-1 overflow-y-auto">
                  {(bk?.items || []).map((it) => (
                    <div key={it.name}
                      className="flex items-center gap-2 rounded-[8px] border border-line px-3 py-1.5">
                      <span className="min-w-0 flex-1 truncate text-[12px]">
                        {fmtDay(it.ts)} <span className="text-ink-faint">· {fmtSize(it.size)} · {it.name}</span>
                      </span>
                      <Popconfirm
                        title={`用 ${fmtDay(it.ts)} 的这份备份恢复？`}
                        description="整库替换当前数据。恢复前会自动保存当前库一份。"
                        okText="恢复整库"
                        danger
                        disabled={!!restoring || busy}
                        onConfirm={() => void doRestoreBackup(it.name)}
                      >
                        <Button size="sm" variant="secondary" disabled={!!restoring || busy}>
                          {restoring === it.name ? "恢复中…" : "恢复"}
                        </Button>
                      </Popconfirm>
                    </div>
                  ))}
                  {!(bk?.items || []).length && <Empty title="还没有备份" />}
                </div>
              </div>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

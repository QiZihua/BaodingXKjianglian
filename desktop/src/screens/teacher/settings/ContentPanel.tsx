/* 设置页 · 题库与判分（5.2.1 重构）
 *
 * 老师来这里只关心四件事：
 *   1) 现在用的是哪一版（题库 / 评分规则 / 题量）；
 *   2) 怎么更新（增量补丁 / 从本机题库重建 / 自动构建）；
 *   3) 更新什么时候生效（一律下课后，紧急才立即切换）；
 *   4) 出问题怎么退回去（版本历史切回）。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import { Alert } from "@/components/ui/feedback";
import ConfirmDialog from "@/components/ConfirmDialog";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";
import type {
  ContentHistory,
  ContentHistoryItem,
  ContentStatus,
  PatchPreview,
} from "@/lib/apiTeacher";
import PatchPreviewDialog from "./PatchPreviewDialog";

const TYPE_LABEL: Record<string, string> = {
  word: "Word",
  excel: "Excel",
  ppt: "PPT",
  win: "Windows",
  net: "网络",
  choice: "选择判断",
  single: "选择",
  judge: "判断",
};

function fmtTime(s: string): string {
  if (!s) return "—";
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const now = new Date();
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff === 0) return `今天 ${hm}`;
  if (diff === 1) return `昨天 ${hm}`;
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate(),
  ).padStart(2, "0")} ${hm}`;
}

function shortVer(v: string): string {
  if (!v) return "—";
  if (v.length <= 20) return v;
  return `${v.slice(0, 8)}…${v.slice(-7)}`;
}

export default function ContentPanel() {
  const [status, setStatus] = useState<ContentStatus | null>(null);
  const [history, setHistory] = useState<ContentHistory | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [preview, setPreview] = useState<PatchPreview | null>(null);
  const [patchPath, setPatchPath] = useState("");
  const [confirmActivate, setConfirmActivate] = useState<string | null>(null);
  const [confirmForce, setConfirmForce] = useState(false);

  const load = useCallback(async () => {
    try {
      const [s, h] = await Promise.all([
        teacherApi.contentStatus(),
        teacherApi.contentHistory().catch(() => null),
      ]);
      setStatus(s);
      setHistory(h);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读取内容状态失败");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /* 内核刚启动时内容包还在后台构建（status 会先返回 0 题），
     这里跟到就绪为止；最多跟 2 分钟，避免异常时空转。 */
  const polls = useRef(0);
  useEffect(() => {
    const notReady = !status?.version || status.build?.active;
    if (!notReady || polls.current > 48) return;
    const t = setInterval(() => {
      polls.current += 1;
      void load();
    }, 2500);
    return () => clearInterval(t);
  }, [status, load]);

  const run = async (
    fn: () => Promise<unknown>,
    okMsg: string,
    failMsg: string,
  ) => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await fn();
      await load();
      setMsg(okMsg);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : failMsg);
    } finally {
      setBusy(false);
    }
  };

  /* ---------------- 选补丁 → 先预览 ---------------- */
  const pickPatch = async () => {
    if (!isShell()) {
      setErr("浏览器环境不支持文件选择，请在客户端里操作。");
      return;
    }
    const p = await invoke<string | null>("pick_file", { title: "选择增量补丁包" });
    if (!p) return;
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const pv = await teacherApi.contentPatchPreview(p);
      setPatchPath(p);
      setPreview(pv);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "补丁校验失败");
    } finally {
      setBusy(false);
    }
  };

  const confirmImport = async () => {
    if (!patchPath) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await teacherApi.contentPatchImport(patchPath, false);
      setPreview(null);
      setPatchPath("");
      await load();
      const steps = Math.max(0, (r.chain?.length ?? 0) - 2);
      const suffix = steps > 0 ? `（自动补齐了 ${steps} 个中间版本）` : "";
      setMsg(
        r.pending_version
          ? `补丁已保存到本机补丁库，本节课下课后自动生效${suffix}`
          : `补丁已生效（当前没有课在上）${suffix}`,
      );
      setStatus(r);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "应用补丁失败");
    } finally {
      setBusy(false);
    }
  };

  /* 从本机补丁库 / 历史行打开某条补丁的逐题明细 */
  const openPatchDetail = async (path?: string) => {
    if (!path) {
      setErr("这条补丁在本机补丁库里找不到文件，无法重新查看明细。");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const pv = await teacherApi.contentPatchPreview(path);
      setPatchPath(path);
      setPreview(pv);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读取补丁明细失败");
    } finally {
      setBusy(false);
    }
  };

  /* ---------------- 渲染 ---------------- */
  const build = status?.build;
  const building = !!build?.active;
  const failed = !!status?.error || (!!build?.error && !building);
  const pending = status?.pending_version || "";

  const manifest = status?.manifest ?? {};
  const counts = (manifest.counts ?? {}) as Record<string, number>;
  const countText = Object.keys(counts).length
    ? Object.entries(counts)
        .map(([k, v]) => `${TYPE_LABEL[k] ?? k} ${v}`)
        .join(" · ")
    : "—";

  return (
    <div className="space-y-3">
      {/* 状态条 */}
      <div
        className={cn(
          "flex items-center gap-2 rounded-[10px] border px-3 py-2 text-[12.5px]",
          building && "border-warn/30 bg-warn-soft text-warn",
          !building && failed && "border-danger/25 bg-danger-soft text-danger",
          !building && !failed && pending && "border-brand/30 bg-brand-soft text-brand-dark",
          !building && !failed && !pending && "border-ok/30 bg-ok-soft text-ok",
        )}
      >
        <span className="h-2 w-2 shrink-0 rounded-full bg-current" />
        <span className="min-w-0 flex-1">
          {building ? (
            <>
              正在从本机题库重建内容包 … {build?.stage || "处理中"}
              <span className="opacity-70"> · 期间照常上课</span>
            </>
          ) : failed ? (
            <>内容服务异常：{status?.error || build?.error}</>
          ) : pending ? (
            <>
              补丁 <code className="rounded bg-card/70 px-1">{shortVer(pending)}</code> 已保存 ·{" "}
              <b>下课后自动切换</b>（当前仍用 {shortVer(status?.version ?? "")} ·{" "}
              {status?.question_count ?? 0} 题）
            </>
          ) : (
            <>
              内容就绪 · {status?.question_count ?? 0} 题 · 题库{" "}
              <code className="rounded bg-card/70 px-1">{shortVer(status?.version ?? "")}</code>
              {manifest.rule_patch_version ? (
                <>
                  {" · "}规则{" "}
                  <code className="rounded bg-card/70 px-1">
                    {manifest.rule_patch_version.slice(0, 8)}
                  </code>
                </>
              ) : null}
              {manifest.required_student_protocol ? (
                <>
                  {" · "}学生端协议{" "}
                  <code className="rounded bg-card/70 px-1">
                    {manifest.required_student_protocol}
                  </code>
                </>
              ) : null}
            </>
          )}
        </span>
        {building || failed ? (
          <Button
            size="sm"
            variant="secondary"
            loading={busy}
            onClick={() => void run(() => teacherApi.contentRebuild(), "已重新构建", "重建失败")}
          >
            {failed ? "重试构建" : "重新构建"}
          </Button>
        ) : (
          <Button
            size="sm"
            variant="secondary"
            loading={busy}
            title="重新读取本机内容版本；本机未配置远程更新源时不会下载"
            onClick={() => {
              void load();
              setMsg("已是最新（本机未配置远程更新源，更新请用下方「导入更新补丁」）");
            }}
          >
            检查更新
          </Button>
        )}
      </div>

      {err ? (
        <Alert tone="danger" title="操作失败">
          {err}
        </Alert>
      ) : null}
      {msg ? (
        <Alert tone="ok" action={{ label: "知道了", onClick: () => setMsg(null) }}>
          {msg}
        </Alert>
      ) : null}

      {/* 当前内容 */}
      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">当前内容</h3>
          <span className="text-[11.5px] text-ink-faint">
            安装包自带最新题库；日常更新走增量补丁
          </span>
          <span className="flex-1" />
          {status && !failed ? <Badge tone="ok">运行中</Badge> : null}
        </div>

        {!status ? (
          <div className="text-[12px] text-ink-faint">正在读取…</div>
        ) : (
          <>
            <div className="grid grid-cols-4 gap-2">
              <Metric k="题库版本" v={shortVer(status.version)} tip={status.version} small />
              <Metric k="题量" v={`${status.question_count} 题`} />
              <Metric
                k="评分规则"
                v={manifest.rule_patch_version ? manifest.rule_patch_version.slice(0, 8) : "—"}
                small
              />
              <Metric
                k="判分引擎"
                v={manifest.grader_engine_version ? manifest.grader_engine_version.slice(0, 13) : "—"}
                small
              />
            </div>

            <details className="mt-2">
              <summary className="cursor-pointer text-[11.5px] text-brand-dark">
                分布与来源
              </summary>
              <div className="mt-1.5 space-y-1 rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[12px]">
                <Row k="题型分布" v={countText} />
                <Row k="来源" v={sourceText(history, status.version)} />
                <Row k="内容包哈希" v={manifest.source_hash || "—"} mono />
                <Row k="构建时间" v={fmtTime(manifest.created_at || "")} />
                <Row k="内容服务" v={`127.0.0.1:${status.port} · 本机学生端直连`} mono />
                {status.error ? <Row k="异常" v={status.error} danger /> : null}
              </div>
            </details>
          </>
        )}
      </Card>

      {/* 更新 */}
      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">更新题库与评分</h3>
          <span className="text-[11.5px] text-ink-faint">
            补丁导入后固定保存在本机，可重复应用、可回退
          </span>
        </div>

        <div className="space-y-2">
          <Entry
            icon="↑"
            title="导入更新补丁（.xkpack）"
            desc="增量包：只带变化的题目、素材与评分规则。导入前先看逐题明细，确认后才保存。"
            action={
              <Button size="sm" variant="primary" disabled={busy} onClick={() => void pickPatch()}>
                选择补丁…
              </Button>
            }
          />
          <Entry
            icon="↻"
            tone="ok"
            title="从本机题库重建"
            desc="题库目录被替换或改动后用它重扫重算（安装目录下的「题库」文件夹）。"
            action={
              <Button
                size="sm"
                loading={busy}
                onClick={() =>
                  void run(() => teacherApi.contentRebuild(), "已按本机题库重建内容包", "重建失败")
                }
              >
                扫描并重建
              </Button>
            }
          />
          <Entry
            icon="⚙"
            title="自动构建"
            desc="启动时自动检查题库变化，有变化就重建内容包；失败会在这里给出原因与重试。"
            action={
              building ? (
                <Badge tone="warn">构建中</Badge>
              ) : failed ? (
                <Badge tone="danger">构建失败</Badge>
              ) : (
                <Badge tone="muted">上次成功 {fmtTime(manifest.created_at || "")}</Badge>
              )
            }
          />
        </div>

        {/* 本机补丁库 */}
        <details className="mt-2">
          <summary className="cursor-pointer text-[11.5px] text-brand-dark">
            本机补丁库（{(history?.items ?? []).filter((i) => i.source === "patch").length} 个）
          </summary>
          <div className="mt-1.5">
            {(history?.items ?? []).filter((i) => i.source === "patch").length === 0 ? (
              <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11.5px] text-ink-faint">
                还没有导入过补丁。补丁会保存在
                <code className="mx-1 rounded bg-card px-1">
                  %LOCALAPPDATA%\XKTeacher\content\patches\
                </code>
                ，升级/重装都不会丢。
              </div>
            ) : (
              <>
                <div className="overflow-hidden rounded-[8px] border border-line">
                  <table className="w-full text-[12px]">
                    <thead className="bg-card-alt text-[11px] text-ink-faint">
                      <tr>
                        <th className="px-2 py-1.5 text-left font-normal">补丁</th>
                        <th className="px-2 py-1.5 text-left font-normal">基线 → 目标</th>
                        <th className="px-2 py-1.5 text-left font-normal">大小</th>
                        <th className="px-2 py-1.5 text-left font-normal">导入时间</th>
                        <th className="px-2 py-1.5 text-left font-normal">状态</th>
                        <th className="px-2 py-1.5" />
                      </tr>
                    </thead>
                    <tbody>
                      {(history?.items ?? [])
                        .filter((i) => i.source === "patch")
                        .map((i) => (
                          <tr key={i.version} className="border-t border-line">
                            <td className="max-w-[190px] truncate px-2 py-1.5">
                              <code className="text-[11.5px]" title={i.source_name || i.version}>
                                {i.source_name || shortVer(i.version)}
                              </code>
                            </td>
                            <td className="px-2 py-1.5 text-[11.5px] text-ink-sub">
                              {i.source_base ? shortVer(i.source_base) : "—"} →{" "}
                              {shortVer(i.version)}
                            </td>
                            <td className="px-2 py-1.5 tnum text-ink-sub">
                              {i.source_size ? `${(i.source_size / 1024).toFixed(0)} KB` : "—"}
                            </td>
                            <td className="px-2 py-1.5 tnum text-ink-sub">{fmtTime(i.created_at)}</td>
                            <td className="px-2 py-1.5">
                              {i.current ? (
                                <Badge tone="ok">已生效</Badge>
                              ) : i.pending ? (
                                <Badge tone="brand">待生效</Badge>
                              ) : (
                                <Badge tone="muted">历史版本</Badge>
                              )}
                            </td>
                            <td className="px-2 py-1.5 text-right">
                              {i.pending || i.current ? (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={busy}
                                  onClick={() => void openPatchDetail(i.patch_path)}
                                >
                                  查看明细
                                </Button>
                              ) : (
                                <span className="text-[11.5px] text-ink-faint">—</span>
                              )}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
                <div className="mt-1.5 break-all text-[11.5px] text-ink-faint">
                  保存位置：<code className="rounded bg-card px-1">%LOCALAPPDATA%\XKTeacher\content\patches\</code>
                  （不在安装目录，升级/重装不丢）
                </div>
              </>
            )}
          </div>
        </details>
      </Card>

      {/* 生效时机 */}
      <Card className="px-4 py-3">
        <div className="mb-2 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">生效时机</h3>
          <span className="flex-1" />
          <Badge tone="brand">下课后生效</Badge>
        </div>

        <Alert tone="info">
          补丁一律等下课再切换：导完先进入「待生效」，本节下课后自动切到新版本；
          正在做题的学生不受影响，不用把他们踢出去重做。
        </Alert>

        {pending ? (
          <>
            <div className="mt-2 space-y-1 text-[12px]">
              <Row k="待生效" v={`${shortVer(pending)}（${pendingQuestions(history, pending)} 题）`} />
              <Row
                k="切换时机"
                v="本节课「下课」时（下课动作会顺带完成切换）"
              />
            </div>
            <div className="mt-2 flex items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                loading={busy}
                onClick={() =>
                  void run(() => teacherApi.contentPendingClear(), "已取消待生效补丁", "取消失败")
                }
              >
                取消待生效
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirmForce(true)}>
                紧急立即切换
              </Button>
            </div>
            <div className="mt-1 text-[11.5px] text-ink-faint">
              紧急切换只在题目内容错误、必须马上纠正时用；在线学生会重新拉题面。
            </div>
          </>
        ) : (
          <div className="mt-2 text-[12px] text-ink-faint">
            当前没有待生效的补丁。导入补丁后会显示在这里，等下课时自动切换。
          </div>
        )}
      </Card>

      {/* 版本历史 */}
      <Card className="px-4 py-3">
        <div className="mb-2 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">版本历史</h3>
          <span className="text-[11.5px] text-ink-faint">
            保留最近 {history?.keep ?? 3} 个版本，可随时切回
          </span>
        </div>

        {!history ? (
          <div className="text-[12px] text-ink-faint">正在读取…</div>
        ) : (
          <>
            <div className="overflow-hidden rounded-[8px] border border-line">
              <table className="w-full text-[12px]">
                <thead className="bg-card-alt text-[11px] text-ink-faint">
                  <tr>
                    <th className="px-2 py-1.5 text-left font-normal">版本</th>
                    <th className="px-2 py-1.5 text-left font-normal">题量</th>
                    <th className="px-2 py-1.5 text-left font-normal">评分规则</th>
                    <th className="px-2 py-1.5 text-left font-normal">来源</th>
                    <th className="px-2 py-1.5 text-left font-normal">时间</th>
                    <th className="px-2 py-1.5 text-left font-normal">状态</th>
                    <th className="px-2 py-1.5" />
                  </tr>
                </thead>
                <tbody>
                  {history.items.map((i) => (
                    <tr
                      key={i.version}
                      className={cn("border-t border-line", i.pending && "bg-brand-soft/40")}
                    >
                      <td className="px-2 py-1.5">
                        <code className="text-[11.5px]" title={i.version}>
                          {shortVer(i.version)}
                        </code>
                      </td>
                      <td className="px-2 py-1.5 tnum">{i.questions}</td>
                      <td className="px-2 py-1.5">
                        <code className="text-[11.5px]">{i.rule_patch_version || "—"}</code>
                      </td>
                      <td className="px-2 py-1.5 text-ink-sub">
                        {i.source === "patch" ? `补丁 ${i.source_name || ""}`.trim() : "安装包内置"}
                      </td>
                      <td className="px-2 py-1.5 tnum">{fmtTime(i.created_at)}</td>
                      <td className="px-2 py-1.5">
                        {i.current ? (
                          <Badge tone="ok">当前</Badge>
                        ) : i.pending ? (
                          <Badge tone="brand">待生效</Badge>
                        ) : (
                          <Badge tone="muted">可切回</Badge>
                        )}
                      </td>
                      <td className="px-2 py-1.5 text-right">
                        {i.current ? (
                          <span className="text-ink-faint">—</span>
                        ) : i.pending ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() => void openPatchDetail(i.patch_path)}
                          >
                            明细
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            title="切换同样在下课后生效；已交卷成绩不动"
                            onClick={() => setConfirmActivate(i.version)}
                          >
                            切回此版本
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-1.5 text-[11.5px] text-ink-faint">
              切回同样在下课后生效；已交卷成绩不动，只影响之后下发的题目。
            </div>
          </>
        )}
      </Card>

      {/* 远程判分题型 */}
      <Card className="px-4 py-3">
        <div className="mb-2 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">远程判分题型</h3>
          <span className="text-[11.5px] text-ink-faint">勾选的题型由教师端集中判分</span>
          <span className="flex-1" />
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={() =>
              void run(
                () =>
                  teacherApi.contentEnabledTypes([
                    "word",
                    "excel",
                    "ppt",
                    "win",
                    "net",
                    "choice",
                  ]),
                "已按题库分布开启全部 6 类题型",
                "设置失败",
              )
            }
          >
            按题库全部开启
          </Button>
        </div>

        <Alert tone="warn">
          未勾选的题型，学生交卷会判分失败。默认只开 Windows / 网络；Office 与选择题需要在这里手动开启
          （5.2.0 学生端是瘦壳，不带本地判分）。
        </Alert>

        <div className="mt-2 flex flex-wrap gap-1.5">
          {[
            { key: "word", label: "Word" },
            { key: "excel", label: "Excel" },
            { key: "ppt", label: "PPT" },
            { key: "win", label: "Windows" },
            { key: "net", label: "网络" },
            { key: "choice", label: "选择 / 判断" },
          ].map((t) => {
            const on = (status?.enabled_types ?? []).includes(t.key);
            return (
              <button
                key={t.key}
                type="button"
                aria-pressed={on}
                disabled={busy}
                onClick={() => {
                  const cur = new Set(status?.enabled_types ?? []);
                  if (on) cur.delete(t.key);
                  else cur.add(t.key);
                  void run(
                    () => teacherApi.contentEnabledTypes(Array.from(cur)),
                    `${t.label} 已${on ? "关闭" : "开启"}远程判分`,
                    "设置失败",
                  );
                }}
                className={cn(
                  "flex items-center gap-1.5 rounded-full border px-3 py-1 text-[11.5px]",
                  on
                    ? "border-brand bg-brand-soft font-medium text-brand-dark"
                    : "border-line bg-card text-ink-sub hover:bg-card-alt",
                  busy && "opacity-60",
                )}
              >
                <span
                  className={cn(
                    "grid h-3 w-3 place-items-center rounded-[3px] border text-[9px]",
                    on ? "border-brand bg-brand text-white" : "border-current",
                  )}
                >
                  {on ? "✓" : ""}
                </span>
                {t.label}
              </button>
            );
          })}
        </div>
      </Card>

      {/* 弹窗 */}
      {preview ? (
        <PatchPreviewDialog
          preview={preview}
          busy={busy}
          onClose={() => {
            if (!busy) {
              setPreview(null);
              setPatchPath("");
            }
          }}
          onConfirm={() => void confirmImport()}
        />
      ) : null}

      {confirmActivate ? (
        <ConfirmDialog
          title="切回这个版本？"
          body={`切回 ${shortVer(confirmActivate)} 后，之后下发的题目会用该版本的题库与评分规则。\n\n已交卷的成绩不受影响；切换同样在「下课」时生效。`}
          okText="下课后切回"
          cancelText="取消"
          onCancel={() => setConfirmActivate(null)}
          onOk={() => {
            const v = confirmActivate;
            setConfirmActivate(null);
            void run(() => teacherApi.contentActivate(v), "已切换版本", "切换失败");
          }}
        />
      ) : null}

      {confirmForce ? (
        <ConfirmDialog
          title="立即切换到待生效版本？"
          body={
            "正常路径是下课后自动切换。立即切换会让正在做题的学生重新拉题面，可能打断作答。\n\n只在题目内容错误、必须马上纠正时使用。"
          }
          okText="立即切换"
          cancelText="还是等下课"
          danger
          onCancel={() => setConfirmForce(false)}
          onOk={() => {
            setConfirmForce(false);
            void run(
              () => teacherApi.contentPendingApply(),
              "已立即切换到新版本",
              "切换失败",
            );
          }}
        />
      ) : null}
    </div>
  );
}

/* ---------------------------------------------------------------- 小组件 */
function Metric({ k, v, tip, small }: { k: string; v: string; tip?: string; small?: boolean }) {
  return (
    <div className="rounded-[9px] border border-line bg-card-alt px-2.5 py-2">
      <div className="text-[11px] text-ink-faint">{k}</div>
      <div
        className={cn("mt-0.5 break-all font-semibold", small ? "text-[12px]" : "text-[13px] tnum")}
        title={tip}
      >
        {v}
      </div>
    </div>
  );
}

function Row({
  k,
  v,
  mono,
  danger,
}: {
  k: string;
  v: string;
  mono?: boolean;
  danger?: boolean;
}) {
  return (
    <div className="grid grid-cols-[92px_1fr] gap-2">
      <span className="text-ink-faint">{k}</span>
      <span className={cn("break-all", mono && "font-mono text-[11.5px]", danger && "text-danger")}>
        {v}
      </span>
    </div>
  );
}

function Entry({
  icon,
  title,
  desc,
  action,
  tone,
}: {
  icon: string;
  title: string;
  desc: string;
  action: React.ReactNode;
  tone?: "ok";
}) {
  return (
    <div className="flex items-start gap-2.5 rounded-[9px] border border-line bg-card-alt p-2.5">
      <div
        className={cn(
          "grid h-[26px] w-[26px] shrink-0 place-items-center rounded-[7px] text-[13px] font-bold",
          tone === "ok" ? "bg-ok-soft text-ok" : "bg-brand-soft text-brand-dark",
        )}
      >
        {icon}
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-[12.5px] font-semibold">{title}</div>
        <div className="mt-0.5 text-[11.5px] leading-[1.6] text-ink-sub">{desc}</div>
      </div>
      <div className="shrink-0">{action}</div>
    </div>
  );
}

function sourceText(history: ContentHistory | null, version: string): string {
  const hit = (history?.items ?? []).find((i) => i.version === version);
  if (!hit) return "安装包内置题库（首次启动自动构建）";
  if (hit.source === "patch") return `增量补丁 ${hit.source_name || ""}`.trim();
  return "安装包内置题库（首次启动自动构建）";
}

function pendingQuestions(history: ContentHistory | null, version: string): number {
  const hit = (history?.items ?? []).find((i) => i.version === version);
  return hit?.questions ?? 0;
}

export type { ContentHistoryItem };

/* 设置页 · 题库与判分（5.4.0 重写，5.10 加「内容分发」）
 *
 * ★ 架构变更说明（老师能看懂的话）：
 *   5.2.0 曾把题库与判分搬到教师端（学生端瘦壳 + 教师端集中判分），
 *   2026-12-10 课堂上出现「全班同时评分 → 全班不能评分 / 不能结束下发」的故障，
 *   根因是 20 台机同时挤教师端一条成绩库连接。
 *   5.4.0 起题库与判分回到**每台学生机本机**。
 *
 * ★ 5.10 起，学生端每次**开机**会从教师端整包拉走题库与判分规则（冷启动同步），
 *   课上判分仍然全在本机，零网络依赖。所以老师换题不再需要重装学生端 ——
 *   这一页第一张卡就是干这件事的：重新生成内容包 → 学生下次开机自动拿到。
 */

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import { Alert, Drawer } from "@/components/ui/feedback";
import { ApiError, api } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";
import type { BankInfo } from "@/lib/api";
import type {
  BankBackup,
  BankImportPrecheck,
  BankImportResult,
  ContentDiff,
  ContentPkg,
} from "@/lib/teacherApi";

/** 题型展示顺序与中文名（与题目树左栏口径一致）。 */
const SUBJECTS: { key: keyof BankInfo["stats"]; label: string }[] = [
  { key: "word", label: "Word" },
  { key: "excel", label: "Excel" },
  { key: "ppt", label: "PPT" },
  { key: "win", label: "Windows" },
  { key: "net", label: "网络" },
  { key: "single", label: "单选" },
  { key: "judge", label: "判断" },
];

const MB = 1048576;

function nf(n: number) {
  return n.toLocaleString("zh-CN");
}

function mb(n: number) {
  return n > 0 ? `${(n / MB).toFixed(2)} MB` : "—";
}

function hhmm(ts: number) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default function ContentPanel() {
  const [bank, setBank] = useState<BankInfo | null>(null);
  const [pkg, setPkg] = useState<ContentPkg | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [summary, setSummary] = useState<ContentDiff | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const h = await api.health();
      setBank(h.bank);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读取题库状态失败");
    }
    try {
      const c = await teacherApi.contentState();
      setPkg(c.pkg ?? null);
    } catch {
      /* 内容服务没起来时这张卡显示"—"，不算错误 */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const reload = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await teacherApi.bankReload();
      setMsg(r.message || "已重新读取题库");
      await load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "重新读取失败，请确认题库文件完整");
    } finally {
      setBusy(false);
    }
  };

  const rebuild = async () => {
    setRebuilding(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await teacherApi.contentRebuild();
      setPkg(r.info ?? null);
      setSummary(r.diff ?? null);       // ★ 生成完成即弹「更新总结」
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "生成内容包失败");
    } finally {
      setRebuilding(false);
    }
  };

  const loaded = !!bank?.loaded;
  const total = bank?.total ?? 0;
  const stats = bank?.stats;
  const busyAll = busy || rebuilding;

  return (
    <div className="flex flex-col gap-4">
      {err ? <Alert tone="danger" title="操作失败">{err}</Alert> : null}
      {msg ? <Alert tone="ok" title="已更新">{msg}</Alert> : null}

      {/* ── 内容分发（5.10）────────────────────────────── */}
      <Card className="px-4 py-3.5">
        <div className="mb-1 flex flex-wrap items-center gap-2">
          <h3 className="text-[13px] font-semibold">内容分发</h3>
          <Badge tone={pkg?.running ? "ok" : "warn"} title={pkg ? `端口 ${pkg.port}` : ""}>
            {pkg?.running ? "内容服务已就绪" : "内容服务未启动"}
          </Badge>
          <Badge tone={pkg?.pinned ? "warn" : "ok"}>
            {pkg?.pinned ? "本堂已锁定" : "未锁定"}
          </Badge>
          {pkg?.enc ? (
            <Badge tone="muted" title="题库包在传输与暂存时已做混淆处理">
              已加密
            </Badge>
          ) : null}
          {pkg?.judge ? (
            <Badge tone="muted" title="这套题库自带评分模块，判分用包里那份">
              含评分模块{pkg.judge_version ? ` ${pkg.judge_version}` : ""}
            </Badge>
          ) : null}
          <span className="flex-1" />
          <Button size="sm" variant="ghost" disabled={busyAll} onClick={() => void load()}>
            刷新
          </Button>
        </div>
        <p className="mb-3 text-[12px] leading-[1.7] text-ink-faint">
          学生端<b className="text-ink-sub">每次开机</b>自动从这台教师机取最新题库与判分规则；
          改完题点「重新生成内容包」，学生下次开机自动生效。
          <b className="text-ink-sub">已经在做题的机器本轮仍用旧题</b>
          —— 一堂课只能有一套题，这是刻意的。
        </p>

        <div className="grid grid-cols-3 gap-3">
          <Metric k="题库版本" v={pkg?.version ? pkg.version.slice(0, 8) : "—"} mono />
          <Metric
            k="内容包"
            v={pkg && pkg.size > 0 ? `${mb(pkg.size)} · ${nf(pkg.count)} 个文件` : "—"}
            small
          />
          <Metric k="生成于" v={hhmm(pkg?.at ?? 0)} small />
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={busyAll} onClick={() => void rebuild()}>
            {rebuilding ? "生成中…" : "重新生成内容包"}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={busyAll || !pkg?.pinned}
            onClick={async () => {
              setErr(null);
              try {
                await teacherApi.contentUnlock();
                setMsg("已解锁：新题库对下一台开机的学生机生效");
                await load();
              } catch (e) {
                setErr(e instanceof ApiError ? e.message : "解锁失败");
              }
            }}
          >
            下课解锁版本
          </Button>
          <span className="text-[11px] text-ink-faint">
            课后自动解锁；下课没解锁成功时可以手动点一次。
          </span>
        </div>
      </Card>

      {/* ── 本机题库（原 5.4.0 卡片）────────────────────── */}
      <Card className="px-4 py-3.5">
        <div className="mb-1 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">本机题库</h3>
          <span className="flex-1" />
          <Badge tone={loaded ? "ok" : "danger"}>
            {loaded ? `已就绪 · ${total} 题` : "未加载"}
          </Badge>
        </div>
        <p className="mb-3 text-[12px] leading-[1.7] text-ink-faint">
          教师机自己这份题库 —— 内容分发就是把它打包发给学生端。
        </p>

        <div className="grid grid-cols-3 gap-3">
          <Metric k="题库名" v={bank?.name || "—"} small />
          <Metric k="题量" v={loaded ? String(total) : "0"} />
          <Metric k="读取耗时" v={bank ? `${bank.load_ms} ms` : "—"} />
        </div>

        <div className="mt-3 rounded-[8px] border border-line bg-card-alt px-3 py-2.5">
          <div className="text-[11px] text-ink-faint">题库位置</div>
          <div className="mt-1 break-all font-mono text-[12px] text-ink-sub">
            {bank?.path || "—"}
          </div>
        </div>

        {loaded ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {SUBJECTS.map((s) => {
              const n = Number(stats?.[s.key] ?? 0);
              return (
                <span
                  key={String(s.key)}
                  className={
                    n > 0
                      ? "rounded-full border border-ok/30 bg-ok-soft px-2.5 py-0.5 text-[11px] text-ok"
                      : "rounded-full border border-line-strong px-2.5 py-0.5 text-[11px] text-ink-faint"
                  }
                  title={`${s.label}：${n} 题`}
                >
                  {s.label} {n}
                </span>
              );
            })}
          </div>
        ) : (
          <div className="mt-3 rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[12px] leading-[1.7] text-warn">
            {bank?.message ||
              "题库目录里没找到 question.mdb。请检查安装目录下的「题库」文件夹是否完整。"}
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button size="sm" variant="ghost" disabled={busyAll} onClick={() => void reload()}>
            {busy ? "读取中…" : "重新读取题库"}
          </Button>
          <Button size="sm" disabled={busyAll} onClick={() => setImportOpen(true)}>
            导入内容包…
          </Button>
          <span className="text-[11px] text-ink-faint">
            换题库、换评分走这里；导入前会先给你看一眼具体变化。
          </span>
        </div>
      </Card>

      {/* ── 判分在哪台电脑上算（5.10 口径）───────────────── */}
      <Card className="px-4 py-3.5">
        <h3 className="mb-1 text-[13px] font-semibold">判分在哪台电脑上做</h3>
        <p className="mb-2.5 text-[12px] text-ink-faint">这决定了改题库后要做什么</p>
        <div className="flex flex-col gap-2 text-[12px] leading-[1.75] text-ink-sub">
          <p>
            <b className="text-ink">判分在学生机上完成。</b>
            每台学生端开机时从这台教师机整包取走题库与评分算子，学生点「评分」后在本机算出得分，
            再把成绩报给教师端。教师端只存成绩、做统计，不参与判分。
          </p>
          <p>
            <b className="text-ink">好处：</b>课上判分零网络依赖，全班同时评分不会互相排队，
            也不会出现「一台机器卡住、全班都不能评分」。
          </p>
          <p>
            <b className="text-ink">换题库只要三步：</b>
            把新题库换到教师机上 → 点「重新读取题库」→ 点「重新生成内容包」。
            <b className="text-ink">不用再给 60 台学生机重装</b>，学生下次开机自动拿到新的一份。
          </p>
        </div>
      </Card>

      <UpdateSummary diff={summary} onClose={() => setSummary(null)} />

      <ImportDrawer
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onDone={async (diff) => {
          await load();
          if (diff) setSummary(diff);
        }}
      />
    </div>
  );
}

/* ── 导入内容包（5.11）──────────────────────────────────
 * 换题库是低频但高风险的动作：导错一次全班就上不了课。
 * 所以这里坚持"先看一眼，再动手"两步 —— 预检只读不写，老师确认后才替换，
 * 旧题库整份留档在「_备份」里，导错了还能拿回来。
 */
function ImportDrawer({ open, onClose, onDone }: {
  open: boolean;
  onClose: () => void;
  onDone: (diff: ContentDiff | null) => void | Promise<void>;
}) {
  const [path, setPath] = useState("");
  const [pre, setPre] = useState<BankImportPrecheck | null>(null);
  const [res, setRes] = useState<BankImportResult | null>(null);
  const [backups, setBackups] = useState<BankBackup[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    if (!open) return;
    setPath("");
    setPre(null);
    setRes(null);
    setErr(null);
    setConfirming(false);
    teacherApi
      .bankBackups()
      .then((r) => setBackups(r.items ?? []))
      .catch(() => setBackups([]));
  }, [open]);

  const runPre = async (p: string) => {
    setBusy(true);
    setErr(null);
    setPre(null);
    setRes(null);
    setConfirming(false);
    try {
      const d = await teacherApi.bankPrecheck(p);
      setPath(p);
      setPre(d);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "预检没通过，这个包可能不是题库包");
    } finally {
      setBusy(false);
    }
  };

  const pick = async (kind: "zip" | "dir") => {
    if (!isShell()) {
      setErr("只有在教师端程序里才能选文件。");
      return;
    }
    try {
      const p = await invoke<string | null>(
        kind === "zip" ? "pick_content_pkg" : "pick_folder",
        { title: kind === "zip" ? "选择内容包（.zip）" : "选择题库文件夹" },
      );
      if (p) await runPre(p);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "打开选择框失败");
    }
  };

  const doImport = async () => {
    if (!pre) return;
    setBusy(true);
    setErr(null);
    setConfirming(false);
    try {
      const r = await teacherApi.bankImport(path, pre.name);
      setRes(r);
      await onDone(r.content?.diff ?? null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "导入失败，题库可能没换成功");
    } finally {
      setBusy(false);
    }
  };

  const title = res ? "导入完成" : pre ? "确认要换成这一套吗" : "导入内容包";
  const subtitle = res
    ? "学生端下次开机自动同步"
    : pre
      ? "下面是这个包导入后的实际变化"
      : "支持 .zip 或解压好的文件夹";

  const footer = (
    <div className="flex w-full items-center justify-between gap-3">
      <span className="text-[11px] text-ink-faint">
        {busy ? "处理中，别关这个窗口…" : res ? res.name : confirming ? "这一步会替换当前题库" : ""}
      </span>
      <div className="flex items-center gap-2">
        {busy ? null : res ? (
          <Button size="sm" onClick={onClose}>关闭</Button>
        ) : confirming ? (
          <>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>再想想</Button>
            <Button size="sm" variant="danger" onClick={() => void doImport()}>确认替换</Button>
          </>
        ) : pre ? (
          <>
            <Button size="sm" variant="ghost" onClick={onClose}>取消</Button>
            <Button
              size="sm"
              disabled={!pre.can_apply}
              onClick={() => setConfirming(true)}
            >
              确认导入
            </Button>
          </>
        ) : (
          <Button size="sm" variant="ghost" onClick={onClose}>关闭</Button>
        )}
      </div>
    </div>
  );

  return (
    <Drawer open={open} onClose={onClose} title={title} subtitle={subtitle} width={560} footer={footer}>
      <div className="flex flex-col gap-4 px-4 py-3.5">
        {err ? <Alert tone="danger" title="没成功">{err}</Alert> : null}

        {res ? (
          <>
            <div className="rounded-[8px] border border-ok/30 bg-ok-soft px-3 py-2.5">
              <div className="text-[13px] font-semibold text-ok">
                已经换成「{res.name}」
              </div>
              <div className="mt-1 text-[12px] leading-[1.7] text-ink-sub">
                {nf(res.info.questions)} 道题 · {res.info.size_text} ·
                {res.judge.engine === "pkg" ? "评分用包里自带的那份" : "评分用程序内置的"}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <Metric k="题量" v={`${nf(res.info.questions)} 道`} />
              <Metric k="题库位置" v={res.path} small />
            </div>

            {res.backup ? (
              <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5 text-[12px] leading-[1.7] text-ink-sub">
                <b className="text-ink">旧题库还在：</b>
                已经整份挪到 <span className="font-mono text-[11px]">{res.backup}</span>，
                导错了可以从这里拿回来。
              </div>
            ) : null}

            <div className="rounded-[8px] border border-line bg-card px-3 py-2.5 text-[12px] leading-[1.75] text-ink-sub">
              <b className="text-ink">什么时候生效：</b>
              已经在做题的机器本轮仍是旧题；下一节课学生开机自动换成这一份。
              {res.content?.ok
                ? "内容包已经重新生成好了。"
                : res.content?.error
                  ? `内容包没生成成功（${res.content.error}），等下课后点一次「重新生成内容包」。`
                  : ""}
            </div>
          </>
        ) : pre ? (
          <>
            {pre.blocked ? (
              <Alert tone="danger" title="这个包现在不能导入">{pre.blocked}</Alert>
            ) : null}

            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5">
              <div className="flex items-center gap-2">
                <span className="text-[13px] font-semibold text-ink">{pre.name}</span>
                <Badge tone="muted">{pre.kind === "zip" ? "压缩包" : "文件夹"}</Badge>
              </div>
              <div className="mt-1 break-all font-mono text-[11px] text-ink-faint" title={pre.path}>
                {pre.path}
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <Metric k="题量" v={`${nf(pre.questions)} 道`} />
              <Metric k="体积" v={pre.size_text} small />
              <Metric k="文件数" v={nf(pre.files)} />
            </div>

            <div>
              <div className="mb-1.5 text-[11px] text-ink-faint">
                题型分布{pre.current?.questions ? `（现在 ${nf(pre.current.questions)} 道 → 导入后 ${nf(pre.questions)} 道）` : ""}
              </div>
              <div className="flex flex-col gap-1">
                {Object.entries(pre.by_type).map(([k, n]) => {
                  const old = pre.current?.by_type?.[k];
                  const isNew = old === undefined;
                  const same = old === n;
                  return (
                    <div
                      key={k}
                      className="flex items-center justify-between rounded-[6px] bg-card-alt px-2.5 py-1 text-[12px]"
                    >
                      <span className="text-ink-sub">{k}</span>
                      <span className="flex items-center gap-2 tnum">
                        <span className="font-semibold text-ink">{nf(n)}</span>
                        {isNew ? (
                          <span className="text-[11px] text-ok">新增题型</span>
                        ) : same ? null : (
                          <span className="text-[11px] text-warn">原 {nf(old)}</span>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            <div
              className={
                pre.judge.present && pre.judge.ok
                  ? "rounded-[8px] border border-ok/30 bg-ok-soft px-3 py-2.5 text-[12px] leading-[1.7] text-ok"
                  : pre.judge.present
                    ? "rounded-[8px] border border-danger/30 bg-danger-soft px-3 py-2.5 text-[12px] leading-[1.7] text-danger"
                    : "rounded-[8px] border border-line bg-card-alt px-3 py-2.5 text-[12px] leading-[1.7] text-ink-sub"
              }
            >
              {pre.judge.present ? (
                <>
                  <b>包里带评分模块</b>（{pre.judge.files} 个文件
                  {pre.judge.version ? ` · 版本 ${pre.judge.version}` : ""}）·
                  {pre.judge.ok ? " 自检已通过" : " 自检没通过"}
                  <div className="mt-1 text-[11px] opacity-90">
                    {pre.judge.msg}
                  </div>
                </>
              ) : (
                <>包里没有评分模块，导入后仍用程序内置的评分 —— 只换题库、不换算法。</>
              )}
            </div>

            {pre.warnings.length ? (
              <div>
                <div className="mb-1.5 text-[11px] text-ink-faint">和现在这套的区别</div>
                <div className="flex flex-col gap-1">
                  {pre.warnings.map((w, i) => (
                    <div
                      key={i}
                      className="rounded-[6px] border border-warn/25 bg-warn-soft px-2.5 py-1 text-[12px] leading-[1.6] text-warn"
                    >
                      {w}
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            {confirming ? (
              <div className="rounded-[8px] border border-danger/40 bg-danger-soft px-3 py-2.5 text-[12px] leading-[1.75] text-danger">
                <b>替换后，现在这套{pre.current?.name ? `「${pre.current.name}」` : "题库"}会整份挪进「_备份」。</b>
                学生机下次开机自动同步新的；已经在做题的机器本轮仍是旧题。
                确认要换成「{pre.name}」吗？
              </div>
            ) : null}
          </>
        ) : (
          <>
            <p className="text-[12px] leading-[1.75] text-ink-faint">
              内容包里有题库（<span className="font-mono">question.mdb</span> 与素材），
              也可以带上新的评分模块 —— 两者一起换，学生端下次开机自动拿到。
            </p>
            <div className="grid grid-cols-2 gap-2">
              <Button size="sm" disabled={busy} onClick={() => void pick("zip")}>
                选 .zip 包
              </Button>
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => void pick("dir")}>
                选文件夹
              </Button>
            </div>
            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5 text-[12px] leading-[1.7] text-ink-sub">
              选完先给你看这包里有几道题、题型怎么变、评分模块能不能用，
              <b className="text-ink">确认之后才真的替换</b>，现有题库会整份留档。
              .7z / .rar 请先解压。
            </div>
            {backups.length ? (
              <div>
                <div className="mb-1.5 text-[11px] text-ink-faint">之前换下来的旧题库</div>
                <div className="flex flex-col gap-1">
                  {backups.slice(0, 5).map((b) => (
                    <div
                      key={b.path}
                      className="flex items-center justify-between rounded-[6px] bg-card-alt px-2.5 py-1 text-[12px]"
                      title={b.path}
                    >
                      <span className="truncate text-ink-sub">{b.name}</span>
                      <span className="ml-2 shrink-0 text-[11px] text-ink-faint">
                        {b.size_text}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </>
        )}
      </div>
    </Drawer>
  );
}

/* ── 更新总结（生成完成后自动弹出）─────────────────────── */
function UpdateSummary({ diff, onClose }: { diff: ContentDiff | null; onClose: () => void }) {
  const d = diff;
  const nothing =
    !!d && !d.first && !d.added.length && !d.removed.length && !d.changed.length;
  const title = !d ? "" : d.first ? "内容包已生成" : nothing ? "内容没有变化" : "内容包已更新";

  return (
    <Drawer
      open={!!d}
      onClose={onClose}
      title={title}
      subtitle="学生端下次开机会自动拿到这一份"
      width={520}
      footer={
        <div className="flex w-full items-center justify-between gap-3">
          <span className="text-[11px] text-ink-faint">
            {d && d.cost_ms ? `用时 ${(d.cost_ms / 1000).toFixed(2)} 秒` : "—"}
          </span>
          <Button size="sm" onClick={onClose}>
            知道了
          </Button>
        </div>
      }
    >
      {!d ? null : (
        <div className="flex flex-col gap-4 px-4 py-3.5">
          {/* 版本 */}
          <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5">
            <div className="text-[11px] text-ink-faint">内容版本</div>
            <div className="mt-1 flex items-center gap-2 font-mono text-[13px] text-ink">
              {d.old_version && !d.first ? (
                <>
                  <span className="text-ink-faint">{d.old_version.slice(0, 8)}</span>
                  <span className="text-ink-faint">→</span>
                  <span className="font-semibold">{d.new_version.slice(0, 8)}</span>
                </>
              ) : (
                <span className="font-semibold">{d.new_version.slice(0, 8)}</span>
              )}
            </div>
            <div className="mt-1 text-[11px] text-ink-faint">
              {d.first
                ? `首次生成，收录 ${nf(d.files)} 个文件`
                : `内容包 ${mb(d.old_size)} → ${mb(d.new_size)}`}
            </div>
          </div>

          {/* 四个数 */}
          <div className="grid grid-cols-4 gap-2">
            <Tally k="新增" n={d.added.length} tone="ok" />
            <Tally k="修改" n={d.changed.length} tone="warn" />
            <Tally k="删除" n={d.removed.length} tone="danger" />
            <Tally k="未变" n={d.same} tone="muted" />
          </div>

          {nothing ? (
            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5 text-[12px] leading-[1.7] text-ink-sub">
              题库文件没有任何变动，所以内容版本也没变。如果你刚改过题，
              确认一下改的是不是教师机上这一个题库目录。
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              <FileList label="新增" items={d.added} tone="ok" />
              <FileList label="修改" items={d.changed} tone="warn" />
              <FileList label="删除" items={d.removed} tone="danger" />
            </div>
          )}

          <div className="rounded-[8px] border border-line bg-card px-3 py-2.5 text-[12px] leading-[1.75] text-ink-sub">
            <b className="text-ink">什么时候生效：</b>已经在做题的机器本轮仍是旧题，
            下一节课学生开机自动换成这一份。想立刻验证，随便找台学生机重启一次学生端，
            开机画面下面的进度条会走真实的下载进度。
          </div>
        </div>
      )}
    </Drawer>
  );
}

function Tally({ k, n, tone }: { k: string; n: number; tone: "ok" | "warn" | "danger" | "muted" }) {
  const cls = {
    ok: n > 0 ? "border-ok/30 bg-ok-soft text-ok" : "border-line bg-card text-ink-faint",
    warn: n > 0 ? "border-warn/30 bg-warn-soft text-warn" : "border-line bg-card text-ink-faint",
    danger: n > 0 ? "border-danger/30 bg-danger-soft text-danger" : "border-line bg-card text-ink-faint",
    muted: "border-line bg-card text-ink-faint",
  }[tone];
  return (
    <div className={`rounded-[8px] border px-2.5 py-2 text-center ${cls}`}>
      <div className="text-[15px] font-semibold tnum">{nf(n)}</div>
      <div className="mt-0.5 text-[11px]">{k}</div>
    </div>
  );
}

function FileList({ label, items, tone }: {
  label: string;
  items: string[];
  tone: "ok" | "warn" | "danger";
}) {
  if (!items.length) return null;
  const shown = items.slice(0, 8);
  const rest = items.length - shown.length;
  const dot = {
    ok: "bg-ok",
    warn: "bg-warn",
    danger: "bg-danger",
  }[tone];
  return (
    <div>
      <div className="mb-1 flex items-center gap-1.5 text-[11px] text-ink-faint">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${dot}`} />
        {label} {items.length} 个
      </div>
      <div className="flex flex-col gap-1">
        {shown.map((f) => (
          <div key={f} className="truncate rounded-[6px] bg-card-alt px-2 py-1 font-mono text-[11px] text-ink-sub" title={f}>
            {f}
          </div>
        ))}
        {rest > 0 ? (
          <div className="px-2 text-[11px] text-ink-faint">还有 {rest} 个…</div>
        ) : null}
      </div>
    </div>
  );
}

function Metric({ k, v, small, mono }: { k: string; v: string; small?: boolean; mono?: boolean }) {
  return (
    <div className="rounded-[8px] border border-line bg-card px-3 py-2.5">
      <div className="text-[11px] text-ink-faint">{k}</div>
      <div
        className={
          "mt-1 truncate text-ink " +
          (small ? "text-[12px]" : "text-[15px] font-semibold tnum") +
          (mono ? " font-mono" : "")
        }
        title={v}
      >
        {v}
      </div>
    </div>
  );
}
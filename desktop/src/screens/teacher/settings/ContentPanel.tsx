/* 设置页 · 内容与更新（6.4.2 由「题库与判分」改名并扩出程序更新）
 *
 * 一页两段，按"换什么"分，不按技术模块分：
 *   ① 内容（整个上半页）—— 题库本体 / 评分模块 .judge / 内容包导入与重建
 *   ② 程序（最下面 UpdatePanel）—— 内核 / 界面 / 规则，一个 .xkupd 换掉
 *
 * ★ 为什么不把两段拆成两个页签：老师心里只有"换题"和"换软件"两件事，
 *   而"换软件"一学期一两次；同一页、常用在上不常用在下，少一次点击、少一次走错。
 * ★ 内容那段的实现一行没删：5.11 的导入预检、旧库留档、课中锁定都还在这条链上。
 *
 * 6.0 之前这页是三张卡并排：内容分发 / 本机题库 / 判分在哪台机器上做。
 * 问题不在样式，在于它是按"模块"切的，而老师脑子里的顺序是
 * 「换内容 → 让它生效 → 学生拿到」。所以同一套题库的名字和题量在两处重复，
 * 一页五个按钮平铺、看不出该点哪个；反倒"判分在谁那儿算"这种看一次就懂的知识
 * 占了一整张卡，每次进来都要占掉一屏。
 *
 * 现在按动作顺序排：
 *   一条状态条（这一份是什么）+ 三步（换 / 生效 / 发下去）
 *   + 一张小卡（判分在谁那儿算）+ 一个折叠区（题型、路径、端口、手工换库）。
 * 主按钮从五个收到三个 —— 其余不是藏起来，是不跟主流程抢位置。
 *
 * ★ 架构口径没变：判分在每台学生机本机做，开机时从教师机整包取题库与评分，
 *   课上零网络依赖。6.0 新增的是"评分模块也能随包换"，换题不再需要重装学生端。
 */

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import { Alert, Drawer } from "@/components/ui/feedback";
import { ApiError, api } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";
import UpdatePanel from "./UpdatePanel";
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
  const [openDetails, setOpenDetails] = useState(false);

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
      /* 内容服务没起来时状态条显示"—"，不算错误 */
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
      setSummary(r.diff ?? null); // 生成完成即弹「更新总结」
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "生成内容包失败");
    } finally {
      setRebuilding(false);
    }
  };

  const unlock = async () => {
    setErr(null);
    try {
      await teacherApi.contentUnlock();
      setMsg("已解锁：下一台开机的学生机会拿到这一份");
      await load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "解锁失败");
    }
  };

  const loaded = !!bank?.loaded;
  const total = bank?.total ?? 0;
  const stats = bank?.stats;
  const busyAll = busy || rebuilding;
  /** 版本给人看的名字（12-17 17:03）；老内核没有 label 时退回指纹前 8 位 */
  const label = pkg?.label || (pkg?.version ? pkg.version.slice(0, 8) : "—");
  const fp = pkg?.version ? pkg.version.slice(0, 8) : "";

  return (
    <div className="flex flex-col gap-4">
      {err ? <Alert tone="danger" title="操作失败">{err}</Alert> : null}
      {msg ? <Alert tone="ok" title="已更新">{msg}</Alert> : null}

      {/* ── 状态条：这一份是什么 ─────────────────────────── */}
      <Card className="px-5 py-4">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-[16px] font-semibold text-ink">
                {bank?.name || "还没有题库"}
              </h2>
              <Badge tone={loaded ? "ok" : "danger"}>
                {loaded ? `${nf(total)} 题` : "未加载"}
              </Badge>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-ink-faint">
              {/* 版本名用时间：两个 8 位指纹并排，老师根本分不出新旧 */}
              <span title={fp ? `内容指纹 ${fp}\n学生端据此判断要不要重新下载` : ""}>
                内容版{" "}
                <b className="tnum text-[12px] text-ink-sub">{label}</b>
              </span>
              <span className="text-line-strong">·</span>
              <span className="tnum">{pkg ? mb(pkg.size) : "—"}</span>
              <span className="text-line-strong">·</span>
              <span className="tnum">{pkg ? `${nf(pkg.count)} 个文件` : "—"}</span>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <Badge
                tone={pkg?.running ? "ok" : "danger"}
                title={pkg ? `内容服务端口 ${pkg.port}` : "内容服务未启动"}
              >
                {pkg?.running ? "内容服务就绪" : "内容服务未启动"}
              </Badge>
              <Badge tone={pkg?.pinned ? "warn" : "muted"}>
                {pkg?.pinned ? "本堂已锁定" : "未锁定"}
              </Badge>
              <Badge
                tone="muted"
                title={
                  pkg?.judge
                    ? "判分用题库自带的评分模块"
                    : "判分用程序内置的那份"
                }
              >
                {pkg?.judge
                  ? `含评分模块${pkg.judge_version ? ` ${pkg.judge_version}` : ""}`
                  : "内置评分"}
              </Badge>
              {pkg?.enc ? (
                <Badge tone="muted" title="内容包在传输与暂存时已做混淆处理">
                  已加密
                </Badge>
              ) : null}
            </div>
          </div>

          <Button size="sm" variant="ghost" disabled={busyAll} onClick={() => void load()}>
            刷新
          </Button>
        </div>
      </Card>

      {/* ── 三步 ─────────────────────────────────────────── */}
      <Card className="px-5 py-4">
        <div className="mb-3 text-[12px] text-ink-faint">
          换一套内容只要三步，学生端不用重装。
        </div>

        <Step n={1} title="换内容" last={false}
          desc="导入一个内容包：题库本体，可以再带上评分模块。导入前会先给你看题数、题型和评分自检结果。">
          <Button size="sm" variant="primary" disabled={busyAll} onClick={() => setImportOpen(true)}>
            导入内容包…
          </Button>
          <span className="text-[11px] text-ink-faint">
            支持 .zip 或解压好的文件夹
          </span>
        </Step>

        <Step n={2} title="让它生效" last={false}
          desc="导入时已经自动生成过一次。只有你手工替换了题库文件夹，才需要在这里重做。">
          <Button size="sm" variant="secondary" disabled={busyAll} onClick={() => void rebuild()}>
            {rebuilding ? "生成中…" : "重新生成内容包"}
          </Button>
          <span className="text-[11px] text-ink-faint tnum">
            {pkg?.at ? `上次生成 ${hhmm(pkg.at)}` : "还没生成过"}
          </span>
        </Step>

        <Step n={3} title="发给学生" last
          desc="学生端下次开机自动取这一份；本堂已经开机的机器仍用旧题，下课自动解锁。">
          <Button
            size="sm"
            variant="secondary"
            disabled={busyAll || !pkg?.pinned}
            title={pkg?.pinned ? "" : "现在没有锁住的版本，不需要解锁"}
            onClick={() => void unlock()}
          >
            下课解锁版本
          </Button>
          <span className="text-[11px] text-ink-faint">
            {pkg?.pinned
              ? "本堂已锁：新内容只对下一台开机的机器生效"
              : "当前没有锁住的版本，不需要解锁"}
          </span>
        </Step>
      </Card>

      {/* ── 判分在谁那儿算 ───────────────────────────────── */}
      <Card className="px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-[13px] font-semibold">判分在哪台机器上做</h3>
          <Badge tone="ok">学生机本机</Badge>
          <Badge tone="muted">零网络依赖</Badge>
          <span className="flex-1" />
          <span className="text-[11px] text-ink-faint">
            当前用：{pkg?.judge ? `题库自带的评分模块${pkg.judge_version ? ` ${pkg.judge_version}` : ""}` : "程序内置的评分"}
          </span>
        </div>
        <p className="mt-2 text-[12px] leading-[1.7] text-ink-faint">
          每台学生机开机时整包取走题库与评分，点「评分」在本机算分，再把成绩报给教师端。
          全班同时点评分不会排队，一台机器出问题也不会卡住别人。
        </p>
      </Card>

      {/* ── 细节与排障（折叠）───────────────────────────── */}
      <Card className="px-5 py-3.5">
        <button
          type="button"
          className="flex w-full items-center gap-2 text-left"
          onClick={() => setOpenDetails((v) => !v)}
          aria-expanded={openDetails}
        >
          <span className="text-[13px] font-semibold text-ink">细节与排障</span>
          <span className="text-[11px] text-ink-faint">
            题型分布 · 题库位置 · 端口 · 手工换了文件夹怎么办
          </span>
          <span className="flex-1" />
          <span className="text-[11px] text-ink-faint">{openDetails ? "收起" : "展开"}</span>
        </button>

        {openDetails ? (
          <div className="mt-3.5 flex flex-col gap-3.5 border-t border-line pt-3.5">
            {loaded ? (
              <div>
                <div className="mb-1.5 text-[11px] text-ink-faint">题型分布</div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {SUBJECTS.map((s) => {
                    const n = Number(stats?.[s.key] ?? 0);
                    return (
                      <span
                        key={String(s.key)}
                        className={
                          n > 0
                            ? "rounded-full border border-ok/30 bg-ok-soft px-2.5 py-0.5 text-[11px] text-ok tnum"
                            : "rounded-full border border-line-strong px-2.5 py-0.5 text-[11px] text-ink-faint tnum"
                        }
                        title={`${s.label}：${n} 题`}
                      >
                        {s.label} {n}
                      </span>
                    );
                  })}
                </div>
              </div>
            ) : (
              <div className="rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[12px] leading-[1.7] text-warn">
                {bank?.message ||
                  "题库目录里没找到 question.mdb。请检查安装目录下的「题库」文件夹是否完整。"}
              </div>
            )}

            <div>
              <div className="mb-1 text-[11px] text-ink-faint">题库位置</div>
              <div className="break-all rounded-[8px] border border-line bg-card-alt px-3 py-2 font-mono text-[11px] text-ink-sub">
                {bank?.path || "—"}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 text-[12px]">
              <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2">
                <span className="text-ink-faint">内容服务端口</span>
                <span className="ml-2 font-mono text-ink">{pkg?.port || "—"}</span>
              </div>
              <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2">
                <span className="text-ink-faint">读取耗时</span>
                <span className="ml-2 tnum text-ink">{bank ? `${bank.load_ms} ms` : "—"}</span>
              </div>
              <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2">
                <span className="text-ink-faint">内容包生成</span>
                <span className="ml-2 tnum text-ink">{hhmm(pkg?.at ?? 0)}</span>
              </div>
              <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2">
                <span className="text-ink-faint">内容指纹</span>
                <span className="ml-2 font-mono text-[11px] text-ink-sub">{fp || "—"}</span>
              </div>
            </div>

            <div className="rounded-[8px] border border-line bg-card px-3 py-2.5">
              <div className="text-[12px] font-medium text-ink">我是手工把题库文件夹换掉的</div>
              <div className="mt-1 text-[11px] leading-[1.65] text-ink-faint">
                换好文件夹后点这里重新读一遍，再回上面第 2 步生成内容包。
                换下来的旧题库仍在安装目录「题库\_备份」里，随时能拿回来。
              </div>
              <div className="mt-2">
                <Button size="sm" variant="ghost" disabled={busyAll} onClick={() => void reload()}>
                  {busy ? "读取中…" : "重新读取题库"}
                </Button>
              </div>
            </div>
          </div>
        ) : null}
      </Card>

      <UpdateSummary diff={summary} onClose={() => setSummary(null)} />

      {/* ★ 6.4.2：程序更新（内核 / 界面 / 规则）压在这一页最下面 ——
          换题库是天天做的事，换程序一学期一两次，常用在上、不常用在下，也不会误点。 */}
      <UpdatePanel />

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

/* ── 步骤行（左侧编号 + 竖线，最后一步不画线）────────────── */
function Step({ n, title, desc, last, children }: {
  n: number;
  title: string;
  desc: string;
  last?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex gap-3">
      <div className="flex w-6 shrink-0 flex-col items-center">
        <span className="flex h-6 w-6 items-center justify-center rounded-full border border-line-strong bg-card-alt text-[11px] font-semibold text-ink-sub tnum">
          {n}
        </span>
        {last ? null : <span className="mt-1 w-px flex-1 bg-line" />}
      </div>
      <div className={last ? "min-w-0 flex-1" : "min-w-0 flex-1 pb-3.5"}>
        <div className="text-[13px] font-medium leading-6 text-ink">{title}</div>
        <div className="mt-0.5 text-[12px] leading-[1.65] text-ink-faint">{desc}</div>
        <div className="mt-2 flex flex-wrap items-center gap-2">{children}</div>
      </div>
    </div>
  );
}

/* ── 选择卡（选 zip / 选文件夹）────────────────────────
 * 原来这里是两个按钮：左边一个占满半屏的白块、右边一个纯文字，视觉完全失衡。
 * 选文件本来就是个"挑一个入口"的动作，用等宽的虚线卡更合适。
 */
function PickCard({ title, desc, disabled, onClick }: {
  title: string;
  desc: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={
        "flex flex-col items-start gap-0.5 rounded-[10px] border border-dashed border-line-strong "
        + "bg-card-alt px-3.5 py-3 text-left transition-colors duration-[120ms] "
        + "hover:border-brand hover:bg-card disabled:cursor-not-allowed disabled:opacity-60"
      }
    >
      <span className="text-[13px] font-medium text-ink">{title}</span>
      <span className="text-[11px] text-ink-faint">{desc}</span>
    </button>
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
          <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5">
            <div className="text-[11px] text-ink-faint">内容版</div>
            <div className="mt-1 flex items-center gap-2 text-[14px] tnum text-ink">
              {d.old_label && !d.first ? (
                <>
                  <span className="text-ink-faint">{d.old_label}</span>
                  <span className="text-ink-faint">→</span>
                  <span className="font-semibold">{d.new_label || d.new_version.slice(0, 8)}</span>
                </>
              ) : (
                <span className="font-semibold">{d.new_label || d.new_version.slice(0, 8)}</span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-ink-faint">
              <span>
                {d.first
                  ? `首次生成，收录 ${nf(d.files)} 个文件`
                  : `内容包 ${mb(d.old_size)} → ${mb(d.new_size)}`}
              </span>
              <span className="font-mono opacity-70">{d.new_version.slice(0, 8)}</span>
            </div>
          </div>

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

/* ── 导入内容包（6.0）──────────────────────────────────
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
            <Button size="sm" disabled={!pre.can_apply} onClick={() => setConfirming(true)}>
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
              <div className="text-[13px] font-semibold text-ok">已经换成「{res.name}」</div>
              <div className="mt-1 text-[12px] leading-[1.7] text-ink-sub">
                {nf(res.info.questions)} 道题 · {res.info.size_text} ·
                {res.judge.engine === "pkg" ? " 评分用包里自带的那份" : " 评分用程序内置的"}
              </div>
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
                  ? `内容包没生成成功（${res.content.error}），回上一页点一次「重新生成内容包」。`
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
              {pre.current?.name ? (
                <div className="mt-1 text-[11px] text-ink-faint">
                  现在这套：<span className="text-ink-sub">{pre.current.name}</span>
                  {pre.current.label ? `（内容版 ${pre.current.label}）` : ""}
                  {pre.current.questions ? ` · ${nf(pre.current.questions)} 道` : ""}
                </div>
              ) : null}
            </div>

            <div className="grid grid-cols-3 gap-2 text-[12px]">
              <div className="rounded-[8px] border border-line bg-card px-3 py-2.5">
                <div className="text-[11px] text-ink-faint">题量</div>
                <div className="mt-1 text-[15px] font-semibold tnum">{nf(pre.questions)}</div>
              </div>
              <div className="rounded-[8px] border border-line bg-card px-3 py-2.5">
                <div className="text-[11px] text-ink-faint">体积</div>
                <div className="mt-1 text-[12px] text-ink">{pre.size_text}</div>
              </div>
              <div className="rounded-[8px] border border-line bg-card px-3 py-2.5">
                <div className="text-[11px] text-ink-faint">文件数</div>
                <div className="mt-1 text-[15px] font-semibold tnum">{nf(pre.files)}</div>
              </div>
            </div>

            <div>
              <div className="mb-1.5 text-[11px] text-ink-faint">
                题型分布
                {pre.current?.questions
                  ? `（现在 ${nf(pre.current.questions)} 道 → 导入后 ${nf(pre.questions)} 道）`
                  : ""}
              </div>
              <div className="flex flex-col gap-1">
                {Object.entries(pre.by_type).map(([k, n]) => {
                  const old = pre.current?.by_type?.[k];
                  const isNew = old === undefined;
                  const same = old === n;
                  return (
                    <div key={k} className="flex items-center justify-between rounded-[6px] bg-card-alt px-2.5 py-1 text-[12px]">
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
                  <div className="mt-1 text-[11px] opacity-90">{pre.judge.msg}</div>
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
                    <div key={i} className="rounded-[6px] border border-warn/25 bg-warn-soft px-2.5 py-1 text-[12px] leading-[1.6] text-warn">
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
            <div>
              <div className="mb-1.5 text-[11px] text-ink-faint">内容包里装什么</div>
              <div className="flex flex-col gap-1 text-[12px] leading-[1.7] text-ink-sub">
                <div className="flex items-start gap-2">
                  <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-ink-faint" />
                  <span><b className="text-ink">题库本体</b>（question.mdb 与素材）—— 必需</span>
                </div>
                <div className="flex items-start gap-2">
                  <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-ink-faint" />
                  <span><b className="text-ink">评分模块</b>（.judge 目录）—— 可选，带上就把判分算法也换成包里这套</span>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <PickCard
                title="选 .zip 压缩包"
                desc="一次选完，推荐"
                disabled={busy}
                onClick={() => void pick("zip")}
              />
              <PickCard
                title="选解压好的文件夹"
                desc="包已经解开时用这个"
                disabled={busy}
                onClick={() => void pick("dir")}
              />
            </div>

            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5 text-[12px] leading-[1.7] text-ink-sub">
              选完先给你看：这包有几道题、题型怎么变、评分模块能不能用。
              <b className="text-ink">确认之后才真的替换</b>，现有题库整份留档，导错能拿回来。
              .7z / .rar 请先解压。
            </div>
            {backups.length ? (
              <div>
                <div className="mb-1.5 text-[11px] text-ink-faint">之前换下来的旧题库</div>
                <div className="flex flex-col gap-1">
                  {backups.slice(0, 5).map((b) => (
                    <div key={b.path} className="flex items-center justify-between rounded-[6px] bg-card-alt px-2.5 py-1 text-[12px]" title={b.path}>
                      <span className="truncate text-ink-sub">{b.name}</span>
                      <span className="ml-2 shrink-0 text-[11px] text-ink-faint">{b.size_text}</span>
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
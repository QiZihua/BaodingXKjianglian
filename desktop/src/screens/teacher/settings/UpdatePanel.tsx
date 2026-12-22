/* 设置页 · 程序更新（6.4.2；装包成功后弹「更新总结」抽屉）
 *
 * 为什么单独一块、还放在「内容与更新」页的最下面
 * ------------------------------------------------
 * 「换题库」是每天都会做的事；「换程序」一学期可能就一两次 —— 放同一页但压到最下面，
 * 常用的事不用多点一次，不常用的事也不会被误点（这一块按下"安装"就会换掉内核）。
 *
 * ★ 这里**不自己解压、不自己算哈希**：校验与装包全在内核 core/update.py。
 *   界面只是"选路径 → 看一眼预检 → 确认"的三步壳子，和命令行是同一条路径。
 *
 * ★ 装完后不再只丢一行小字：弹一个抽屉，把"这次到底换了什么"摊开给老师看 ——
 *   内核 / 界面 / 规则 / 清理的旧版本逐项列出，附版本对照与重启入口。
 *   理由：换程序一学期一两次，装完那几秒是老师唯一会认真看结果的时候，
 *   一行 msg 看完就忘，出问题时又说不清装了哪一版。
 */

import { useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui/kit";
import { Alert, Drawer } from "@/components/ui/feedback";
import ConfirmDialog from "@/components/ConfirmDialog";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { UpdateApplied, UpdateInspect, UpdateStatus } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";

function mb(n?: number) {
  const v = Number(n || 0);
  return v >= 1048576 ? `${(v / 1048576).toFixed(1)} MB` : `${(v / 1024).toFixed(0)} KB`;
}

export default function UpdatePanel() {
  const [st, setSt] = useState<UpdateStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [path, setPath] = useState("");
  const [pre, setPre] = useState<UpdateInspect | null>(null);
  const [busy, setBusy] = useState<"" | "check" | "apply" | "reset">("");
  const [msg, setMsg] = useState<string | null>(null);
  const [askApply, setAskApply] = useState(false);
  const [askReset, setAskReset] = useState(false);
  /** 装包结果：装完即弹抽屉总结（含装之前的版本，用于对照） */
  const [applied, setApplied] = useState<{ r: UpdateApplied; before: string } | null>(null);

  const load = async () => {
    try {
      setSt(await teacherApi.updateStatus());
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到更新状态");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const pick = async () => {
    setMsg(null);
    setPre(null);
    if (!isShell()) {
      setMsg("浏览器版请把 .xkupd 的完整路径粘贴到下面输入框，再点「校验」。");
      return;
    }
    try {
      const p = await invoke<string | null>("pick_update_pkg", { title: "选择更新包" });
      if (p) {
        setPath(p);
        await inspect(p);
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "选择文件失败");
    }
  };

  const inspect = async (p?: string) => {
    const target = (p ?? path).trim();
    if (!target) {
      setMsg("先选一个 .xkupd 更新包。");
      return;
    }
    // 后缀先在本地挡一道：.zip 是内容包（换题库），不是程序更新包。
    // 内核也会拒（core/update.verify 只认 .xkupd），这里挡是为了不用等一次网络往返。
    const low = target.toLowerCase();
    if (low.endsWith(".zip")) {
      setPre(null);
      setMsg("这是内容包（.zip）——换题库/评分请到上面「内容包导入」；换程序要选 .xkupd。");
      return;
    }
    if (!low.endsWith(".xkupd")) {
      setPre(null);
      setMsg("不是程序更新包：只认 .xkupd（文件名形如 xk-update-6.4.3-all.xkupd）。");
      return;
    }
    setBusy("check");
    setMsg(null);
    try {
      const r = await teacherApi.updateInspect(target);
      setPre(r);
    } catch (e) {
      setPre(null);
      setMsg(e instanceof ApiError ? e.message : "这个包校验不通过");
    } finally {
      setBusy("");
    }
  };

  const apply = async () => {
    setAskApply(false);
    setBusy("apply");
    setMsg(null);
    /* 装之前正在跑的版本 — 抽屉里做「旧 → 新」对照用；apply 后 status 会变，先存下来 */
    const before = st?.running || "";
    try {
      const r = await teacherApi.updateApply(path.trim());
      setApplied({ r, before });
      setPre(null);
      await load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "装包失败");
    } finally {
      setBusy("");
    }
  };

  const reset = async (what: "kernel" | "web" | "all") => {
    setAskReset(false);
    setBusy("reset");
    setMsg(null);
    try {
      const r = await teacherApi.updateReset(what);
      setMsg(r.done.join("；"));
      await load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "回退失败");
    } finally {
      setBusy("");
    }
  };

  const restart = async () => {
    try {
      await invoke("relaunch_app", {});
    } catch (e) {
      setMsg(`自动重启没成功（${e instanceof Error ? e.message : "未知原因"}）：请手动关掉再打开教师端。`);
    }
  };

  const revealUpdateDir = async () => {
    const dir = st?.update_dir || "";
    if (!dir) return;
    try {
      await invoke("reveal_path", { path: dir });
    } catch {
      /* 打不开就靠路径本身 */
    }
  };

  const pending = !!st?.pending;

  return (
    <div className="space-y-2.5">
      {/* ── 版本 ─────────────────────────────────────────── */}
      <Card className="px-5 py-4">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">程序更新</h3>
          <span className="text-[12px] text-ink-faint">
            换内核 / 界面 / 判分规则：一个包一次换完，学生端会自动跟着换
          </span>
          <span className="flex-1" />
          {err ? (
            <Badge tone="danger">读不到</Badge>
          ) : pending ? (
            <Badge tone="warn">待重启生效</Badge>
          ) : st?.external && st.external === st.running ? (
            <Badge tone="ok">已是最新</Badge>
          ) : (
            <Badge tone="ok">安装包自带</Badge>
          )}
        </div>

        {err ? <div className="text-[12px] text-ink-faint">{err}</div> : null}

        <div className="space-y-1.5 text-[13px]">
          <div className="grid grid-cols-[92px_1fr] items-baseline gap-2">
            <span className="text-ink-faint">正在运行</span>
            <span>
              v{st?.running || "—"}
              <span className="ml-2 text-[12px] text-ink-faint">
                （{st?.external && st.external === st.running ? "外置内核" : "安装包自带"}
                {st?.web ? " · 外置界面" : ""}）
              </span>
            </span>
          </div>
          <div className="grid grid-cols-[92px_1fr] items-baseline gap-2">
            <span className="text-ink-faint">已装待用</span>
            <span>
              {st?.external ? `v${st.external}` : "（未装）"}
              {pending ? (
                <span className="ml-2 text-[12px] text-warn">重启后生效</span>
              ) : null}
            </span>
          </div>
          <div className="grid grid-cols-[92px_1fr] items-baseline gap-2">
            <span className="text-ink-faint">安装包自带</span>
            <span className="text-ink-sub">
              v{st?.bundled || "—"}
              <span className="ml-2 text-[12px] text-ink-faint">
                热更坏了就回这一份，不用重装
              </span>
            </span>
          </div>
          <div className="grid grid-cols-[92px_1fr] items-baseline gap-2">
            <span className="text-ink-faint">更新目录</span>
            <span className="flex min-w-0 flex-wrap items-center gap-1.5">
              <span className="break-all text-[12px] text-ink-sub">{st?.update_dir || "—"}</span>
              <Button size="sm" variant="ghost" onClick={() => void revealUpdateDir()}>
                打开
              </Button>
            </span>
          </div>
        </div>

        {pending ? (
          <div className="mt-3 flex items-center gap-2">
            <Button size="sm" variant="primary" onClick={() => void restart()}>
              立即重启生效
            </Button>
            <span className="text-[12px] text-ink-faint">
              上课中先别重启：学生端会在这段时间内断线重连。
            </span>
          </div>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-2.5">
          <Button size="sm" variant="ghost" disabled={busy !== ""} onClick={() => void reset("kernel")}>
            回退到自带内核
          </Button>
          <Button size="sm" variant="ghost" disabled={busy !== ""} onClick={() => void reset("web")}>
            撤掉外置界面
          </Button>
          <span className="text-[12px] text-ink-faint">
            界面白屏 / 新内核起不来时用这两个自救，点完重启一次。
          </span>
        </div>
      </Card>

      {/* ── 选包 → 校验 → 安装 ───────────────────────────── */}
      <Card className="px-5 py-4">
        <div className="mb-3 text-[12px] text-ink-faint">
          三步：选包 → 校验（只看不动）→ 安装。校验不过的包不会被装上。
          <br />
          程序更新包只认 <code className="rounded bg-card-alt px-1 py-0.5">.xkupd</code>
          （形如 xk-update-6.4.3-all.xkupd）；
          <code className="rounded bg-card-alt px-1 py-0.5">.zip</code> 是内容包，换题库请到上面。
        </div>

        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-[72px] shrink-0 text-[13px] text-ink-faint">更新包</span>
            <input
              value={path}
              onChange={(e) => setPath(e.target.value)}
              placeholder=".xkupd 的完整路径（也可以直接选文件）"
              className="min-w-0 flex-1 rounded-[8px] border border-line bg-card px-2.5 py-1.5 text-[12px]"
            />
            <Button size="sm" variant="secondary" onClick={() => void pick()}>
              选择文件…
            </Button>
            <Button size="sm" variant="secondary" loading={busy === "check"} onClick={() => void inspect()}>
              校验
            </Button>
          </div>

          {pre ? (
            <div className="rounded-[8px] border border-ok/30 bg-ok-soft px-3 py-2 text-[12px] leading-[1.8] text-ok">
              <b>{pre.name}</b> · {mb(pre.size)} · v{pre.version}
              {pre.api_version && pre.api_version !== pre.version ? `（接口 ${pre.api_version}）` : ""}
              <br />
              内核 {pre.entries.join(" + ")} · 界面 {pre.web_files} 个文件 · 规则{" "}
              {pre.rules || "不换"} · 最低壳 {pre.min_shell || "不限"}
              <br />
              逐文件哈希已全部核对通过
              {pre.upgrade ? "（★ 这个包比当前运行的版本旧，装下去是降级）" : ""}
            </div>
          ) : null}

          {pre ? (
            <div className="flex items-center gap-2">
              <Button size="sm" variant="primary" disabled={busy !== ""} onClick={() => setAskApply(true)}>
                安装这个包
              </Button>
              <span className="text-[12px] text-ink-faint">
                装完不自动重启：下一节上课前重启一次就生效。
              </span>
            </div>
          ) : null}

          {msg ? (
            <Alert tone="info" action={{ label: "知道了", onClick: () => setMsg(null) }}>
              {msg}
            </Alert>
          ) : null}
        </div>
      </Card>

      {/* ── 发给学生端 ───────────────────────────────────── */}
      <Card className="px-4 py-3">
        <div className="mb-1.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">学生端怎么拿到</h3>
          <span className="text-[12px] text-ink-faint">教师机放一次，全班自己取</span>
        </div>
        <div className="text-[12px] leading-[1.9] text-ink-sub">
          把同一个 <code className="rounded bg-card-alt px-1 py-0.5">.xkupd</code> 放进上面那个
          「更新目录」，就等于发布给学生端 —— 学生端开机或上课期间最多 15 分钟内自己来取，
          取到后标「下次启动生效」，下次开机就是新版本。
          <br />
          学生端<b>不再随包带题库</b>：题库、判分规则、内核、界面全部从教师机取，
          所以「学生端有题可做」本身就说明拉包这条路是通的。
        </div>
      </Card>

      <ApplySummary applied={applied} onClose={() => setApplied(null)} onRestart={() => void restart()} />

      {askApply ? (
        <ConfirmDialog
          title={`装这个更新包（v${pre?.version || ""}）？`}
          body={
            "会把内核 / 界面 / 判分规则换成本包里那一套，并写进更新目录。\n\n" +
            "现在正在跑的这份不会被动；要重启一次才生效，旧版本目录会保留一份可回退。"
          }
          okText="安装"
          cancelText="取消"
          onCancel={() => setAskApply(false)}
          onOk={() => void apply()}
        />
      ) : null}

      {askReset ? (
        <ConfirmDialog
          title="回退到安装包自带的内核？"
          body="会删掉更新目录里的指针，下次启动用安装包自带那份内核与界面。"
          okText="回退"
          cancelText="取消"
          danger
          onCancel={() => setAskReset(false)}
          onOk={() => void reset("all")}
        />
      ) : null}
    </div>
  );
}

/* ── 更新总结（装包成功后自动弹出）───────────────────────
 * 「这次到底换了什么」摊开给老师看：内核 / 界面 / 规则 / 清理的旧版本逐项列出。
 * 一行 msg 看完就忘；换程序一学期一两次，装完这几秒是老师唯一会认真看结果的时候。
 */
function ApplySummary({ applied, onClose, onRestart }: {
  applied: { r: UpdateApplied; before: string } | null;
  onClose: () => void;
  onRestart: () => void;
}) {
  const r = applied?.r;
  const before = applied?.before || "";
  const changed = before && before !== r?.version;
  const entryName = r?.entry === "teacher" ? "教师端" : r?.entry === "student" ? "学生端" : r?.entry || "内核";

  return (
    <Drawer
      open={!!r}
      onClose={onClose}
      title="程序更新完成"
      subtitle="正在跑的这份没动 · 重启一次才换成新的"
      width={520}
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-3">
          <span className="text-[11px] leading-[1.5] text-ink-faint">
            学生端开机或 15 分钟内自动取新版本
          </span>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={onClose}>稍后重启</Button>
            <Button size="sm" variant="primary" onClick={() => { onClose(); onRestart(); }}>
              立即重启生效
            </Button>
          </div>
        </div>
      }
    >
      {!r ? null : (
        <div className="flex flex-col gap-4 px-4 py-3.5">
          {/* 版本对照 */}
          <div className="rounded-[8px] border border-ok/30 bg-ok-soft px-3 py-2.5">
            <div className="text-[11px] text-ok">已装好 · 重启后生效</div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-[14px] tnum text-ink">
              {changed ? (
                <>
                  <span className="text-ink-faint">v{before}</span>
                  <span className="text-ink-faint">→</span>
                  <span className="font-semibold">v{r.version}</span>
                </>
              ) : (
                <span className="font-semibold">v{r.version}</span>
              )}
            </div>
            <div className="mt-1 text-[11px] text-ink-faint">
              安装包自带的 v{r.status?.bundled || "—"} 一直留着，热更坏了能回退，不用重装。
            </div>
          </div>

          {/* 更新项目清单 */}
          <div>
            <div className="mb-1.5 text-[11px] text-ink-faint">这次换掉了什么</div>
            <div className="flex flex-col gap-1.5">
              <UpdateItem tone="ok" label="内核" value={`${entryName} · v${r.version}`} />
              <UpdateItem
                tone={r.web ? "ok" : "muted"}
                label="界面"
                value={r.web ? `${r.web_files} 个文件已更新` : "未更新（沿用内置界面）"}
              />
              <UpdateItem
                tone={r.rules ? "ok" : "muted"}
                label="判分规则"
                value={r.rules || "不换（沿用现有规则）"}
              />
              <UpdateItem
                tone={r.pruned?.length ? "warn" : "muted"}
                label="旧版本"
                value={r.pruned?.length ? `清理 ${r.pruned.join("、")}` : "没有需要清理的旧版本"}
              />
            </div>
          </div>

          {/* 生效说明 */}
          <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2.5 text-[12px] leading-[1.75] text-ink-sub">
            <b className="text-ink">什么时候生效：</b>正在跑的这份不会被动，点「立即重启生效」
            或下次打开教师端时换成新的。上课中先别重启 —— 学生端会在这段时间断线重连。
            <br />
            学生端自动从教师机取新版本：<b className="text-ink">题库、判分规则、内核、界面</b>
            全部跟着换，不用一台台重装。
          </div>
        </div>
      )}
    </Drawer>
  );
}

/* 更新项目单行：左侧状态点 + 标签 + 结果值 */
function UpdateItem({ tone, label, value }: {
  tone: "ok" | "warn" | "muted";
  label: string;
  value: string;
}) {
  const dot = { ok: "bg-ok", warn: "bg-warn", muted: "bg-line-strong" }[tone];
  return (
    <div className="flex items-start gap-2 rounded-[6px] bg-card-alt px-2.5 py-1.5 text-[12px]">
      <span className={`mt-[6px] h-1.5 w-1.5 shrink-0 rounded-full ${dot}`} />
      <span className="w-[64px] shrink-0 text-ink-faint">{label}</span>
      <span className="min-w-0 break-words text-ink-sub">{value}</span>
    </div>
  );
}

/* 设置页（5.2.1 重排为 5 组）
 *
 * 分组依据是「老师要干什么」，不是技术模块：
 *   内容与更新   —— 本机题库状态 / 重新读取题库（最常用，放第一）/ 程序更新（最下面）
 *   网络与连接   —— 端口、本机 IP、收发统计、连不上怎么查
 *   数据与归档   —— 成绩库、导入成绩包、归档与清空
 *   帮助与诊断   —— 使用方法 + 日志路径（出问题时要发给谁）
 *   关于         —— 版本、运行环境、致谢、免责
 *
 * ★ 正文仍由内核 /api/teacher/settings 下发，前端不复制一份文案。
 */

import { useEffect, useState } from "react";
import { Badge, Button, Card, Tabs, TextInput } from "@/components/ui/kit";
import { Alert } from "@/components/ui/feedback";
import ConfirmDialog from "@/components/ConfirmDialog";
import { cn } from "@/lib/cn";
import { POLL, usePolling } from "@/lib/poll";
import { ApiError, post } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";
import type { DiagInfo, TeacherNet, TeacherSettings } from "@/lib/apiTeacher";
import UsagePanel from "./settings/UsagePanel";
import ClassroomPrefPanel from "./settings/ClassroomPrefPanel";
import ContentPanel from "./settings/ContentPanel";
import DataMaintenancePanel from "./settings/DataMaintenancePanel";
import type { PageKey } from "@/screens/TeacherMain";

const TABS = [
  { key: "classroom", label: "课堂偏好" },
  { key: "content", label: "内容与更新" },
  { key: "net", label: "网络与连接" },
  { key: "data", label: "数据与归档" },
  { key: "maintenance", label: "清理与备份" },
  { key: "help", label: "帮助与诊断" },
  { key: "about", label: "关于" },
];

export default function SettingsPage({
  net,
  onGoPage,
}: {
  net: TeacherNet | null;
  /** 「使用方法」卡片里的直达链接：切到对应页面 */
  onGoPage?: (p: PageKey) => void;
}) {
  const [tab, setTab] = useState("classroom");
  const [info, setInfo] = useState<TeacherSettings | null>(null);
  const [err, setErr] = useState<string | null>(null);
  /* ★ 5.10 课堂锁定：上课期间「题库与判分」「清理与备份」置灰。
     理由不是权限，是数据一致 —— 学生端开机整包同步，中途换题会让先开机的
     机器拿旧题、后开机的拿新题，同一堂课两套题两套判分规则。
     每 15 秒问一次内核：上课/下课是另一个页面的动作，这里得跟上。 */
  const [live, setLive] = useState<{ on: boolean; klass: string } | null>(null);

  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const r = await teacherApi.sessionState();
        if (!stop) setLive({ on: !!r.on, klass: r.klass || "" });
      } catch {
        /* 读不到就按"没上课"处理：宁可让老师能改，也不要无故锁死界面 */
        if (!stop) setLive(null);
      }
      if (!stop) window.setTimeout(tick, 15000);
    };
    tick();
    return () => {
      stop = true;
    };
  }, []);

  const locked = !!live?.on;

  /* 正停在被锁的那一页时上课了 → 退回到课堂偏好，不留一个已经进不去的页面 */
  useEffect(() => {
    if (locked && (tab === "content" || tab === "maintenance")) setTab("classroom");
  }, [locked, tab]);

  useEffect(() => {
    (async () => {
      try {
        setInfo(await teacherApi.settings());
        setErr(null);
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "读不到设置");
      }
    })();
  }, []);

  if (!info) {
    return (
      <div className="py-16 text-center text-[13px] text-ink-faint">{err ?? "正在读取设置…"}</div>
    );
  }

  const tabs = TABS.map((t) =>
    locked && (t.key === "content" || t.key === "maintenance")
      ? { ...t, disabled: true, hint: "本堂已锁定：下课后可修改题库与数据源" }
      : t,
  );

  return (
    <div className="flex h-full flex-col">
      {locked ? (
        <div className="mb-3 flex shrink-0 items-center gap-2 rounded-[10px] border border-warn/35 bg-warn-soft px-3 py-2 text-[12px] text-warn">
          <span className="shrink-0 font-semibold">本堂已锁定</span>
          <span className="min-w-0 truncate">
            题库与数据源修改下课后开放 —— 课中换题会让不同机器拿到不同的题。
          </span>
        </div>
      ) : null}

      <Tabs tabs={tabs} active={tab} onChange={setTab} className="mb-4 shrink-0" />

      <div className="min-h-0 flex-1 overflow-y-auto pb-4">
        {tab === "classroom" ? <ClassroomPrefPanel /> : null}
        {tab === "content" ? <ContentPanel /> : null}
        {tab === "net" ? <NetPanel info={info} net={net} /> : null}
        {tab === "data" ? <DataPanel info={info} /> : null}
        {tab === "maintenance" ? <DataMaintenancePanel /> : null}
        {tab === "help" ? (
          <HelpPanel info={info} onGoPage={onGoPage} onGoNet={() => setTab("net")} />
        ) : null}
        {tab === "about" ? <AboutPanel info={info} /> : null}
      </div>
    </div>
  );
}

/* kv 行：左 92px 标签 + 右值（网络/数据/帮助/关于 共用，与原型一致） */
function KV({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[92px_1fr] items-baseline gap-2 text-[13px]">
      <span className="text-ink-faint">{k}</span>
      <span className="min-w-0">{children}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ 网络与连接 */
/* 版式与原型一致：一张「连接」卡 + kv 行 + 一条排查提示。
   端口是只读的（由启动参数决定），不再放输入框假装能改。 */
function NetPanel({ info, net }: { info: TeacherSettings; net: TeacherNet | null }) {
  const ips = net?.ips ?? [];
  const used = net?.port ?? 19100;
  /* ★ 5.10：学生端开机要整包拉题库，走独立的内容服务（19101 起顺延）。
     这行以前写的是"不需要额外端口"—— 5.10 之后是错的，老师排障会漏掉它，
     所以这里读真实端口，读不到就退回"19101 起"的说法。 */
  const [content, setContent] = useState<{ port: number; running: boolean } | null>(null);

  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const r = await teacherApi.contentState();
        if (!stop) setContent({ port: r.pkg?.port ?? 0, running: !!r.pkg?.running });
      } catch {
        if (!stop) setContent(null);
      }
      if (!stop) window.setTimeout(tick, 15000);
    };
    tick();
    return () => {
      stop = true;
    };
  }, []);

  const contentPort = content?.port || 19101;

  return (
    <div className="space-y-2.5">
      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">连接</h3>
          <span className="text-[12px] text-ink-faint">学生机要连的就是这些地址</span>
          <span className="flex-1" />
          {net?.error ? <Badge tone="danger">服务异常</Badge> : <Badge tone="ok">监听中</Badge>}
        </div>

        <div className="space-y-1.5">
          <KV k="服务端口">
            <code className="rounded bg-card-alt px-1.5 py-0.5 text-[12px]">{used}</code>
            <span className="ml-2 text-[12px] text-ink-faint">
              一般不用改。这个号被别的软件占了，教师端会起不来并提示端口被占用，
              关掉冲突的软件再启动。
            </span>
          </KV>
          <KV k="题库分发">
            <code className="rounded bg-card-alt px-1.5 py-0.5 text-[12px]">{contentPort}</code>
            <span className="ml-2 text-[12px] text-ink-faint">
              {content?.running === false
                ? "内容服务没启动，学生端开机会一直等 —— 到「题库与判分」刷新一次"
                : "学生端每次开机从这里整包取题库；这个号被占会自动往后找（最多到 19110）"}
            </span>
          </KV>
          <KV k="本机 IP">
            {ips.length === 0 ? (
              <span className="text-[12px] text-ink-faint">
                没有检测到局域网 IP。可能是没接网线或没连 Wi-Fi。
              </span>
            ) : (
              <span className="flex flex-wrap items-center gap-1.5">
                {ips.map((ip) => (
                  <code key={ip} className="rounded-[8px] bg-card-alt px-2 py-0.5 text-[12px]">
                    {ip}
                  </code>
                ))}
                <span className="text-[12px] text-ink-faint">
                  （连不上时让学生填这个 IP）
                </span>
              </span>
            )}
          </KV>
          <KV k="收发统计">
            <span className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-sub">
              <span>
                收到成绩 <b className="tnum">{net?.stats?.reports ?? 0}</b>
              </span>
              <span>
                轮询 <b className="tnum">{net?.stats?.polls ?? 0}</b>
              </span>
              <span>
                求助 <b className="tnum">{net?.stats?.helps ?? 0}</b>
              </span>
              <span>
                广播发现 <b className="tnum">{net?.stats?.discover ?? 0}</b>
              </span>
            </span>
          </KV>
          <KV k="归档目录">
            <span className="break-all text-[12px] text-ink-sub">
              {info.archiveDir || "（未设置）"}
            </span>
          </KV>
        </div>

        {(net?.stats?.discover ?? 0) === 0 ? (
          <div className="mt-2.5 rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[12px] leading-[1.7] text-warn">
            还没有学生机的广播探测到达。<b>学生机连不上时：</b>先确认与教师机同网段，
            再查教师机防火墙是否放行 {used} 和 {contentPort} 两个端口。
          </div>
        ) : (
          <div className="mt-2.5 rounded-[8px] border border-brand/25 bg-brand-soft px-3 py-2 text-[12px] leading-[1.7] text-brand-dark">
            学生机连不上时：先确认与教师机同网段，再查教师机防火墙是否放行 {used} 和 {contentPort} 两个端口。
          </div>
        )}
      </Card>

      <DiagCard />
    </div>
  );
}

/* ------------------------------------------------------------------ 运行诊断 */
/*
 * 2026-12-10 恶性故障（全班突然不能评分、结束下发失败、下课失败）之后加的。
 * 现场最缺的不是日志，而是「一眼看出哪条链路死了」：以前只有结果，没有原因。
 * 这里把三条链路摊开：
 *   · 成绩库：写事务有没有被占住（写锁泄漏 = 全班写不进去）
 *   · 学生端连接：19100 在听吗（不在听 = 学生成绩上报收不到）
 *   ★ 5.4.0：判分已回到学生机本机，教师端没有判分队列与内容服务，
 *     这两条从诊断里去掉 —— 它们不会再是故障源。
 * 一旦哪条不对，直接点「重启内核」，不用去任务管理器杀进程。
 */
function DiagCard() {
  const [d, setD] = useState<DiagInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const load = async () => {
    try {
      const r = await teacherApi.diag();
      setD(r);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到运行诊断");
    }
  };

  /* 10 秒一轮，故障时能自己变红 */
  usePolling(load, POLL.config);

  const dbLocked = !!(d?.db?.details ?? []).some((x) => x.write_txn_open);
  const recovered = (d?.db?.details ?? []).reduce((n, x) => n + (x.txn_recoveries || 0), 0);

  const restart = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const ok = await invoke<boolean>("restart_core");
      setMsg(ok === false
        ? "内核当前没有在运行，正在重新拉起（约 5 秒）"
        : "已请求重启内核，约 5 秒后自动恢复");
      setTimeout(() => void load(), 6000);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "重启请求失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="px-4 py-3">
      <div className="mb-2.5 flex items-center gap-2">
        <h3 className="text-[13px] font-semibold">运行诊断</h3>
        <span className="text-[12px] text-ink-faint">出问题先看这里</span>
        <span className="flex-1" />
        {err ? (
          <Badge tone="danger">读不到</Badge>
        ) : dbLocked ? (
          <Badge tone="danger">成绩库被锁</Badge>
        ) : !(d?.net?.running) ? (
          <Badge tone="danger">学生端连不上</Badge>
        ) : (
          <Badge tone="ok">正常</Badge>
        )}
      </div>

      {err ? (
        <div className="text-[12px] text-ink-faint">{err}</div>
      ) : (
        <div className="space-y-1.5">
          <KV k="成绩库">
            {dbLocked ? (
              <span className="text-danger">写事务卡住 —— 学生成绩写不进来，评分/下发都会失败</span>
            ) : (
              <span className="text-ink-sub">
                写入正常{recovered > 0 ? `（已自动修复 ${recovered} 次写事务泄漏）` : ""}
              </span>
            )}
          </KV>
          <KV k="判分方式">
            <span className="text-ink-sub">
              学生机本机判分（每台自己算分，只有成绩报上来）
            </span>
          </KV>
          <KV k="学生端连接">
            <span className="text-ink-sub">
              {d?.net?.running ? `监听中 · ${d?.net?.port ?? 19100}` : "未启动"}
              {d?.net?.error ? ` · ${d.net.error}` : ""}
            </span>
          </KV>
        </div>
      )}

      <div className="mt-3 flex items-center gap-2">
        <Button variant="ghost" onClick={() => void load()}>
          刷新
        </Button>
        <Button variant="primary" disabled={busy} onClick={() => void restart()}>
          {busy ? "正在重启…" : "重启内核"}
        </Button>
        <span className="text-[12px] leading-[1.6] text-ink-faint">
          卡住时先点「重启内核」：不用关软件，学生端会自动重连。
        </span>
      </div>
      {msg ? <div className="mt-2 text-[12px] text-brand-dark">{msg}</div> : null}
    </Card>
  );
}

/* ------------------------------------------------------------------ 数据与归档 */
/* 版式与原型一致：一张 kv 卡（归档目录/归档记录）+ 一张导入卡。 */
function DataPanel({ info }: { info: TeacherSettings }) {
  const [path, setPath] = useState("");
  const [mode, setMode] = useState<"merge" | "replace">("merge");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmReplace, setConfirmReplace] = useState(false);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [archiveLabel, setArchiveLabel] = useState("");
  const [archiveMsg, setArchiveMsg] = useState<string | null>(null);
  const [pickHint, setPickHint] = useState(false);
  const [archives, setArchives] = useState<{
    count: number;
    lastTs: number;
    totalReports: number;
  } | null>(null);

  const loadArchives = async () => {
    try {
      const r = await teacherApi.archives();
      setArchives(r.items?.[0] ?? null);
    } catch {
      /* 读不到不影响导入 */
    }
  };

  useEffect(() => {
    void loadArchives();
  }, []);

  const doArchive = async () => {
    setArchiveOpen(false);
    setBusy(true);
    setErr(null);
    try {
      const r = await teacherApi.archive(archiveLabel.trim());
      setArchiveMsg(r.message || `已归档并清空当前库：${r.path}`);
      setArchiveLabel("");
      void loadArchives();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "归档失败");
    } finally {
      setBusy(false);
    }
  };

  const doImport = async (confirmed = false) => {
    if (!path.trim()) {
      setErr("先选一个成绩包文件（.json）。");
      return;
    }
    if (mode === "replace" && !confirmed) {
      setConfirmReplace(true);
      return;
    }
    setConfirmReplace(false);
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const r = await teacherApi.importRecords(path.trim(), mode);
      setMsg(r.message || "导入完成");
      void loadArchives();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "导入失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2.5">
      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">成绩与归档</h3>
          <span className="text-[12px] text-ink-faint">换机、清库前先看这里</span>
        </div>
        <div className="space-y-1.5">
          <KV k="归档目录">
            <span className="break-all text-[12px] text-ink-sub">
              {info.archiveDir || "（未设置）"}
            </span>
          </KV>
          <KV k="归档记录">
            {archives ? (
              <span className="text-[12px] text-ink-sub">
                归档过 <b className="tnum">{archives.count}</b> 次 · 累计{" "}
                <b className="tnum">{archives.totalReports}</b> 条成绩 · 最近一次{" "}
                {archives.lastTs
                  ? new Date(archives.lastTs * 1000).toLocaleString("zh-CN")
                  : "—"}
              </span>
            ) : (
              <span className="text-[12px] text-ink-faint">读取中…</span>
            )}
          </KV>
          <KV k="一键归档">
            <span className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="danger"
                disabled={busy}
                onClick={() => setArchiveOpen(true)}
              >
                归档并清空当前库
              </Button>
              <span className="text-[12px] text-ink-faint">
                会先打包存档再清空；操作前会再确认一次
              </span>
            </span>
          </KV>
        </div>
        {archiveMsg ? (
          <Alert
            tone="ok"
            className="mt-2"
            action={{ label: "关闭", onClick: () => setArchiveMsg(null) }}
          >
            {archiveMsg}
          </Alert>
        ) : null}
      </Card>

      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">导入成绩包</h3>
          <span className="text-[12px] text-ink-faint">
            教师机之间换机器、把归档导回来时用（.json）
          </span>
        </div>

        <div className="space-y-2.5">
          <div className="flex items-center gap-2">
            <span className="w-[92px] shrink-0 text-[13px] text-ink-faint">成绩包</span>
            <TextInput
              value={path}
              onChange={setPath}
              placeholder="选一个 .json 成绩包"
              className="flex-1"
              ariaLabel="成绩包路径"
              title="成绩包路径"
            />
            <Button
              size="sm"
              variant="secondary"
              onClick={async () => {
                if (isShell()) {
                  const p = await invoke<string | null>("pick_file", { title: "选择成绩包" });
                  if (p) setPath(p);
                } else {
                  setPickHint(true);
                }
              }}
            >
              选择文件
            </Button>
          </div>

          <div className="flex items-center gap-2">
            <span className="w-[92px] shrink-0 text-[13px] text-ink-faint">导入方式</span>
            <span className="flex gap-1.5">
              {[
                { v: "merge" as const, l: "追加（保留现有记录）" },
                { v: "replace" as const, l: "覆盖（先清空当前库）" },
              ].map((m) => (
                <button type="button"
                  key={m.v}
                  onClick={() => setMode(m.v)}
                  className={cn(
                    "rounded-[8px] border px-2.5 py-1 text-[12px]",
                    mode === m.v
                      ? "border-brand bg-brand-soft font-medium text-brand-dark"
                      : "border-line bg-card text-ink-sub hover:bg-card-alt",
                  )}
                >
                  {m.l}
                </button>
              ))}
            </span>
          </div>

          {pickHint ? (
            <Alert tone="info" action={{ label: "知道了", onClick: () => setPickHint(false) }}>
              浏览器版请把成绩包完整路径粘贴到上面的「成绩包」输入框，再点「导入」。
            </Alert>
          ) : null}

          {msg ? (
            <div className="rounded-[8px] border border-ok/25 bg-ok-soft px-3 py-2 text-[12px] text-ok">
              {msg}
            </div>
          ) : null}
          {err ? (
            <div className="rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[12px] text-danger">
              {err}
            </div>
          ) : null}

          <Button size="sm" variant="primary" loading={busy} onClick={() => void doImport()}>
            导入
          </Button>
        </div>
      </Card>

      {confirmReplace ? (
        <ConfirmDialog
          title="覆盖导入并清空现有成绩？"
          body={
            "覆盖模式会先清空当前库再导入成绩包。\n\n" +
            "当前的成绩、在线记录、呼叫记录都会没，且不可撤销。"
          }
          okText="覆盖导入并清空现有成绩"
          cancelText="改用追加导入"
          danger
          onCancel={() => setConfirmReplace(false)}
          onOk={() => void doImport(true)}
        />
      ) : null}

      {archiveOpen ? (
        <ConfirmDialog
          title="归档并清空当前库？"
          body="把当前成绩、在线记录与呼叫记录打包存进归档目录，然后清空当前库。归档文件仍可在归档区查看，但不再进入统计。"
          okText="归档并清空当前库"
          cancelText="取消"
          danger
          onCancel={() => setArchiveOpen(false)}
          onOk={() => void doArchive()}
        >
          <div className="mt-3 flex items-center gap-2">
            <span className="w-[72px] shrink-0 text-[12px] text-ink-sub">归档名称</span>
            <TextInput value={archiveLabel} onChange={setArchiveLabel} placeholder="可留空" ariaLabel="归档名称（可选）" title="归档名称（可选）" />
          </div>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}

/* ---------------------------------------------------------------- 导出运行日志
 *
 * 老师遇到问题时，最麻烦的一步是「日志在哪」。旧版这里只写一行
 * `%TEMP%\xk-shell.log`，让对方自己去翻临时目录 —— 实际没人翻得动。
 * 现在一键打包：环境 + 状态 + 两份日志 → zip → 定位到文件。
 * 包里不含名单、成绩与作答文件；但日志里可能出现个别学生姓名（排查必需）。
 */
const fmtKb = (n?: number) => {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1048576) return `${(v / 1024).toFixed(0)} KB`;
  return `${(v / 1048576).toFixed(1)} MB`;
};

function DiagExportCard({ contact }: { contact: string }) {
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<{ path: string; name: string; size: number } | null>(null);
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);

  const run = async () => {
    if (busy) return;
    setErr("");
    let dir = "";
    if (isShell()) {
      try {
        dir = (await invoke<string | null>("pick_folder", {
          title: "选择日志存放位置",
        })) || "";
      } catch {
        dir = "";
      }
    }
    if (!dir) return;
    setBusy(true);
    try {
      const r = await post<{ path: string; name: string; size: number }>(
        "/api/diag/export", { dir });
      setOut(r);
    } catch (e) {
      setErr((e as Error).message || "导出失败，换个位置再试");
    } finally {
      setBusy(false);
    }
  };

  const reveal = async () => {
    if (!out) return;
    try {
      await invoke("reveal_path", { path: out.path });
    } catch {
      /* 打不开就靠路径本身 */
    }
  };

  const copyMail = async () => {
    try {
      await navigator.clipboard.writeText(contact);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* 复制失败不影响看 */
    }
  };

  return (
    <Card className="border-dashed px-4 py-3">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold">导出运行日志</div>
          <div className="mt-1 text-[12px] leading-relaxed text-ink-sub">
            把这台机器的运行环境、当前状态和日志打成一个压缩包。
            换个学校、换台机器出问题时，导出来发给我，比描述半天快。
          </div>
          <div className="mt-1 text-[12px] text-ink-faint">
            不含名单、成绩与学生作答文件；日志里可能出现个别学生姓名。
          </div>
        </div>
        <Button size="sm" variant="primary" disabled={busy} onClick={() => void run()}>
          {busy ? "正在打包…" : "导出"}
        </Button>
      </div>

      {err ? (
        <div className="mt-2 rounded-[8px] bg-danger-soft px-3 py-2 text-[12px] text-danger">
          {err}
        </div>
      ) : null}

      {out ? (
        <div className="mt-3 rounded-[8px] border border-ok/30 bg-ok-soft px-3 py-2.5">
          <div className="text-[12px] font-medium text-ok">
            已导出 · {out.name} · {fmtKb(out.size)}
          </div>
          <div className="mt-1 break-all text-[12px] text-ink-sub">{out.path}</div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <Button size="sm" variant="secondary" onClick={() => void reveal()}>
              打开所在文件夹
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void copyMail()}>
              {copied ? "已复制" : "复制邮箱地址"}
            </Button>
          </div>
          <div className="mt-2 text-[12px] text-ink-sub">
            把这个 zip 发给我：<span className="font-medium text-ink">{contact}</span>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

/* ------------------------------------------------------------------ 帮助与诊断 */
function HelpPanel({
  info,
  onGoPage,
  onGoNet,
}: {
  info: TeacherSettings;
  onGoPage?: (p: PageKey) => void;
  onGoNet: () => void;
}) {
  return (
    <div className="space-y-2.5">
      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">出问题时先看这里</h3>
          <span className="text-[12px] text-ink-faint">三件事能定位绝大多数故障</span>
        </div>
        <div className="space-y-1.5">
          <KV k="运行日志">
            <span className="text-[12px] text-ink-sub">
              壳与内核的启动、报错都记在临时目录的 xk-shell.log 里。
              不用自己去翻 —— 用下面的「导出运行日志」一键打包。
            </span>
          </KV>
          <KV k="判分异常">
            <span className="text-[12px] text-ink-sub">
              判分在每台学生机本机完成。学生报「判分失败」时，先在那台机器上看
              「设置 → 题库与判分」题库是否加载，再检查 Office 是否已保存关闭文档。
            </span>
          </KV>
          <KV k="学生连不上">
            <span className="text-[12px] text-ink-sub">
              先看本机 IP 与收发统计，再查防火墙是否放行成绩端口与学生端取题库的内容端口。
              <button type="button" className="ml-1 text-brand-dark underline" onClick={onGoNet}>
                去网络设置
              </button>
            </span>
          </KV>
        </div>
      </Card>

      <DiagExportCard contact={info.contact} />

      <UsagePanel text={info.usage} onGoPage={onGoPage} onGoNet={onGoNet} />
    </div>
  );
}

/* ------------------------------------------------------------------ 关于 */
function AboutPanel({ info }: { info: TeacherSettings }) {
  const [open, setOpen] = useState<"thanks" | "disclaimer" | "features" | null>(null);
  return (
    <div className="space-y-2.5">
      <Card className="px-4 py-3">
        <div className="mb-2.5 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">版本信息</h3>
          <span className="text-[12px] text-ink-faint">换机排查时先核对这里</span>
        </div>
        <div className="space-y-1.5">
          <KV k="教师端">
            <span className="text-[13px]">
              {info.app ?? "信考讲练教师端"}　v{info.version ?? "—"}
            </span>
          </KV>
          <KV k="配套学生端">
            <span className="text-[13px]">{info.student ?? "—"}</span>
          </KV>
          <KV k="运行环境">
            <span className="text-[13px]">{info.office ?? "—"}</span>
          </KV>
        </div>

        {info.features ? (
          <div className="mt-2.5 border-t border-line pt-2">
            <button type="button"
              className="text-[12px] text-brand-dark"
              onClick={() => setOpen(open === "features" ? null : "features")}
            >
              {open === "features" ? "▾" : "▸"} 功能说明
            </button>
            {open === "features" ? (
              <pre className="mt-1.5 whitespace-pre-wrap break-words font-sans text-[12px] leading-[1.7]">
                {info.features}
              </pre>
            ) : null}
          </div>
        ) : null}
      </Card>

      <Card className="px-4 py-3">
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => setOpen(open === "thanks" ? null : "thanks")}
          >
            致谢
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => setOpen(open === "disclaimer" ? null : "disclaimer")}
          >
            免责声明
          </Button>
        </div>
        {open === "thanks" || open === "disclaimer" ? (
          <pre className="mt-2.5 whitespace-pre-wrap break-words border-t border-line pt-2.5 font-sans text-[13px] leading-[1.75]">
            {(open === "thanks" ? info.thanks : info.disclaimer) ?? ""}
          </pre>
        ) : null}
      </Card>
    </div>
  );
}

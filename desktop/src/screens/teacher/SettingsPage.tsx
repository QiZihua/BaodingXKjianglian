/* 设置页（5.2.1 重排为 5 组）
 *
 * 分组依据是「老师要干什么」，不是技术模块：
 *   题库与判分   —— 换题库 / 改评分规则 / 开判分题型（最常用，放第一）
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
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";
import type { TeacherNet, TeacherSettings } from "@/lib/apiTeacher";
import UsagePanel from "./settings/UsagePanel";
import ContentPanel from "./settings/ContentPanel";
import type { PageKey } from "@/screens/TeacherMain";

const TABS = [
  { key: "content", label: "题库与判分" },
  { key: "net", label: "网络与连接" },
  { key: "data", label: "数据与归档" },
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
  const [tab, setTab] = useState("content");
  const [info, setInfo] = useState<TeacherSettings | null>(null);
  const [err, setErr] = useState<string | null>(null);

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

  return (
    <div className="flex h-full flex-col">
      <Tabs tabs={TABS} active={tab} onChange={setTab} className="mb-4 shrink-0" />

      <div className="min-h-0 flex-1 overflow-y-auto pb-4">
        {tab === "content" ? <ContentPanel /> : null}
        {tab === "net" ? <NetPanel info={info} net={net} /> : null}
        {tab === "data" ? <DataPanel info={info} /> : null}
        {tab === "help" ? (
          <HelpPanel info={info} onGoPage={onGoPage} onGoNet={() => setTab("net")} />
        ) : null}
        {tab === "about" ? <AboutPanel info={info} /> : null}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 网络与连接 */
function NetPanel({ info, net }: { info: TeacherSettings; net: TeacherNet | null }) {
  const port = String(net?.port ?? 19100);
  const ips = net?.ips ?? [];
  const used = net?.port;

  return (
    <div className="space-y-3">
      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">连接</div>

        <div className="space-y-3">
          <div className="flex items-center gap-3">
            <span className="w-[92px] shrink-0 text-[13px]">服务端口</span>
            <TextInput value={port} onChange={() => {}} className="w-[110px]" disabled />
            <Button
              size="sm"
              variant="secondary"
              disabled
              title="端口由教师端启动参数决定，不能在界面里在线修改"
            >
              端口由启动参数决定
            </Button>
            {used !== undefined && Number(port) !== used ? (
              <Badge tone="warn">当前在用 {used}</Badge>
            ) : null}
          </div>

          <Alert tone="info" title="如何修改监听端口">
            当前端口由启动参数 <code>--teacher-port</code> 或环境变量{" "}
            <code>XK_TEACHER_PORT</code> 决定，改完需重启教师端服务；这里只用于查看与核对。
            学生端也要填同一个端口才能上报成绩。
          </Alert>

          <div className="border-t border-line pt-3">
            <div className="mb-1.5 text-[13px]">本机 IP</div>
            <div className="text-[12px] text-ink-sub">
              学生机要连的就是这些地址（连不上时让学生填教师端的这个 IP）。
            </div>
            <div className="mt-2 space-y-1">
              {ips.length === 0 ? (
                <div className="text-[12px] text-ink-faint">
                  没有检测到局域网 IP。可能是没接网线或没连 Wi-Fi。
                </div>
              ) : (
                ips.map((ip) => (
                  <div key={ip} className="flex items-center gap-2">
                    <code className="rounded-[8px] bg-card-alt px-2 py-0.5 text-[12px]">{ip}</code>
                    <span className="text-[11px] text-ink-faint">
                      {ip.startsWith("192.168.") || ip.startsWith("10.") ? "局域网地址" : "其他"}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="border-t border-line pt-3">
            <div className="mb-1.5 text-[13px]">收发统计</div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-sub">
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
              {net?.error ? <span className="text-danger">服务异常：{net.error}</span> : null}
            </div>
            {(net?.stats?.discover ?? 0) === 0 ? (
              <div className="mt-2 rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[12px] text-warn">
                还没有学生机的广播探测到达。★ 学生机连不上教师端时，先查防火墙与网段是否一致。
              </div>
            ) : null}
          </div>

          <div className="border-t border-line pt-3">
            <div className="mb-1 text-[13px]">内容服务</div>
            <div className="text-[12px] text-ink-sub">
              学生端从这里拉题面与上传作答快照。防火墙要和 19100 一起放行：
              <code className="ml-1 rounded bg-card-alt px-1.5 py-0.5">19101</code>
            </div>
          </div>

          <div className="border-t border-line pt-3">
            <div className="mb-1 text-[13px]">归档目录</div>
            <div className="text-[12px] text-ink-sub break-all">{info.archiveDir || "（未设置）"}</div>
          </div>
        </div>
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------------ 数据与归档 */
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
    <div className="space-y-3">
      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">导入成绩包</div>
        <div className="text-[12px] text-ink-sub">教师机之间换机器、把归档导回来时用。</div>

        <div className="mt-3 space-y-3">
          <div className="flex items-center gap-3">
            <span className="w-[92px] shrink-0 text-[13px]">成绩包</span>
            <TextInput
              value={path}
              onChange={setPath}
              placeholder="选一个 .json 成绩包"
              className="flex-1"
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

          <div className="flex items-center gap-3">
            <span className="w-[92px] shrink-0 text-[13px]">导入方式</span>
            <span className="flex gap-1.5">
              {[
                { v: "merge" as const, l: "追加（保留现有记录）" },
                { v: "replace" as const, l: "覆盖（先清空当前库）" },
              ].map((m) => (
                <button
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

      <Card className="px-4 py-3">
        <div className="mb-2 text-[13px] font-semibold">归档</div>
        {archives ? (
          <div className="space-y-1 text-[12px] text-ink-sub">
            <div>
              归档过 <b className="tnum">{archives.count}</b> 次
            </div>
            <div>
              累计归档 <b className="tnum">{archives.totalReports}</b> 条成绩
            </div>
            <div>
              最近一次：
              {archives.lastTs ? new Date(archives.lastTs * 1000).toLocaleString("zh-CN") : "—"}
            </div>
          </div>
        ) : (
          <div className="text-[12px] text-ink-faint">读取中…</div>
        )}
        <div className="mt-2 break-all text-[12px] text-ink-faint">
          目录：{info.archiveDir || "（未设置）"}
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
        <div className="mt-3 flex items-center gap-2">
          <Button size="sm" variant="danger" disabled={busy} onClick={() => setArchiveOpen(true)}>
            归档并清空当前库
          </Button>
          <span className="text-[12px] text-ink-faint">
            会先打包存档再清空；操作前会再确认一次
          </span>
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
            <TextInput value={archiveLabel} onChange={setArchiveLabel} placeholder="可留空" />
          </div>
        </ConfirmDialog>
      ) : null}
    </div>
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
    <div className="space-y-3">
      <Card className="px-4 py-3">
        <div className="mb-2 text-[13px] font-semibold">出问题时先看这里</div>
        <div className="space-y-1.5 text-[12px]">
          <div className="grid grid-cols-[92px_1fr] gap-2">
            <span className="text-ink-faint">运行日志</span>
            <code className="break-all text-[11.5px]">%TEMP%\xk-shell.log</code>
          </div>
          <div className="grid grid-cols-[92px_1fr] gap-2">
            <span className="text-ink-faint">判分异常</span>
            <span className="text-ink-sub">
              先在「题库与判分」核对当前版本与题型开关 —— 题型没开，学生交卷会判分失败。
            </span>
          </div>
          <div className="grid grid-cols-[92px_1fr] gap-2">
            <span className="text-ink-faint">学生连不上</span>
            <span className="text-ink-sub">
              先看本机 IP 与收发统计，再查防火墙是否放行 19100/19101。
              <button className="ml-1 text-brand-dark underline" onClick={onGoNet}>
                去网络设置
              </button>
            </span>
          </div>
        </div>
      </Card>

      <UsagePanel text={info.usage} onGoPage={onGoPage} onGoNet={onGoNet} />
    </div>
  );
}

/* ------------------------------------------------------------------ 关于 */
function AboutPanel({ info }: { info: TeacherSettings }) {
  const [open, setOpen] = useState<"thanks" | "disclaimer" | null>(null);
  return (
    <div className="space-y-3">
      <Card className="px-4 py-3">
        <div className="mb-2 text-[13px] font-semibold">版本信息</div>
        <div className="space-y-1.5 text-[12.5px]">
          <div className="grid grid-cols-[92px_1fr] gap-2">
            <span className="text-ink-faint">教师端</span>
            <span>
              {info.app ?? "信考讲练教师端"}　v{info.version ?? "—"}
            </span>
          </div>
          <div className="grid grid-cols-[92px_1fr] gap-2">
            <span className="text-ink-faint">配套学生端</span>
            <span>{info.student ?? "—"}</span>
          </div>
          <div className="grid grid-cols-[92px_1fr] gap-2">
            <span className="text-ink-faint">运行环境</span>
            <span>{info.office ?? "—"}</span>
          </div>
        </div>
        {info.features ? (
          <div className="mt-3 border-t border-line pt-2.5">
            <div className="mb-1 text-[12px] text-ink-faint">功能说明</div>
            <pre className="whitespace-pre-wrap break-words font-sans text-[12.5px] leading-[1.7]">
              {info.features}
            </pre>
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
        {open ? (
          <pre className="mt-2.5 whitespace-pre-wrap break-words border-t border-line pt-2.5 font-sans text-[12.5px] leading-[1.75]">
            {(open === "thanks" ? info.thanks : info.disclaimer) ?? ""}
          </pre>
        ) : null}
      </Card>
    </div>
  );
}

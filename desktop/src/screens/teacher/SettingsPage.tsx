/* 设置页（矩阵 C13 六个分页 / C15 网络 / C16 导入记录）。
 *
 * ★ 分页顺序与 3.x 的 ui6._build_settings 一致，**只少了「键鼠浮窗」**：
 *   功能 / 网络设置 / 导入记录 / 使用方法 / 致谢 / 免责声明
 *   （2026-11 用户要求下线演示浮窗功能，这一页随之删除。）
 * ★ 正文由内核 /api/teacher/settings 下发（真源是 3.x 的 src/teacher/version.py），
 *   前端不复制一份文案。
 */

import { useEffect, useState } from "react";
import { Badge, Button, Card, Tabs, TextInput } from "@/components/ui/kit";
import { Alert } from "@/components/ui/feedback";
import ConfirmDialog from "@/components/ConfirmDialog";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { invoke, isShell } from "@/lib/tauri";
import type { TeacherNet, TeacherSettings, ContentStatus } from "@/lib/apiTeacher";
import UsagePanel from "./settings/UsagePanel";
import type { PageKey } from "@/screens/TeacherMain";

const TABS = [
  { key: "features", label: "功能" },
  { key: "content", label: "内容" },
  { key: "net", label: "网络设置" },
  { key: "io", label: "导入记录" },
  { key: "usage", label: "使用方法" },
  { key: "thanks", label: "致谢" },
  { key: "disclaimer", label: "免责声明" },
];

export default function SettingsPage({
  net,
  onGoPage,
}: {
  net: TeacherNet | null;
  /** 「使用方法」卡片里的直达链接：切到对应页面 */
  onGoPage?: (p: PageKey) => void;
}) {
  const [tab, setTab] = useState("features");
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
      <div className="py-16 text-center text-[13px] text-ink-faint">
        {err ?? "正在读取设置…"}
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <Tabs tabs={TABS} active={tab} onChange={setTab} className="mb-4 shrink-0" />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {tab === "features" ? (
          <TextPanel
            text={
              /* 内核版本较旧 / 接口异常时字段可能缺失，别把 undefined 印给老师看 */
              `${info.app ?? "信考讲练"}　v${info.version ?? "—"}\n\n` +
              `配套学生端：${info.student ?? "—"}\n` +
              `运行环境：${info.office ?? "—"}\n\n` +
              (info.features ?? "")
            }
          />
        ) : null}


        {tab === "net" ? <NetPanel info={info} net={net} /> : null}

        {tab === "content" ? <ContentPanel /> : null}

        {tab === "io" ? <IoPanel info={info} /> : null}

        {tab === "usage" ? (
          <UsagePanel
            text={info.usage}
            onGoPage={onGoPage}
            onGoNet={() => setTab("net")}
          />
        ) : null}
        {tab === "thanks" ? <TextPanel text={info.thanks} /> : null}
        {tab === "disclaimer" ? <TextPanel text={info.disclaimer} /> : null}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 纯文本页 */
function TextPanel({ text }: { text?: string | null }) {
  return (
    <Card className="px-4 py-3">
      <pre className="whitespace-pre-wrap break-words font-sans text-[13px] leading-[1.75] text-ink">
        {text ?? ""}
      </pre>
    </Card>
  );
}

/* ------------------------------------------------------------------ 网络设置 */
/**
 * C15：端口可改并校验占用；显示本机所有 IP；改端口提示重启服务。
 */
function NetPanel({ info, net }: { info: TeacherSettings; net: TeacherNet | null }) {
  const [port, setPort] = useState(String(net?.port ?? 19100));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const ips = net?.ips ?? [];
  const used = net?.port;

  return (
    <div className="space-y-3">
      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">网络设置</div>

        <div className="space-y-3">
          <div className="flex items-center gap-3">
            <span className="w-[92px] shrink-0 text-[13px]">服务端口</span>
            <TextInput value={port} onChange={setPort} className="w-[110px]" />
            {/* 2026-11-12 修「假保存」：端口由启动参数决定，界面不能在线改。
                原来这里只改了提示文字就写「端口已保存」，实际没调任何 API。 */}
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
            <code>XK_TEACHER_PORT</code> 决定，改完需重启教师端服务；这里只用于查看与核对，
            不会做「保存后生效」的假操作。学生端也要填同一个端口才能上报成绩。
          </Alert>

          {msg ? (
            <div className="rounded-[8px] border border-brand/20 bg-brand-soft px-3 py-2 text-[12px] text-brand-dark">
              {msg}
            </div>
          ) : null}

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
                    <code className="rounded-[8px] bg-card-alt px-2 py-0.5 text-[12px]">
                      {ip}
                    </code>
                    <span className="text-[11px] text-ink-faint">
                      {ip.startsWith("192.168.")
                        ? "局域网地址"
                        : ip.startsWith("10.")
                          ? "局域网地址"
                          : "其他"}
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
                广播发现{" "}
                <b className="tnum">{net?.stats?.discover ?? 0}</b>
              </span>
              {net?.error ? (
                <span className="text-danger">服务异常：{net.error}</span>
              ) : null}
            </div>
            {(net?.stats?.discover ?? 0) === 0 ? (
              <div className="mt-2 rounded-[8px] border border-warn/25 bg-warn-soft px-3 py-2 text-[12px] text-warn">
                还没有学生机的广播探测到达。★ 学生机连不上教师端时，先查防火墙与网段是否一致。
              </div>
            ) : null}
          </div>
        </div>
      </Card>

      <Card className="px-4 py-3">
        <div className="mb-2 text-[13px] font-semibold">归档目录</div>
        <div className="text-[12px] text-ink-sub">{info.archiveDir || "（未设置）"}</div>
        <div className="mt-1 text-[12px] text-ink-faint">
          一键归档与导入记录都用这个目录。
        </div>
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------------ 导入记录 */
/** C16：导入学生成绩包；显示导入来源与条数；失败给原因。 */
function IoPanel({ info }: { info: TeacherSettings }) {
  const [path, setPath] = useState("");
  const [mode, setMode] = useState<"merge" | "replace">("merge");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /* 站内确认替代 window.confirm / window.prompt */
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

  /* 真实的一键归档入口（原来 TeacherMain 里那段带 window.prompt 的是死代码）。
     不可逆 → 站内 Modal 确认，按钮写具体动作。 */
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
    /* 覆盖导入不可逆：站内 Modal 拦截，按钮写具体动作 */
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
        <div className="mb-3 text-[13px] font-semibold">导入记录</div>
        <div className="text-[12px] text-ink-sub">
          导入学生成绩包（教师机之间换机器、把归档导回来时用）。
        </div>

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
                  // 系统文件对话框（3.x 同款）—— 老师不用手贴路径
                  const p = await invoke<string | null>("pick_file", {
                    title: "选择成绩包",
                  });
                  if (p) setPath(p);
                } else {
                  /* 浏览器/评审态没有文件对话框：直接让老师把路径粘到上面的输入框 */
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
            <Alert
              tone="info"
              action={{ label: "知道了", onClick: () => setPickHint(false) }}
            >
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

          <Button size="sm" variant="primary" disabled={busy} onClick={() => void doImport()}>
            {busy ? "导入中…" : "导入"}
          </Button>
        </div>
      </Card>

      <Card className="px-4 py-3">
        <div className="mb-2 text-[13px] font-semibold">归档区</div>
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
              {archives.lastTs
                ? new Date(archives.lastTs * 1000).toLocaleString("zh-CN")
                : "—"}
            </div>
          </div>
        ) : (
          <div className="text-[12px] text-ink-faint">读取中…</div>
        )}
        <div className="mt-2 text-[12px] text-ink-faint">
          目录：{info.archiveDir || "（未设置）"}
        </div>
        {archiveMsg ? (
          <Alert tone="ok" className="mt-2" action={{ label: "关闭", onClick: () => setArchiveMsg(null) }}>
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

/* ------------------------------------------------------------------ 内容管理（5.2.0） */
function ContentPanel() {
  const [status, setStatus] = useState<ContentStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [importPath, setImportPath] = useState("");
  const [confirmRollback, setConfirmRollback] = useState(false);

  const load = async () => {
    try {
      setErr(null);
      const s = await teacherApi.contentStatus();
      setStatus(s);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读取内容状态失败");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const doImport = async () => {
    if (!importPath.trim()) {
      setErr("先选一个 xkpack 补丁包文件。");
      return;
    }
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const s = await teacherApi.contentImport(importPath.trim());
      setStatus(s);
      setMsg("补丁包导入成功");
      setImportPath("");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "导入失败");
    } finally {
      setBusy(false);
    }
  };

  const doRollback = async () => {
    setConfirmRollback(false);
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const s = await teacherApi.contentRollback();
      setStatus(s);
      setMsg("已回滚到上一版本");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "回滚失败");
    } finally {
      setBusy(false);
    }
  };

  const toggleType = async (type: string, on: boolean) => {
    const current = new Set(status?.enabled_types ?? []);
    if (on) current.add(type);
    else current.delete(type);
    setBusy(true);
    setErr(null);
    try {
      const s = await teacherApi.contentEnabledTypes(Array.from(current));
      setStatus(s);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "设置失败");
    } finally {
      setBusy(false);
    }
  };

  // ★ 全量迁移：题库选择题 type=choice（qtype 再分单选/判断），
  //   白名单口径必须与题库一致，否则 282 道选择题会被集中判分门禁拒绝。
  const allTypes = [
    { key: "word", label: "Word" },
    { key: "excel", label: "Excel" },
    { key: "ppt", label: "PPT" },
    { key: "win", label: "Windows" },
    { key: "net", label: "网络" },
    { key: "choice", label: "选择 / 判断" },
  ];

  return (
    <div className="space-y-3">
      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">内容版本</div>
        {err ? (
          <Alert tone="danger" title="错误">
            {err}
          </Alert>
        ) : null}
        {msg ? (
          <div className="rounded-[8px] border border-brand/20 bg-brand-soft px-3 py-2 text-[12px] text-brand-dark">
            {msg}
          </div>
        ) : null}

        {!status ? (
          <div className="text-[13px] text-ink-faint">正在读取…</div>
        ) : (
          <div className="space-y-3 text-[13px]">
            <div className="flex items-center gap-2">
              <span className="w-[92px] shrink-0 text-ink-sub">当前版本</span>
              <code className="rounded-[8px] bg-card-alt px-2 py-0.5 text-[12px]">
                {status.version || "（未激活）"}
              </code>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-[92px] shrink-0 text-ink-sub">题目数量</span>
              <span className="tnum">{status.question_count}</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-[92px] shrink-0 text-ink-sub">服务端口</span>
              <span className="tnum">{status.port}</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-[92px] shrink-0 text-ink-sub">协议版本</span>
              <span>{status.manifest?.required_student_protocol || "—"}</span>
            </div>
            {status.previous_version ? (
              <div className="flex items-center gap-2">
                <span className="w-[92px] shrink-0 text-ink-sub">上一版本</span>
                <code className="rounded-[8px] bg-card-alt px-2 py-0.5 text-[12px]">
                  {status.previous_version}
                </code>
              </div>
            ) : null}
            {status.versions.length > 0 ? (
              <div className="border-t border-line pt-2">
                <div className="mb-1 text-[12px] text-ink-sub">已安装版本</div>
                <div className="space-y-1">
                  {status.versions.map((v) => (
                    <div key={v} className="flex items-center gap-2">
                      <code className="rounded-[8px] bg-card-alt px-2 py-0.5 text-[12px]">
                        {v}
                      </code>
                      {v === status.version ? (
                        <Badge tone="ok">当前</Badge>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        )}
      </Card>

      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">导入补丁包</div>
        <div className="text-[12px] text-ink-sub">
          导入 xkpack 内容补丁包（换题库或更新评分规则时用）。
        </div>
        <div className="mt-3 flex items-center gap-3">
          <TextInput
            value={importPath}
            onChange={setImportPath}
            placeholder="选一个 .xkpack 补丁包"
            className="flex-1"
          />
          <Button
            size="sm"
            variant="secondary"
            onClick={async () => {
              if (isShell()) {
                const p = await invoke<string | null>("pick_file", {
                  title: "选择内容补丁包",
                });
                if (p) setImportPath(p);
              } else {
                setErr("浏览器环境不支持文件选择");
              }
            }}
          >
            浏览…
          </Button>
          <Button size="sm" disabled={busy} onClick={() => void doImport()}>
            导入
          </Button>
        </div>
      </Card>

      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">版本回滚</div>
        <div className="text-[12px] text-ink-sub">
          若新版本有问题，可回滚到上一版本。当前课中正在做的学生不受影响。
        </div>
        <div className="mt-3">
          <Button
            size="sm"
            variant="danger"
            disabled={busy || !status?.previous_version}
            onClick={() => setConfirmRollback(true)}
          >
            回滚到上一版本
          </Button>
        </div>
      </Card>

      <Card className="px-4 py-3">
        <div className="mb-3 text-[13px] font-semibold">远程判分题型开关</div>
        <div className="text-[12px] text-ink-sub">
          勾选的题型由教师端集中判分；未勾选的题型学生端无法交卷判分（5.2.0 学生端为瘦壳，不带本地判分）。
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {allTypes.map((t) => {
            const on = (status?.enabled_types ?? []).includes(t.key);
            return (
              <label
                key={t.key}
                className={cn(
                  "flex cursor-pointer items-center gap-1.5 rounded-[8px] border px-3 py-1.5 text-[12px]",
                  on
                    ? "border-brand bg-brand-soft text-brand-dark"
                    : "border-line bg-card text-ink-sub",
                )}
              >
                <input
                  type="checkbox"
                  checked={on}
                  disabled={busy}
                  onChange={(e) => void toggleType(t.key, e.target.checked)}
                  className="accent-brand"
                />
                {t.label}
              </label>
            );
          })}
        </div>
      </Card>

      {confirmRollback ? (
        <ConfirmDialog
          title="回滚到上一版本？"
          body="回滚后，新下发的题目将使用上一版本的题库与评分规则。当前课中正在做的学生不受影响。"
          okText="回滚"
          cancelText="取消"
          danger
          onCancel={() => setConfirmRollback(false)}
          onOk={() => void doRollback()}
        />
      ) : null}
    </div>
  );
}

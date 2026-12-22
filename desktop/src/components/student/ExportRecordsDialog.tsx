import { useEffect, useMemo, useRef, useState } from "react";
import Modal from "@/components/Modal";
import { Button, Select } from "@/components/ui/kit";
import { api, ApiError, type ExportPreview, type ExportScope } from "@/lib/api";
import { invoke, isShell } from "@/lib/tauri";

/* 离线版「导出成绩」面板（7.0.3）。

   以前是一个按钮直接吐 JSON 到浏览器下载目录，两个实际问题：
   ① 学生攒了一学期的记录，只想交这次课的几条 —— 没法筛；
   ② 下载目录由 WebView 决定，学生要拷到 U 盘/桌面得自己再翻一遍文件夹。

   所以拆成「选范围 → 另存为」两步：
   · 范围只给库里真有的两个维度：时间（今天/最近 7 天/全部/自定义）和学科。
     ★ 不造"第几次练习""本轮"这种库里没有的概念 —— 离线版 records 表
       只有 qid/subject/score/total/detail/ts，硬造要么错要么得加表。
   · 位置走壳里的 save_export（系统"另存为"对话框），浏览器开发态退回下载。
   · 换范围就重新 preview，按钮上直接写「导出 N 条」，避免导完才发现是空的。
*/

const SUBJECT_LABEL: Record<string, string> = {
  win: "Windows",
  word: "Word",
  excel: "Excel",
  ppt: "PowerPoint",
  net: "因特网",
  "": "客观题（选择/判断）",
};

type ScopeKey = NonNullable<ExportScope["scope"]>;

const SCOPES: { key: ScopeKey; label: string }[] = [
  { key: "today", label: "今天" },
  { key: "7d", label: "最近 7 天" },
  { key: "all", label: "全部" },
  { key: "custom", label: "自定义" },
];

const fmtDay = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const todayStr = () => fmtDay(new Date());
const stampStr = () => todayStr().replace(/-/g, "");

const DATE_CLS =
  "h-9 rounded-[8px] border border-line bg-card px-3 text-[13px] text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand/40";

export default function ExportRecordsDialog({
  onClose,
  onDone,
  firstScope,
}: {
  onClose: () => void;
  /** 导出成功：给外面弹一句 toast（含保存到哪） */
  onDone: (msg: string) => void;
  /** 打开面板时的默认范围（点顶栏按钮时用「今天」，与老师的"这次课"直觉一致） */
  firstScope?: ScopeKey;
}) {
  const [scope, setScope] = useState<ScopeKey>(firstScope ?? "today");
  const [from, setFrom] = useState(todayStr());
  const [to, setTo] = useState(todayStr());
  const [subject, setSubject] = useState("all");
  const [info, setInfo] = useState<ExportPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  /* 连点范围会连发几个 preview，只认最后一次回来的（否则数字会跳回去） */
  const seq = useRef(0);

  const body: ExportScope = useMemo(() => ({
    scope,
    date_from: scope === "custom" ? from : undefined,
    date_to: scope === "custom" ? to : undefined,
    subject: subject === "all" ? "" : subject,
  }), [scope, from, to, subject]);

  useEffect(() => {
    const n = ++seq.current;
    setErr("");
    void api.exportPreview(body).then((p) => {
      if (seq.current === n) setInfo(p);
    }).catch((e) => {
      if (seq.current === n) setErr(e instanceof ApiError ? e.message : "读取本机成绩失败");
    });
  }, [body]);

  const subjectOptions = useMemo(() => {
    const opts = [{ value: "all", label: "全部学科" }];
    for (const s of info?.subjects ?? []) {
      opts.push({
        value: s.key,
        label: `${SUBJECT_LABEL[s.key] ?? (s.key || "未分类")}（${s.count}）`,
      });
    }
    return opts;
  }, [info]);

  const doExport = async () => {
    setBusy(true);
    setErr("");
    try {
      const pack = await api.exportRecords(body);
      const text = JSON.stringify(pack, null, 2);
      const name = `信考练习离线版_成绩_${stampStr()}.json`;
      if (isShell()) {
        const saved = await invoke<string | null>("save_export", {
          defaultName: name,
          content: text,
        });
        if (!saved) {
          setBusy(false);       // 用户取消：留在面板，不报错
          return;
        }
        onDone(`已导出 ${pack.records.length} 条到 ${saved}`);
      } else {
        /* 浏览器开发态没有壳：退回下载，方便调界面 */
        const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
        const a = document.createElement("a");
        a.href = url;
        a.download = name;
        a.click();
        URL.revokeObjectURL(url);
        onDone(`已导出 ${pack.records.length} 条（浏览器下载）`);
      }
      onClose();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : (e as Error)?.message || "导出失败");
    } finally {
      setBusy(false);
    }
  };

  const n = info?.selected ?? 0;
  const total = info?.total ?? 0;

  return (
    <Modal
      title="导出成绩"
      subtitle="导出成 .json 交给老师导入。包内只有题目、得分和作答时间，不含姓名与监控信息。"
      size="M"
      onClose={onClose}
      footer={
        <>
          <span className="text-[12px] text-ink-sub">
            将导出 <b className="text-ink">{n}</b> 条
            {total !== n ? `（本机共 ${total} 条）` : ""}
          </span>
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" variant="ghost" onClick={onClose}>取消</Button>
            <Button
              size="sm"
              variant="primary"
              disabled={busy || n === 0}
              onClick={() => void doExport()}
            >
              {busy ? "导出中…" : n === 0 ? "没有可导出的记录" : "导出到…"}
            </Button>
          </div>
        </>
      }
    >
      <div className="space-y-4">
        <div>
          <div className="mb-2 text-[12px] font-medium text-ink-sub">导出范围</div>
          <div className="flex flex-wrap gap-2">
            {SCOPES.map((s) => (
              <Button
                key={s.key}
                size="sm"
                variant={scope === s.key ? "primary" : "secondary"}
                onClick={() => setScope(s.key)}
              >
                {s.label}
                {s.key === "today" && info?.todayCount ? `（${info.todayCount}）` : ""}
              </Button>
            ))}
          </div>
          {scope === "custom" ? (
            <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px]">
              <input
                type="date"
                value={from}
                max={to || undefined}
                onChange={(e) => setFrom(e.target.value)}
                className={DATE_CLS}
                aria-label="起始日期"
              />
              <span className="text-ink-sub">至</span>
              <input
                type="date"
                value={to}
                min={from || undefined}
                onChange={(e) => setTo(e.target.value)}
                className={DATE_CLS}
                aria-label="结束日期"
              />
              <span className="text-[12px] text-ink-faint">两端都含当天</span>
            </div>
          ) : null}
        </div>

        <div>
          <div className="mb-2 text-[12px] font-medium text-ink-sub">学科</div>
          <Select
            value={subject}
            onChange={setSubject}
            options={subjectOptions}
            className="max-w-[260px]"
            ariaLabel="导出学科"
          />
        </div>

        {err ? (
          <div className="rounded-[8px] border border-danger/40 bg-danger-soft px-3 py-2 text-[12px] text-danger">
            {err}
          </div>
        ) : null}

        <div className="rounded-[8px] bg-card-alt px-3 py-2 text-[12px] leading-5 text-ink-sub">
          导出的文件可以：① 拷到 U 盘带到学校交给老师导入；② 换机器时自己导入恢复记录。
          选「今天」只含今天判分的题；选「全部」就是本机攒下的所有记录。
        </div>
      </div>
    </Modal>
  );
}

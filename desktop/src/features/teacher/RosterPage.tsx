/* 学生名单（5.0.5 新增独立页）
 *
 * 为什么要这一页：学生端的「班级 + 姓名」是学生自己敲的，内核只验格式
 * （纯数字 / 纯汉字），教师端没有任何"这个班应该有谁"的底稿。后果是同音错字、
 * 写错班级、自填网名都会让一个人在教师端变成两个人，或者整堂课的数据成孤儿。
 *
 * 这一页把名单变成**教师端可维护的事实表**：导入（Excel / CSV / 粘贴 / 从历史生成）、
 * 逐条增删改、把"已经上报但不在名单里"的人一键收编。学生端登记时会拿它核对。
 *
 * ★ 设计口径（已与用户确认）：
 *   · 班级只填数字 —— 学生端只能敲数字（src/validate.py），名单写"八年级(1)班"
 *     的话学生永远填不出来，校验必全挂。
 *   · 严格 + 自动降级：不在名单就不让登记；但"该班还没名单""连不上教师机"
 *     一律放行并标记，不能把学生挡在门外。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Card, Select, Switch, TextArea, TextInput } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { useToast } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { RosterData, RosterOrphan, RosterRow } from "@/lib/apiTeacher";
import Modal from "@/components/Modal";
import SeatPanel from "./roster/SeatPanel";

/** 机号排序键：纯数字按大小，没填的排最后。 */
function seatRank(seat: string): number {
  const s = String(seat || "").trim();
  if (!s) return 99999;
  const n = Number(s);
  return Number.isFinite(n) ? n : 9999;
}

/** 一行文本 → [班级, 姓名, 机号]。容忍空格 / 逗号 / 顿号 / 制表符混着来。 */
function splitLine(line: string): string[] {
  const cells = line
    .replace(/\u3000/g, " ")
    .split(/[\s,，、;；\t]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return [cells[0] ?? "", cells[1] ?? "", cells[2] ?? ""];
}

export default function RosterPage({
  klass: lockedKlass,
  compact = false,
}: {
  klass?: string;
  /** 抽屉模式（5.5.0）：★★★★
   *  原来用 `xl:grid-cols-[360px_1fr]` —— 断点看的是**视口宽度**，不是容器宽度。
   *  1920 屏上 xl 生效，而抽屉只有 620px，于是 360px 固定列 + 剩余约 240px，
   *  名单表的「班级/姓名/机位/来源」挤成一团，用户以为点了没反应。
   *  compact 时改用固定的两栏（340px + 1fr），不再受视口影响。 */
  compact?: boolean;
}) {
  const toast = useToast();
  /** 「确认导入」按钮的位置：从历史生成后滚过去，避免老师以为没反应 */
  const commitRef = useRef<HTMLDivElement | null>(null);
  const [rows, setRows] = useState<RosterRow[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [strict, setStrict] = useState(true);
  const [strictBusy, setStrictBusy] = useState(false);
  const [klass, setKlass] = useState(lockedKlass || "");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const [text, setText] = useState("");
  const [preview, setPreview] = useState<string[][] | null>(null);
  /** 解析结果里的"从哪来的"：多张工作表时告诉老师读了哪几张 */
  const [previewMeta, setPreviewMeta] = useState<{
    sheets?: { name: string; rows: number }[];
    skipped?: number;
    normalized?: number;
  } | null>(null);
  const [busy, setBusy] = useState("");
  const [lastBatch, setLastBatch] = useState("");
  const [orphans, setOrphans] = useState<RosterOrphan[]>([]);

  const [editId, setEditId] = useState(0);
  const [draft, setDraft] = useState({ klass: "", student: "", seat: "" });
  const [adding, setAdding] = useState(false);
  const [addDraft, setAddDraft] = useState({ klass: "", student: "", seat: "" });
  const [addTouched, setAddTouched] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [confirmId, setConfirmId] = useState(0);
  /** 一键清空名单（换学期）：必须手打「清空」两个字才放行，防误触 */
  const [clearOpen, setClearOpen] = useState(false);
  const [clearText, setClearText] = useState("");
  const [clearBusy, setClearBusy] = useState(false);
  /** 「名单 / 座位表」两个 Tab —— 座位是名单的延伸（谁坐哪），不该再开一页 */
  const [table, setTable] = useState<"list" | "seat">("list");
  const fileRef = useRef<HTMLInputElement | null>(null);

  /** 有课时锁定班级（顶栏已选），否则跟着本页下拉走 */
  const effKlass = lockedKlass || klass;
  const addErrors = {
    klass: !addDraft.klass.trim()
      ? "班级必填"
      : !/^\d+$/.test(addDraft.klass.trim())
        ? "班级只能填数字"
        : "",
    student: !addDraft.student.trim() ? "姓名必填" : "",
  };
  const addInvalid = !!(addErrors.klass || addErrors.student);

  const load = useCallback(
    async (k: string) => {
      try {
        const d = await teacherApi.roster(k);
        setRows(d.rows);
        setCounts(d.counts);
        setStrict(d.strict);
        setErr(null);
        try {
          const o = await teacherApi.rosterOrphans(k);
          setOrphans(o.rows.filter((x) => x.hasRoster || !k));
        } catch {
          setOrphans([]);
        }
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "读不到名单");
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    void load(effKlass);
  }, [load, effKlass]);

  const shown = useMemo(
    () => (effKlass ? rows.filter((r) => r.klass === effKlass) : rows),
    [rows, effKlass],
  );
  /** 已排座的人数（名单行的 seat 非空）—— 座位 Tab 的角标用 */
  const seatedCount = useMemo(
    () => shown.filter((r) => String(r.seat || "").trim()).length,
    [shown],
  );

  const stat = useMemo(() => {
    const total = shown.length;
    const reg = shown.filter((r) => r.registered).length;
    return { total, reg, miss: total - reg, orphan: orphans.length };
  }, [shown, orphans]);

  /* ★ 6.2.3：「未登记 N」旁边的「看名单」—— 弹窗列出本班本堂课未登记的学生。
     点开时先重新拉一次名单（老师上课中常见的动作是：等半分钟再点开看看谁还没来），
     弹窗里的「刷新」同理；不刷新的话看到的是打开抽屉那一刻的旧数。 */
  const [missOpen, setMissOpen] = useState(false);
  const [missBusy, setMissBusy] = useState(false);
  const refreshMiss = useCallback(async () => {
    setMissBusy(true);
    try {
      await load(effKlass);
    } finally {
      setMissBusy(false);
    }
  }, [load, effKlass]);
  const openMiss = async () => {
    await refreshMiss();
    setMissOpen(true);
  };
  /** 未登记名单：按机号（数字）→ 姓名排；看全部班级时按班分组、班号升序。 */
  const missGroups = useMemo(() => {
    const list = shown
      .filter((r) => !r.registered)
      .sort((a, b) => seatRank(a.seat) - seatRank(b.seat)
        || a.student.localeCompare(b.student, "zh")
        || (a.seq || 0) - (b.seq || 0));
    if (effKlass) return list.length ? [{ klass: effKlass, rows: list }] : [];
    const m = new Map<string, RosterRow[]>();
    for (const r of list) {
      const k = r.klass || "";
      if (!m.has(k)) m.set(k, []);
      m.get(k)!.push(r);
    }
    return [...m.entries()]
      .sort((a, b) => a[0].localeCompare(b[0], "zh", { numeric: true }))
      .map(([klass, rows]) => ({ klass, rows }));
  }, [shown, effKlass]);

  const klassOptions = useMemo(() => {
    const set = new Set<string>([...Object.keys(counts), ...rows.map((r) => r.klass)]);
    if (lockedKlass) set.add(lockedKlass);
    return [
      { value: "", label: `全部班级（${Object.values(counts).reduce((a, b) => a + b, 0)} 人）` },
      ...[...set].sort().map((k) => ({ value: k, label: `${k} 班（${counts[k] ?? 0} 人）` })),
    ];
  }, [counts, rows, lockedKlass]);

  /* ------------------------------------------------ 导入 */
  const parseText = () => {
    const lines = text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    const out: string[][] = [];
    for (const line of lines) {
      const cells = splitLine(line);
      // 表头（第一列不是数字）直接跳过，别当错误报
      if (!cells[0] || !cells[1]) continue;
      if (!/^\d+$/.test(cells[0]) && out.length === 0) continue;
      out.push(cells);
    }
    setPreview(out);
    setPreviewMeta(null);
    if (!out.length) toast.push({ message: "没解析出任何「班级 姓名」行", tone: "warn" });
  };

  const onFile = async (f: File) => {
    setBusy("file");
    try {
      const b64 = await new Promise<string>((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(String(fr.result || ""));
        fr.onerror = () => rej(new Error("读文件失败"));
        fr.readAsDataURL(f);
      });
      const r = await teacherApi.rosterParseFile(f.name, b64);
      setPreview(r.rows);
      setPreviewMeta({ sheets: r.sheets, skipped: r.skipped, normalized: r.normalized });
      const multi = (r.sheets?.length ?? 0) > 1;
      toast.push({
        message:
          `读到 ${r.total} 行` +
          (multi ? `（${r.sheets.length} 张工作表）` : "") +
          (r.skipped ? `，跳过 ${r.skipped} 行表头/空行` : "") +
          (r.normalized ? `，${r.normalized} 个班级已转成数字` : ""),
        tone: "ok",
      });
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "解析失败", tone: "warn" });
    } finally {
      setBusy("");
    }
  };

  const doImport = async (source: "paste" | "file" | "history") => {
    if (!preview?.length) return;
    setBusy("import");
    try {
      const r = await teacherApi.rosterImport({ rows: preview, source });
      setLastBatch(r.batch);
      setPreview(null);
      setText("");
      toast.push({
        message:
          `新增 ${r.added} 人${r.exists ? `，已存在 ${r.exists} 人` : ""}` +
          (r.invalid.length ? `，${r.invalid.length} 行格式不对` : ""),
        tone: r.invalid.length ? "warn" : "ok",
      });
      await load(effKlass);
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "导入失败", tone: "warn" });
    } finally {
      setBusy("");
    }
  };

  const fromHistory = async () => {
    setBusy("history");
    try {
      const r = await teacherApi.rosterHistory(effKlass || undefined);
      if (!r.rows.length) {
        toast.push({ message: "库里还没有出现过学生", tone: "warn" });
        return;
      }
      setPreview(r.rows.map((h) => [h.klass, h.student, ""]));
      /* ★ 5.5.0 修复「点了像没反应」：结果填在左栏下方的预览区，
         抽屉里要往下滚才看得到。这里滚过去，并给 toast 一个直达动作。 */
      window.setTimeout(() => {
        commitRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 80);
      toast.push({
        message: `从历史找到 ${r.rows.length} 人，确认后点「确认导入」`,
        tone: "ok",
        action: {
          label: "去确认",
          onClick: () => commitRef.current?.scrollIntoView({ behavior: "smooth", block: "center" }),
        },
      });
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "读不到历史", tone: "warn" });
    } finally {
      setBusy("");
    }
  };

  /* ★ 审计 P0：写操作统一挂 busy 互斥，连点不会重复发请求。
     load() 自己不碰 busy， finally 复位即可。 */
  const undo = async () => {
    if (!lastBatch || busy) return;
    setBusy("undo");
    try {
      const r = await teacherApi.rosterUndo(lastBatch);
      setLastBatch("");
      toast.push({ message: `已撤销本次导入（${r.removed} 人）`, tone: "ok" });
      await load(effKlass);
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "撤销失败", tone: "warn" });
    } finally {
      setBusy("");
    }
  };

  /* ------------------------------------------------ 一键清空（换学期） */
  /** 清空范围跟着当前视图：选中班级＝只清这个班，全部班级＝全清。
      数量用 expect 传给后端做对账，库里对不上就整单拒绝，一个人都不删。 */
  const doClear = async () => {
    if (clearBusy || !shown.length) return;
    setClearBusy(true);
    try {
      const r = await teacherApi.rosterClear({
        klass: effKlass || undefined,
        expect: shown.length,
      });
      toast.push({
        message: `已清空 ${r.removed} 人${r.backup ? "，备份在数据目录的「名单备份」里" : ""}`,
        tone: "ok",
      });
      setClearOpen(false);
      setClearText("");
      await load(effKlass);
    } catch (e) {
      toast.push({
        message: e instanceof ApiError ? e.message : "清空失败",
        tone: "warn",
      });
    } finally {
      setClearBusy(false);
    }
  };

  /* ------------------------------------------------ 增删改 */
  const startAdd = () => {
    setAdding(true);
    setAddTouched(false);
    setAddDraft({ klass: effKlass || "", student: "", seat: "" });
  };
  const saveAdd = async () => {
    setAddTouched(true);
    if (addInvalid || addBusy) return;
    setAddBusy(true);
    try {
      await teacherApi.rosterAdd(addDraft);
      setAdding(false);
      setAddTouched(false);
      toast.push({ message: "已加入名单", tone: "ok" });
      await load(effKlass);
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "添加失败", tone: "warn" });
    } finally {
      setAddBusy(false);
    }
  };
  const startEdit = (r: RosterRow) => {
    setEditId(r.id);
    setDraft({ klass: r.klass, student: r.student, seat: r.seat });
  };
  const saveEdit = async () => {
    if (busy) return;
    setBusy("edit");
    try {
      await teacherApi.rosterUpdate({ id: editId, ...draft });
      setEditId(0);
      toast.push({ message: "已修改", tone: "ok" });
      await load(effKlass);
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "改名失败（可能同班已有同名）", tone: "warn" });
    } finally {
      setBusy("");
    }
  };
  const remove = async (id: number) => {
    if (busy) return;
    setBusy("remove");
    try {
      await teacherApi.rosterDelete(id);
      setConfirmId(0);
      toast.push({ message: "已从名单移除（他的历史成绩不受影响）", tone: "ok" });
      await load(effKlass);
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "删除失败", tone: "warn" });
    } finally {
      setBusy("");
    }
  };
  const adopt = async (o: RosterOrphan) => {
    if (busy) return;
    setBusy("adopt");
    try {
      await teacherApi.rosterAdd({ klass: o.klass, student: o.student });
      toast.push({ message: `已把 ${o.student} 加进 ${o.klass} 班`, tone: "ok" });
      await load(effKlass);
    } catch (e) {
      toast.push({ message: e instanceof ApiError ? e.message : "加入失败", tone: "warn" });
    } finally {
      setBusy("");
    }
  };

  if (loading) {
    return <div className="py-16 text-center text-[13px] text-ink-faint">正在读取名单…</div>;
  }
  if (err) {
    return (
      <Empty tone="danger" title="读不到名单" hint={err} />
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      {/* ---------- 页头 ---------- */}
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <div className="text-[20px] font-semibold">学生名单</div>
          <div className="text-[12px] text-ink-faint">
            名单只存这台电脑；学生端登记时会拿它核对，班级填学生要敲的那个数字。
          </div>
        </div>

        <Switch
          className="ml-auto shrink-0"
          on={strict}
          loading={strictBusy}
          label="信息不符就不让登记"
          ariaLabel="信息不符就不让登记"
          onChange={async (on) => {
            const prev = strict;
            setStrict(on);
            setStrictBusy(true);
            try {
              await teacherApi.rosterStrict(on);
              toast.push({
                message: on
                  ? "已开启严格校验：姓名不在名单、或班级与当前课堂不一致，都不让登记"
                  : "已关闭：不符只标记，不拦人",
                tone: "ok",
              });
            } catch {
              setStrict(prev);
              toast.push({ message: "设置没保存上", tone: "warn" });
            } finally {
              setStrictBusy(false);
            }
          }}
        />

        {!lockedKlass ? (
          <Select
            value={klass}
            onChange={setKlass}
            options={klassOptions}
            className="w-[210px]"
            ariaLabel="筛选名单班级"
            title="筛选名单班级"
          />
        ) : (
          <Badge tone="brand">{lockedKlass} 班</Badge>
        )}
      </div>

      {/* ---------- 统计 ---------- */}
      <div className="flex flex-wrap items-center gap-4 rounded-[12px] border border-line bg-card px-4 py-2.5 text-[12px] text-ink-sub">
        <span>名单 <b className="tnum text-[15px] text-ink">{stat.total}</b> 人</span>
        <span>已登记 <b className="tnum text-[15px] text-ok">{stat.reg}</b></span>
        <span className="inline-flex items-center gap-1.5">
          未登记 <b className="tnum text-[15px] text-warn">{stat.miss}</b>
          <Button
            size="sm"
            variant="secondary"
            loading={missBusy}
            onClick={() => void openMiss()}
            title="看本堂还没登记的学生是谁"
          >
            看名单
          </Button>
        </span>
        <span className={cn(stat.orphan ? "text-danger" : "")}>
          未在名单 <b className="tnum text-[15px]">{stat.orphan}</b>
        </span>
        <span className="ml-auto text-[11px] text-ink-faint">
          {strict ? "严格校验：开着（姓名 + 班级都对才放行）" : "严格校验：关着（不符只标记）"}
        </span>
      </div>

      <div className="flex items-center gap-1 border-b border-line">
        {([
          { k: "list", t: "名单" },
          { k: "seat", t: "座位表" },
        ] as const).map((it) => (
          <button
            key={it.k}
            type="button"
            onClick={() => setTable(it.k)}
            className={cn(
              "-mb-px border-b-2 px-3 py-1.5 text-[13px] transition-colors",
              table === it.k
                ? "border-brand font-medium text-brand-dark"
                : "border-transparent text-ink-sub hover:text-ink",
            )}
          >
            {it.t}
            {it.k === "seat" && stat.total
              ? `（${seatedCount}/${stat.total}）`
              : ""}
          </button>
        ))}
      </div>

      {/* ★ 5.1.4：没锁班时 effKlass 是空串，座位表就只剩一句"先选一个班级" ——
          老师会以为座位丢了。这里兜底到第一个班：座位本来就按班长期保存，
          只要能看到就说明"上节课的座位还在"。 */}
      {table === "seat" ? (
        <SeatPanel
          klass={effKlass || klassOptions.find((o) => o.value)?.value || ""}
          onChanged={() => void load(effKlass)}
        />
      ) : null}

      <div
        className={cn(
          "grid min-h-0 flex-1 grid-cols-1 gap-3",
          compact ? "grid-cols-[340px_1fr]" : "xl:grid-cols-[360px_1fr]",
          table === "seat" && "hidden",
        )}
      >
        {/* ---------- 左：导入 ---------- */}
        <Card className="flex min-h-0 flex-col overflow-hidden">
          <div className="border-b border-line px-4 py-2.5">
            <div className="text-[13px] font-semibold">导入名单</div>
            <div className="text-[11px] text-ink-faint">
              Excel 取前两列（班级 / 姓名），有表头自动跳过
            </div>
          </div>

          <div className="thin-scroll min-h-0 flex-1 space-y-2 overflow-y-auto px-4 py-3">
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => fileRef.current?.click()}
                disabled={!!busy}
              >
                {busy === "file" ? "解析中…" : "选 Excel / CSV"}
              </Button>
              <Button size="sm" variant="secondary" onClick={() => void fromHistory()} disabled={!!busy}>
                {busy === "history" ? "读取中…" : "从已有成绩生成"}
              </Button>
              <input
                ref={fileRef}
                type="file"
                accept=".xlsx,.xlsm,.csv,.txt"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void onFile(f);
                  e.target.value = "";
                }}
              />
            </div>

            <label htmlFor="roster-paste" className="text-[11px] text-ink-faint">
              或者直接粘贴（一行一人）
            </label>
            <TextArea
              id="roster-paste"
              value={text}
              onChange={setText}
              placeholder={"3 张三\n3,李四\n3、王五\n4 赵六"}
              className="h-[120px] resize-none font-mono"
              ariaLabel="批量粘贴名单，一行一人"
              ariaDescribedBy="roster-paste-hint"
            />
            <div id="roster-paste-hint" className="text-[11px] text-ink-faint">
              支持空格、逗号、顿号、分号分隔；班级必须是数字。
            </div>
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" onClick={parseText} disabled={!text.trim()}>
                解析
              </Button>
              {lastBatch ? (
                <Button size="sm" variant="ghost" loading={busy === "undo"} disabled={!!busy} onClick={() => void undo()}>
                  撤销上次导入
                </Button>
              ) : null}
            </div>

            {preview ? (
              <div className="rounded-[8px] border border-line bg-card-alt p-2">
                <div className="mb-1 flex items-center gap-2 text-[11px] text-ink-sub">
                  待导入 <b className="tnum text-[13px] text-ink">{preview.length}</b> 行
                  {previewMeta?.sheets && previewMeta.sheets.length > 1 ? (
                    <span className="text-ink-faint">
                      · {previewMeta.sheets.length} 张表（{previewMeta.sheets[0].name}…
                      {previewMeta.sheets[previewMeta.sheets.length - 1].name}）
                    </span>
                  ) : null}
                  <button type="button"
                    className="ml-auto text-ink-faint hover:text-danger"
                    onClick={() => setPreview(null)}
                  >
                    清空
                  </button>
                </div>
                <div className="thin-scroll max-h-[150px] overflow-y-auto">
                  {/* ★ 5.1.1：预览也要有表头 —— 不然"3 张三"两列各是什么全靠猜 */}
                  <div className="flex gap-2 border-b border-line/70 pb-1 text-[11px] text-ink-faint">
                    <span className="w-[64px] shrink-0">班级</span>
                    <span className="min-w-0 flex-1">姓名</span>
                    <span className="shrink-0">机号</span>
                  </div>
                  {preview.slice(0, 60).map((r, i) => (
                    <div key={i} className="flex gap-2 py-[3px] text-[12px] leading-5">
                      <span className="tnum w-[64px] shrink-0 truncate text-ink-sub">{r[0] || "—"}</span>
                      <span className="min-w-0 flex-1 truncate">{r[1] || "—"}</span>
                      <span className="shrink-0 text-ink-faint">{r[2] || ""}</span>
                    </div>
                  ))}
                </div>
                <div ref={commitRef}>
                  <Button
                    size="md"
                    variant="primary"
                    className="mt-2 w-full"
                    disabled={busy === "import"}
                    onClick={() => void doImport("paste")}
                  >
                    {busy === "import" ? "导入中…" : `确认导入 ${preview.length} 行`}
                  </Button>
                </div>
              </div>
            ) : null}

            <div className="rounded-[8px] border border-line bg-card-alt px-3 py-2 text-[11px] leading-5 text-ink-faint">
              班级只能填数字（学生端只能敲数字）；姓名只能填汉字。
              格式不对的行会单独列出来，不会悄悄丢掉。
            </div>
          </div>
        </Card>

        {/* ---------- 右：名单表 + 孤儿 ---------- */}
        <Card className="flex min-h-0 flex-col overflow-hidden">
          <div className="flex items-center gap-2 border-b border-line px-4 py-2.5">
            <div className="text-[13px] font-semibold">名单明细</div>
            <span className="text-[11px] text-ink-faint">{shown.length} 人</span>
            <Button
              size="sm"
              variant="ghost"
              className="ml-auto text-danger"
              disabled={!shown.length}
              onClick={() => {
                setClearText("");
                setClearOpen(true);
              }}
            >
              清空名单
            </Button>
            <Button size="sm" variant="secondary" onClick={startAdd}>
              添加一人
            </Button>
          </div>

          <div className="thin-scroll min-h-0 flex-1 overflow-auto">
            {adding ? (
              <div className="border-b border-line bg-brand-soft/40 px-4 py-2">
                <div className="flex flex-wrap items-end gap-2">
                  <label className="flex flex-col gap-1 text-[11px] text-ink-faint">
                    <span>班级 <span className="text-danger" aria-hidden>*</span></span>
                    <TextInput
                      value={addDraft.klass}
                      onChange={(v) => setAddDraft({ ...addDraft, klass: v })}
                      placeholder="如 3"
                      className="w-[72px]"
                      ariaLabel="新学生班级（必填，只能填数字）"
                      inputMode="numeric"
                      required
                      invalid={addTouched && !!addErrors.klass}
                      ariaDescribedBy={addTouched && (addErrors.klass || addErrors.student) ? "roster-add-error" : undefined}
                      onBlur={() => setAddTouched(true)}
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-[11px] text-ink-faint">
                    <span>姓名 <span className="text-danger" aria-hidden>*</span></span>
                    <TextInput
                      value={addDraft.student}
                      onChange={(v) => setAddDraft({ ...addDraft, student: v })}
                      placeholder="如 张三"
                      className="w-[120px]"
                      ariaLabel="新学生姓名（必填）"
                      required
                      invalid={addTouched && !!addErrors.student}
                      ariaDescribedBy={addTouched && (addErrors.klass || addErrors.student) ? "roster-add-error" : undefined}
                      onBlur={() => setAddTouched(true)}
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-[11px] text-ink-faint">
                    <span>机号 <span className="text-ink-faint/70">（可选）</span></span>
                    <TextInput
                      value={addDraft.seat}
                      onChange={(v) => setAddDraft({ ...addDraft, seat: v })}
                      placeholder="如 12"
                      className="w-[92px]"
                      ariaLabel="机号（可选）"
                      inputMode="numeric"
                    />
                  </label>
                  <Button size="sm" variant="primary" loading={addBusy} onClick={() => void saveAdd()}>
                    保存
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={addBusy}
                    onClick={() => {
                      setAdding(false);
                      setAddTouched(false);
                    }}
                  >
                    取消
                  </Button>
                </div>
                {addTouched && (addErrors.klass || addErrors.student) ? (
                  <div id="roster-add-error" role="alert" className="mt-1.5 text-[11px] text-danger">
                    {[addErrors.klass, addErrors.student].filter(Boolean).join("；")}
                  </div>
                ) : null}
              </div>
            ) : null}

            {shown.length === 0 && !adding ? (
              <Empty
                title={effKlass ? `${effKlass} 班还没有名单` : "还没有导入任何名单"}
                hint="左边选 Excel，或从已有成绩生成；也可以直接粘贴「班级 姓名」"
              />
            ) : (
              <table className="w-full border-collapse text-[13px]">
                <thead className="sticky top-0 z-10 bg-card-alt text-ink-faint">
                  <tr>
                    <th className="px-4 py-2 text-left font-medium">班级</th>
                    <th className="px-2 py-2 text-left font-medium">姓名</th>
                    <th className="px-2 py-2 text-left font-medium">机号</th>
                    <th className="px-2 py-2 text-left font-medium">状态</th>
                    <th className="px-2 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.slice(0, 300).map((r) => (
                    <tr key={r.id} className="border-t border-line/60 hover:bg-card-alt/60">
                      {editId === r.id ? (
                        <>
                          <td className="px-4 py-1.5">
                            <TextInput
                              value={draft.klass}
                              onChange={(v) => setDraft({ ...draft, klass: v })}
                              className="w-[76px]"
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <TextInput
                              value={draft.student}
                              onChange={(v) => setDraft({ ...draft, student: v })}
                              className="w-[120px]"
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <TextInput
                              value={draft.seat}
                              onChange={(v) => setDraft({ ...draft, seat: v })}
                              className="w-[80px]"
                            />
                          </td>
                          <td className="px-2 py-1.5 text-ink-faint">—</td>
                          <td className="px-2 py-1.5 text-right">
                            <button type="button"
                              className="text-brand-dark disabled:cursor-not-allowed disabled:opacity-55"
                              disabled={!!busy}
                              onClick={() => void saveEdit()}
                            >
                              {busy === "edit" ? "保存中…" : "保存"}
                            </button>
                            <button type="button" className="ml-3 text-ink-faint" disabled={!!busy} onClick={() => setEditId(0)}>
                              取消
                            </button>
                          </td>
                        </>
                      ) : (
                        <>
                          <td className="tnum px-4 py-2 text-ink-sub">{r.klass}</td>
                          <td className="px-2 py-2 font-medium">
                            {r.student}
                            {r.seq > 0 ? (
                              <span className="ml-1 text-[11px] text-ink-faint">（同名 {r.seq + 1}）</span>
                            ) : null}
                          </td>
                          <td className="tnum px-2 py-2 text-ink-sub">{r.seat || "—"}</td>
                          <td className="px-2 py-2">
                            {r.registered ? (
                              <Badge tone="ok">已登记</Badge>
                            ) : (
                              <Badge tone="warn">未登记</Badge>
                            )}
                          </td>
                          <td className="px-2 py-2 text-right whitespace-nowrap">
                            <button type="button" className="text-ink-sub hover:text-ink" onClick={() => startEdit(r)}>
                              改
                            </button>
                            {confirmId === r.id ? (
                              <button type="button"
                                className="ml-3 font-medium text-danger disabled:cursor-not-allowed disabled:opacity-55"
                                disabled={!!busy}
                                onClick={() => void remove(r.id)}
                                onBlur={() => { if (!busy) setConfirmId(0); }}
                              >
                                {busy === "remove" ? "删除中…" : "确认删?"}
                              </button>
                            ) : (
                              <button type="button"
                                className="ml-3 text-ink-faint hover:text-danger disabled:cursor-not-allowed disabled:opacity-55"
                                disabled={!!busy}
                                onClick={() => setConfirmId(r.id)}
                              >
                                删
                              </button>
                            )}
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {shown.length > 300 ? (
              <div className="border-t border-line px-4 py-2 text-[11px] text-ink-faint">
                共 {shown.length} 人，这里只列出前 300 人 —— 用上面的班级筛选看具体的班。
              </div>
            ) : null}
          </div>

          {/* 孤儿：已经上报过但不在名单里 */}
          {orphans.length > 0 ? (
            <div className="border-t border-line bg-warn-soft/30 px-4 py-2">
              <div className="mb-1 text-[12px] font-medium text-warn">
                未在名单的自填名（{orphans.length}）— 学生已经用这个名字上报过
              </div>
              <div className="flex flex-wrap gap-1.5">
                {orphans.map((o) => (
                  <span
                    key={`${o.klass}-${o.student}`}
                    className="inline-flex items-center gap-1 rounded-full border border-warn/30 bg-card px-2 py-0.5 text-[12px]"
                  >
                    <span className="tnum text-ink-faint">{o.klass}</span>
                    {o.student}
                    <button type="button"
                      className="ml-0.5 text-brand-dark hover:underline disabled:cursor-not-allowed disabled:opacity-55"
                      disabled={!!busy}
                      onClick={() => void adopt(o)}
                    >
                      {busy === "adopt" ? "加入中…" : "加进名单"}
                    </button>
                  </span>
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      </div>

      {/* ---------- 一键清空名单（换学期用）---------- */}
      {clearOpen ? (
        <Modal
          size="S"
          title="清空名单"
          subtitle={
            effKlass
              ? `将删除 ${effKlass} 班全部 ${shown.length} 条名单记录`
              : `当前是「全部班级」视图，将删除 ${
                  new Set(shown.map((r) => r.klass)).size
                } 个班共 ${shown.length} 条名单记录`
          }
          onClose={() => {
            if (!clearBusy) setClearOpen(false);
          }}
          footer={
            <>
              <Button
                size="sm"
                variant="secondary"
                disabled={clearBusy}
                onClick={() => setClearOpen(false)}
              >
                取消
              </Button>
              <Button
                size="sm"
                variant="danger"
                className="ml-auto"
                loading={clearBusy}
                disabled={clearText.trim() !== "清空"}
                onClick={() => void doClear()}
              >
                确认清空
              </Button>
            </>
          }
        >
          <div className="space-y-3 text-[12.5px] leading-5 text-ink">
            <div className="rounded-[8px] border border-danger/30 bg-danger-soft/30 px-3 py-2">
              <b>只删名单，不删成绩</b>：学情、错题、宠物都保留。
              座位表会跟着作废（名单没了，座位也就没主人了）。
            </div>
            <div>
              清空前会自动把要删的 {shown.length} 人导出到数据目录的
              <code className="mx-1 rounded bg-card-alt px-1 py-0.5 text-[11.5px]">名单备份\</code>
              文件夹，删错了能照着回填。
            </div>
            <label className="block">
              <div className="mb-1 text-ink-faint">
                请在下面输入「清空」两个字（防止手滑点中）：
              </div>
              <TextInput
                value={clearText}
                onChange={setClearText}
                placeholder="清空"
                ariaLabel="输入「清空」两个字以确认"
              />
            </label>
          </div>
        </Modal>
      ) : null}

      {/* ---------- 未登记名单（6.2.3）---------- */}
      {missOpen ? (
        <Modal
          size="M"
          title={effKlass ? `${effKlass} 班 · 本堂未登记名单` : "全部班级 · 本堂未登记名单"}
          subtitle={
            stat.miss === 0
              ? `名单共 ${stat.total} 人，本堂课已全部登记。`
              : `名单共 ${stat.total} 人，还有 ${stat.miss} 人本堂课没登记（学生端没连上教师机，也没交过卷）。`
          }
          onClose={() => setMissOpen(false)}
          footer={
            <>
              <Button size="sm" variant="secondary" loading={missBusy} onClick={() => void refreshMiss()}>
                刷新
              </Button>
              <Button size="sm" variant="primary" className="ml-auto" onClick={() => setMissOpen(false)}>
                关闭
              </Button>
            </>
          }
        >
          {missGroups.length === 0 ? (
            <div className="py-8 text-center text-[13px] text-ink-faint">
              {stat.total === 0 ? "还没有名单，先导入名单再对。" : "本堂课名单里的人都已登记。"}
            </div>
          ) : (
            <div className="space-y-3.5">
              {missGroups.map((g) => (
                <div key={g.klass || "(空)"}>
                  <div className="mb-1.5 flex items-baseline gap-2 text-[12px]">
                    <span className="font-semibold text-ink">{g.klass} 班</span>
                    <span className="text-ink-faint">未登记 {g.rows.length} 人</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {g.rows.map((r) => (
                      <span
                        key={r.id}
                        className="inline-flex items-center gap-1 rounded-full border border-warn/30 bg-warn-soft/40 px-2.5 py-0.5 text-[12px] leading-5"
                      >
                        {String(r.seat || "").trim() ? (
                          <span className="tnum text-ink-faint">{String(r.seat).trim()} 号</span>
                        ) : null}
                        <span className="font-medium text-ink">{r.student}</span>
                        {r.seq > 0 ? (
                          <span className="text-[11px] text-ink-faint">同名{r.seq + 1}</span>
                        ) : null}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Modal>
      ) : null}
    </div>
  );
}

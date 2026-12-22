/* 学生详情抽屉（矩阵 C08 基础信息与最近提交 / C09 呼叫操作 / C10 求助红条）。
 *
 * 3.x 的 _open_drawer：右侧滑出的面板，双击学生卡才出现。
 * 里面能改姓名班级、看最近 1~12 条提交、看薄弱考点，
 * 以及**点名提问 / 发指导 / 回复 / 忽略 / 标记已处理**这排呼叫按钮。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useDraft } from "@/components/ui/feedback";
import { Badge, Button, TextArea, TextInput } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { TeacherCall, TeacherStudent, TeacherStudentDetail, DiagnosisStudent } from "@/lib/apiTeacher";

export default function StudentDrawer({
  student,
  call,
  onClose,
  onChanged,
  flash,
  initialTab = "档案",
}: {
  student: TeacherStudent;
  call?: TeacherCall;
  onClose: () => void;
  onChanged: () => void;
  flash: (msg: string) => void;
  /** 5.0.0：从学情页下钻时直接落「学情」tab（其它入口仍是档案） */
  initialTab?: "档案" | "学情";
}) {
  const [detail, setDetail] = useState<TeacherStudentDetail | null>(null);
  /* 2026-11-12：改名 / 指导文本的草稿自动保存，关掉抽屉下次接着写 */
  const [draft, setDraft, clearDraft] = useDraft("student-drawer", {
    name: student.student,
    klass: student.klass,
    text: "",
  });
  const name = draft.name;
  const klass = draft.klass;
  const text = draft.text;
  const setName = (v: string) => setDraft((d) => ({ ...d, name: v }));
  const setKlass = (v: string) => setDraft((d) => ({ ...d, klass: v }));
  const setText = (v: string) => setDraft((d) => ({ ...d, text: v }));
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const d = await teacherApi.student(student.student, {
        klass: student.klass || undefined,
      });
      setDetail(d);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到学生详情");
    }
  }, [student.student, student.klass]);

  /* 首次挂载保留草稿；只有「切到另一个学生」才把姓名/班级重置成新学生的值，
     避免 A 同学填的草稿出现在 B 同学的抽屉里。 */
  const drawerKey = useRef(`${student.klass}|${student.student}`);
  useEffect(() => {
    const key = `${student.klass}|${student.student}`;
    if (drawerKey.current !== key) {
      drawerKey.current = key;
      setDraft({ name: student.student, klass: student.klass, text: "" });
    }
    setErr(null);
    void load();
  }, [student, load, setDraft]);

  const doCall = async (
    kind: "ask" | "note" | "reply" | "done" | "ignore" | "close",
  ) => {
    if ((kind === "note" || kind === "reply") && !text.trim()) {
      setErr("内容不能为空。");
      return;
    }
    setBusy(kind);
    setErr(null);
    try {
      const r = await teacherApi.call(kind, {
        klass: student.klass,
        student: student.student,
        text: text.trim() || undefined,
        host: student.host || undefined,
      });
      flash(r.message || "已发送");
      setText("");
      onChanged();
      void load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "操作失败");
    } finally {
      setBusy("");
    }
  };

  const doRename = async () => {
    if (!name.trim() || !klass.trim()) {
      setErr("姓名和班级都不能为空。");
      return;
    }
    setBusy("rename");
    setErr(null);
    try {
      const r = await teacherApi.rename(student.student, name.trim(), klass.trim());
      flash(r.message || "已改名");
      clearDraft();
      onChanged();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "改名失败");
    } finally {
      setBusy("");
    }
  };

  /* 求助状态（红条）*/
  const helping = call && call.src === "student" && call.kind === "help" && call.state === "open";
  const calling = call && call.src === "teacher";
  const full = student.lastTotal > 0 && student.lastScore >= student.lastTotal;

  /* 关闭：先播 180ms 退场再真正卸载（定稿 T03「关闭退场 180ms」）。
     ★ 打开是有动效、关闭却"啪"地消失，落差很明显；这里只多等 180ms，
       老师点关闭后不会觉得卡（比动画本身还短）。 */
  const [closing, setClosing] = useState(false);
  /* ★ 4.3.4 抽屉加「学情」tab：个人纵向报告（时间轴 + 成长 + 顽固点 + 建议）。 */
  const [tab, setTab] = useState<"档案" | "学情">(initialTab);
  const close = useCallback(() => {
    if (closing) return;
    const reduced =
      typeof window !== "undefined" &&
      !!window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      onClose();
      return;
    }
    setClosing(true);
    window.setTimeout(onClose, 180);
  }, [closing, onClose]);

  /* Esc 关闭（面板常驻全屏，没有 Esc 老师只能去点遮罩） */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  return (
    <>
      {/* 遮罩：点外面关闭（淡入 240ms / 淡出 180ms） */}
      <div
        onClick={close}
        className={cn(
          "fixed inset-0 z-[var(--z-drawer-mask)] scrim-base",
          closing ? "anim-mask-out" : "anim-mask-in",
        )}
        aria-hidden
      />

      <aside
        className={cn(
          "fixed top-0 right-0 z-[var(--z-drawer)] flex h-full w-[420px] flex-col border-l border-line bg-card shadow-[-8px_0_24px_rgba(27,34,51,.10)]",
          closing ? "anim-drawer-out" : "anim-drawer-in",
        )}
      >
        {/* 头部 */}
        <header className="flex items-center gap-2 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="truncate text-[15px] font-semibold">{student.student}</span>
              <Badge tone={student.online ? "ok" : "muted"}>
                {student.online ? "在线" : "离线"}
              </Badge>
              {helping ? <Badge tone="danger">求指教</Badge> : null}
            </div>
            <div className="mt-0.5 truncate text-[12px] text-ink-faint">
              {student.klass} 班 · {student.host || "未知机位"} · {student.ip}
            </div>
          </div>
          <button type="button"
            onClick={close}
            title="关闭（Esc）"
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] text-ink-faint hover:bg-card-alt hover:text-ink"
          >
            ✕
          </button>
        </header>

        <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {/* ★ 4.3.4 抽屉标签页：档案（原有）/ 学情（个人纵向报告） */}
          <div className="mb-3 flex gap-1 border-b border-line">
            {([
              ["档案", "档案（基础信息 / 呼叫 / 最近提交 / 薄弱考点）"],
              ["学情", "个人纵向学情：时间轴 + 成长 + 顽固点（跨课堂追踪）"],
            ] as const).map(([k, title]) => (
              <button
                key={k}
                type="button"
                title={title}
                onClick={() => setTab(k)}
                className={cn(
                  "-mb-px border-b-2 px-3 py-1.5 text-[12px] transition-colors",
                  tab === k
                    ? "border-brand font-medium text-brand-dark"
                    : "border-transparent text-ink-sub hover:text-ink",
                )}
              >
                {k}
              </button>
            ))}
          </div>

          {err ? (
            <div className="mb-3 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[12px] text-danger">
              {err}
            </div>
          ) : null}

          {tab === "档案" ? (
            <>
              {/* 求助红条（C10）*/}
          {helping ? (
            <div className="mb-3 rounded-[8px] border border-danger/30 bg-danger-soft px-3 py-2">
              <div className="text-[12px] font-medium text-danger">
                该生正在求指教
                {call?.qid ? `（第 ${call.qid} 题）` : ""}
              </div>
              {call?.text ? (
                <div className="mt-1 text-[12px] text-ink-sub">{call.text}</div>
              ) : null}
            </div>
          ) : null}

          {/* 呼叫状态 */}
          {calling ? (
            <div className="mb-3 rounded-[8px] border border-warn/30 bg-warn-soft px-3 py-2 text-[12px] text-warn">
              已向该生发出「{call?.kind === "ask" ? "点名提问" : call?.kind === "note" ? "指导" : "回复"}」
              {call?.state === "pending" ? "，等他取走" : "，他已看到"}
              {call?.state === "done" ? "，他已完成" : ""}
            </div>
          ) : null}

          {/* 基础信息（C08：可改）*/}
          <section className="mb-4">
            <div className="mb-2 text-[13px] font-semibold">基础信息</div>
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <span className="w-[52px] shrink-0 text-[12px] text-ink-sub">班级</span>
                <TextInput value={klass} onChange={setKlass} className="w-[120px]" ariaLabel="学生班级" title="学生班级" />
              </div>
              <div className="flex items-center gap-2">
                <span className="w-[52px] shrink-0 text-[12px] text-ink-sub">姓名</span>
                <TextInput value={name} onChange={setName} className="w-[160px]" ariaLabel="学生姓名" title="学生姓名" />
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => void doRename()}
                  disabled={busy === "rename"}
                  title="改名后，教师端的名单与统计按新名字走"
                >
                  保存
                </Button>
              </div>
            </div>
            <div className="mt-2 flex items-center gap-3 text-[12px] text-ink-sub">
              <span className="tnum">交卷 {student.count} 次</span>
              <span className="tnum">得分率 {Math.round(student.rate * 100)}%</span>
              <span className="tnum">总用时 {fmtDur(student.seconds)}</span>
            </div>
          </section>

          {/* 呼叫操作（C09）*/}
          <section className="mb-4">
            <div className="mb-2 text-[13px] font-semibold">呼叫操作</div>
            <div className="mb-2 flex flex-wrap gap-1.5">
              <Button
                size="sm"
                variant="primary"
                onClick={() => void doCall("ask")}
                disabled={busy !== ""}
                title="点名提问：学生端会弹出必答窗口，他必须回应"
              >
                点名提问
              </Button>
              <Button
                size="sm"
                variant="warn"
                onClick={() => void doCall("note")}
                disabled={busy !== "" || !text.trim()}
                title="发一条指导：学生端弹窗展示，他点「知道了」即可"
              >
                发送指导
              </Button>
              {helping ? (
                <>
                  <Button
                    size="sm"
                    variant="ok"
                    onClick={() => void doCall("reply")}
                    disabled={busy !== "" || !text.trim()}
                    title="回复学生的求助"
                  >
                    回复求助
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void doCall("done")}
                    disabled={busy !== ""}
                    title="标记已处理：收掉学生的求助，不回复"
                  >
                    标记已处理
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => void doCall("ignore")}
                    disabled={busy !== ""}
                    title="忽略这次求助"
                  >
                    忽略
                  </Button>
                </>
              ) : null}
              {calling ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => void doCall("close")}
                  disabled={busy !== ""}
                  title="结束这次呼叫：学生端的窗口会退出"
                >
                  结束呼叫
                </Button>
              ) : null}
            </div>
            <TextArea
              value={text}
              onChange={setText}
              rows={3}
              placeholder="要发给该生的话（指导与回复需要填内容）"
            />
          </section>

          {/* 最近提交（C08：1~12 条）*/}
          <section className="mb-4">
            <div className="mb-2 text-[13px] font-semibold">
              最近提交
              {detail && detail.records.length > 0 ? (
                <span className="ml-1.5 text-[12px] font-normal text-ink-faint">
                  共 {detail.records.length} 条
                </span>
              ) : null}
            </div>
            {!detail ? (
              <div className="py-3 text-[12px] text-ink-faint">读取中…</div>
            ) : detail.records.length === 0 ? (
              <div className="py-3 text-[12px] text-ink-faint">
                该生还没有交过卷。做完题点「评分上报」后会出现在这里。
              </div>
            ) : (
              <div className="divide-y divide-line">
                {detail.records.slice(0, 12).map((r, i) => (
                  <div key={`${r.qid}-${r.ts}-${i}`} className="flex items-center gap-2 py-1.5">
                    <span className="tnum w-[62px] shrink-0 text-[12px] text-ink-faint">
                      {r.qid}
                    </span>
                    <span className="w-[52px] shrink-0 text-[12px] text-ink-sub">
                      {r.subject}
                    </span>
                    {/* ★ 7.0.1 课堂 Beta：这条是看过操作提示做出来的。
                        只标在记录行上，不去改分数——提示本身不是错，
                        老师要的是"这道满分是点出来的"这条信息。 */}
                    {r.hintUsed ? (
                      <span
                        title="这次作答打开过操作提示（不计彩蛋、不给星）"
                        className="shrink-0 rounded-[6px] bg-warn-soft px-1 text-[10px] font-semibold leading-[14px] text-warn"
                      >
                        提示
                      </span>
                    ) : null}
                    <span
                      className={cn(
                        "tnum ml-auto text-[13px] font-medium",
                        r.total > 0 && r.score >= r.total ? "text-ok" : "",
                      )}
                    >
                      {r.score}
                      <span className="text-[11px] font-normal text-ink-faint">/{r.total}</span>
                    </span>
                    <span className="tnum w-9 shrink-0 text-right text-[11px] text-ink-faint">
                      {fmtDur(r.seconds)}
                    </span>
                    <span className="tnum w-12 shrink-0 text-right text-[11px] text-ink-faint">
                      {fmtTime(r.ts)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* 薄弱考点 */}
          <section>
            <div className="mb-2 text-[13px] font-semibold">薄弱考点</div>
            {!detail ? (
              <div className="py-3 text-[12px] text-ink-faint">读取中…</div>
            ) : detail.weak.length === 0 ? (
              <div className="py-3 text-[12px] text-ink-faint">
                暂时没有明显的失分点。做过几道题之后这里会列出最常错的操作。
              </div>
            ) : (
              <div className="space-y-1.5">
                {detail.weak.slice(0, 8).map((w) => (
                  <div
                    key={`${w.qid}-${w.sub ?? "-"}-${w.op}`}
                    className="flex items-center gap-2 rounded-[8px] bg-card-alt px-2.5 py-1.5"
                  >
                    {/* ★ 后端给的是 {qid, sub, op, label, cnt}；
                        以前这里读 w.desc / w.n（根本不存在的字段），
                        整行就成了"空白 + ×" —— 2026-11 修。 */}
                    <span className="tnum shrink-0 text-[11px] text-ink-faint">
                      {w.qid}
                    </span>
                    {w.sub != null && (
                      <span className="shrink-0 text-[11px] text-ink-faint">
                        第{w.sub}小题
                      </span>
                    )}
                    <span
                      className="min-w-0 flex-1 truncate text-[12px]"
                      title={w.label || w.op}
                    >
                      {w.label || w.op}
                    </span>
                    <span className="tnum shrink-0 text-[12px] text-danger">
                      ×{w.cnt}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
            </>
          ) : (
            <StudentReport student={student} />
          )}
        </div>
      </aside>
    </>
  );
}

/* ★ 6.3.1：掌握度显示夹紧到 [0,1]——旧版后端权重算错过，曾出现 1114% 这种
 * 溢出值；前端兜底后进度条与数字都不再越界。 */
function rateNum(r: number): number {
  if (!Number.isFinite(r)) return 0;
  return Math.round(Math.max(0, Math.min(1, r)) * 100);
}

function ratePct(r: number): string {
  return `${rateNum(r)}%`;
}

/* ★ 4.3.4 个人纵向学情报告（抽屉「学情」tab）。
 *
 * 数据来自 /api/teacher/diagnosis/student：时间轴 + 各模块掌握度 + 顽固点 +
 * 成长轨迹 + 干预建议。强调「成长」而非低分，是后进生转化的心理抓手。
 * 「导出反馈」生成一份本地学情单（仅教师端，不联网）。 */
function StudentReport({ student }: { student: TeacherStudent }) {
  const [rep, setRep] = useState<DiagnosisStudent | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  /* ★ 5.0.0：时间轴默认按堂课（回应「同班不同课」），可切回按天。 */
  const [axis, setAxis] = useState<"lesson" | "day">("lesson");

  const load = useCallback(async () => {
    try {
      const r = await teacherApi.diagnosisStudent(student.klass, student.student);
      setRep(r);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到个人学情");
    } finally {
      setLoading(false);
    }
  }, [student.klass, student.student]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  const levelTone = (lv: string): "danger" | "warn" | "ok" => {
    if (lv === "red") return "danger";
    if (lv === "amber") return "warn";
    return "ok";
  };

  const overallLevel = rep
    ? rep.overall_now == null
      ? "amber"
      : rep.overall_now < 0.5
        ? "red"
        : rep.overall_now < 0.8
          ? "amber"
          : "green"
    : "amber";

  const exportFeedback = () => {
    if (!rep) return;
    const lines: string[] = [];
    lines.push(`学情单 · ${student.student}（${student.klass}）`);
    lines.push(
      `生成时间：${new Date().toLocaleString("zh-CN")}`,
    );
    lines.push("");
    lines.push(
      `本学期综合掌握度：${rep.overall_now == null ? "—" : Math.round(rep.overall_now * 100) + "%"}`,
    );
    if (rep.lesson_count != null) {
      const days = rep.first_ts && rep.last_ts
        ? Math.max(1, Math.ceil((rep.last_ts - rep.first_ts) / 86400))
        : 0;
      lines.push(
        `覆盖课次：${rep.lesson_count} 堂课` + (days ? ` · 跨度 ${days} 天` : ""),
      );
    }
    if (rep.growth != null) {
      lines.push(
        `较早期：${rep.overall_before == null ? "—" : Math.round(rep.overall_before * 100) + "%"}（成长 ${rep.growth >= 0 ? "+" : ""}${Math.round(rep.growth * 100)}pt）`,
      );
    }
    lines.push("");
    lines.push("—— 各模块掌握度 ——");
    for (const m of rep.modules) {
      lines.push(
        `${m.module}：${ratePct(m.rate)}`
        + (m.stubborn
          ? `（顽固·跨 ${m.err_lessons ?? m.err_days} 堂课仍错）`
          : ""),
      );
    }
    if (rep.stubborn.length) {
      lines.push("");
      lines.push("顽固点（跨堂复现）：" + rep.stubborn.join("、"));
    }
    lines.push("");
    lines.push("建议：" + rep.suggestion);
    const blob = new Blob([lines.join("\n")], {
      type: "text/plain;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `学情单_${student.student}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    setToast("已导出学情单（本地 · 教师端可见）");
    window.setTimeout(() => setToast(null), 4000);
  };

  if (loading) {
    return (
      <div className="py-10 text-center text-[12px] text-ink-faint">读取中…</div>
    );
  }
  if (!rep) {
    return (
      <div className="py-10 text-center text-[12px] text-danger">{err}</div>
    );
  }

  return (
    <div className="space-y-3">
      {toast ? (
        <div className="rounded-[8px] border border-ok/25 bg-ok-soft px-3 py-2 text-[12px] text-ok">
          {toast}
        </div>
      ) : null}

      {/* 掌握度概览 */}
      <div className="rounded-[12px] border border-line bg-card-alt p-3">
        <div className="flex items-end gap-2">
          <span
            className={cn(
              "text-[28px] font-semibold leading-none",
              overallLevel === "red"
                ? "text-danger"
                : overallLevel === "amber"
                  ? "text-warn"
                  : "text-ok",
            )}
          >
            {rep.overall_now == null ? "—" : Math.round(rep.overall_now * 100)}
            <span className="text-[13px] font-normal text-ink-sub">%</span>
          </span>
          <span className="mb-1 text-[12px] text-ink-faint">本学期综合掌握度</span>
          <Badge tone={levelTone(overallLevel)} className="mb-1 ml-auto">
            {overallLevel === "red"
              ? "红层·待转化"
              : overallLevel === "amber"
                ? "黄层·临界"
                : "绿层·达标"}
          </Badge>
        </div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
          <span className="text-ink-sub">
            较早期：
            <b className="text-ink">
              {rep.overall_before == null
                ? "—"
                : Math.round(rep.overall_before * 100) + "%"}
            </b>
          </span>
          <span className="text-ink-sub">
            成长：
            <b className={rep.growth != null && rep.growth >= 0 ? "text-ok" : "text-danger"}>
              {rep.growth == null
                ? "—"
                : `${rep.growth >= 0 ? "+" : ""}${Math.round(rep.growth * 100)}pt`}
            </b>
            {rep.growth == null && rep.timeline.length > 0 ? (
              <span className="ml-1 text-[11px] text-ink-faint">样本不足</span>
            ) : null}
          </span>
          <span className="text-ink-sub">
            顽固点：<b className="text-ink">{rep.stubborn.length}</b>
          </span>
        </div>
      </div>

      {/* 时间轴（按天） */}
      <div className="rounded-[12px] border border-line bg-card p-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[12px] font-semibold">时间轴</span>
          <span className="flex gap-1">
            {(["lesson", "day"] as const).map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setAxis(k)}
                className={cn(
                  "rounded-[8px] px-2 py-0.5 text-[11px]",
                  axis === k ? "bg-brand text-white" : "bg-card-alt text-ink-sub",
                )}
              >
                {k === "lesson" ? "按堂课" : "按天"}
              </button>
            ))}
          </span>
        </div>
        {(axis === "lesson" ? rep.lesson_timeline ?? [] : rep.timeline).length === 0 ? (
          <div className="py-4 text-center text-[12px] text-ink-faint">
            这个学生还没有可追溯的作答记录。
          </div>
        ) : (
          <div className="relative pl-4">
            <span className="absolute left-[5px] top-1 bottom-1 w-px bg-line" />
            {(axis === "lesson" ? rep.lesson_timeline ?? [] : rep.timeline).map((t) => {
              const lv =
                t.rate < 0.5 ? "bg-danger" : t.rate < 0.8 ? "bg-warn" : "bg-ok";
              return (
                <div key={(t as { lesson?: string }).lesson ?? (t as { date: string }).date}
                  className="relative mb-2 flex items-center gap-2">
                  <span
                    className={cn(
                      "absolute -left-[13px] h-[9px] w-[9px] rounded-full ring-2 ring-card",
                      lv,
                    )}
                  />
                  <span className="tnum w-[64px] shrink-0 text-[11px] text-ink-faint">
                    {axis === "lesson"
                      ? new Date((t as { ts: number }).ts * 1000)
                          .toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" })
                      : (t as { date: string }).date.slice(5)}
                  </span>
                  <span className="tnum w-[40px] shrink-0 text-[12px] font-semibold">
                    {ratePct(t.rate)}
                  </span>
                  <span className="text-[11px] text-ink-sub">
                    {t.count} 题
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 模块掌握度 + 顽固点 */}
      <div className="rounded-[12px] border border-line bg-card p-3">
        <div className="mb-2 text-[12px] font-semibold">各模块掌握度</div>
        {rep.modules.length === 0 ? (
          <div className="py-3 text-center text-[12px] text-ink-faint">
            暂无可归因的模块（考点还没映射到能力模块）。
          </div>
        ) : (
          <div className="space-y-1.5">
            {rep.modules.map((m) => (
              <div key={m.module} className="flex items-center gap-2 text-[12px]">
                <span className="min-w-0 flex-1 truncate" title={m.module}>
                  {m.module}
                  {m.stubborn ? (
                    <span className="ml-1 rounded-[8px] bg-danger-soft px-1 py-[1px] text-[11px] text-danger">
                      顽固
                    </span>
                  ) : null}
                </span>
                <span className="h-[6px] w-[70px] shrink-0 overflow-hidden rounded-full bg-line">
                  <span
                    className={cn(
                      "block h-full rounded-full",
                      m.level === "red"
                        ? "bg-danger"
                        : m.level === "amber"
                          ? "bg-warn"
                          : "bg-ok",
                    )}
                    style={{ width: `${rateNum(m.rate)}%` }}
                  />
                </span>
                <span
                  className={cn(
                    "tnum w-[40px] shrink-0 text-right font-semibold",
                    m.level === "red"
                      ? "text-danger"
                      : m.level === "amber"
                        ? "text-warn"
                        : "text-ok",
                  )}
                >
                  {ratePct(m.rate)}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 建议 */}
      <div className="rounded-[12px] border border-brand/20 bg-brand-soft px-3 py-2.5 text-[12px] leading-relaxed text-brand-dark">
        {rep.suggestion}
      </div>

      <div className="flex justify-end">
        <Button size="sm" variant="outline" onClick={exportFeedback}>
          导出反馈（本地学情单）
        </Button>
      </div>
    </div>
  );
}

/** 秒 → 分:秒 */
function fmtDur(sec: number): string {
  if (!sec) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** 时间戳 → HH:MM */
function fmtTime(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

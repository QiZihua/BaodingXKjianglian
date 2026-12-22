/* 奖励礼包 · 教师端（5.2.x）
 *
 * 用户来这里要知道三件事：发给谁、发什么、收到没有。所以整页只有一条动线：
 *   左侧定接收范围 → 右侧写内容并看礼包预览 → 发送 → 底部按批次看送达/拆开。
 *
 * ★ 分组选择复用「分组」页的同一份布局：手动组直接用保存的成员，
 *   自动组按 groupSize / assignMode 现算，和学生在分组视图里看到的一致。
 * ★ 礼包不是直接弹内容：学生端先收到未拆封卡片，点了「拆开礼包」才显示弹层。
 *   教师端这一页只负责写清楚内容与范围，不假装能控制学生什么时候拆。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Card, Select, TextArea, TextInput } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { useToast } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { POLL, usePolling } from "@/lib/poll";
import { seatInfoOf } from "@/components/teacher/students/StuCard";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { petApi } from "@/lib/apiPets";
import type {
  RewardKind,
  RewardScope,
  TeacherRewardItem,
  TeacherRewardTarget,
  TeacherStudent,
} from "@/lib/apiTeacher";
import { buildGroups, type Group } from "@/components/teacher/students/GroupBoard";
import { isHole, keyOf } from "@/components/teacher/students/StuCard";

type Props = {
  students: TeacherStudent[];
  loading: boolean;
  /** 课中是本堂班级，否则是顶栏选中的班级 */
  klass: string;
};

const SCOPES: { key: RewardScope; label: string }[] = [
  { key: "students", label: "部分学生" },
  { key: "groups", label: "部分小组" },
  { key: "class", label: "全班" },
];
/* ★ 5.8.0 唯一入口：6 种类型都在**这一页**完成（宠物页的发奖励已移除）。
 *   前两种是居中确认 / 打开链接；四种钱包类先落服务端账，成功才投卡，
 *   学生端收到居中 Toast 显示真实数量，10 秒后自动回执。 */
const KINDS: { key: RewardKind; label: string; hint: string }[] = [
  { key: "text", label: "文字寄语", hint: "学生拆开看到一段话" },
  { key: "url", label: "网址", hint: "点开是局域网小游戏" },
  { key: "points", label: "星尘", hint: "钱包加星，等于课堂积分" },
  { key: "shard", label: "碎片", hint: "攒够可在宠物页兑换" },
  { key: "petEgg", label: "宠物蛋", hint: "去宠物页孵化" },
  { key: "pet", label: "指定宠物", hint: "直接获得这一只" },
];

/** 钱包类（同时进账） */
const WALLET_KINDS: RewardKind[] = ["points", "shard", "petEgg", "pet"];
/** 需要数量的类型 */
const AMOUNT_KINDS: RewardKind[] = ["points", "shard", "petEgg"];
const RARITY_LABEL: Record<string, string> = {
  normal: "普通", rare: "稀有", epic: "史诗", legend: "传说",
};

const URL_RE = /^https?:\/\/\S+$/i;

function fmtTime(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 设计稿里的礼包图形，纯 SVG —— 不引图标库、不用 emoji */
function GiftArt({ small = false }: { small?: boolean }) {
  return (
    <svg
      viewBox="0 0 64 60"
      className={small ? "h-11 w-12 shrink-0" : "h-14 w-16 shrink-0"}
      fill="none"
      aria-hidden
    >
      <path d="M32 20C27 20 19 18 19 11a6 6 0 0 1 12 0c0 4 1 9 1 9Z" fill="var(--brand-soft)" stroke="var(--brand)" strokeWidth="2.2" />
      <path d="M32 20c5 0 13-2 13-9a6 6 0 0 0-12 0c0 4-1 9-1 9Z" fill="var(--brand-soft)" stroke="var(--brand)" strokeWidth="2.2" />
      <rect x="8" y="20" width="48" height="12" rx="3" fill="var(--brand)" />
      <rect x="12" y="30" width="40" height="24" rx="3" fill="var(--brand-dark)" />
      <path d="M29 20h6v34h-6z" fill="#fff" opacity=".9" />
    </svg>
  );
}

function statusOf(x: TeacherRewardItem): { label: string; tone: "brand" | "ok" | "warn" } {
  if (x.opened >= x.targets && x.targets > 0) return { label: "已完成", tone: "ok" };
  if (x.delivered < x.targets) return { label: `${x.targets - x.delivered} 人未上线`, tone: "warn" };
  if (x.opened > 0) return { label: "进行中", tone: "brand" };
  return { label: "已送达", tone: "brand" };
}

export default function RewardPage({
  students, loading, klass, initialStudents,
}: Props & { /** ★ 5.5.3：从学生抽屉/宠物页进来时预选这些人 */
  initialStudents?: string[] }) {
  const toast = useToast();
  const [scope, setScope] = useState<RewardScope>("students");
  const [kind, setKind] = useState<RewardKind>("url");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [groupSel, setGroupSel] = useState<Set<string>>(new Set());
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  /* ★ 5.5.3：数量与宠物改为显式字段（以前让老师往文字框里敲数字） */
  const [amount, setAmount] = useState("1");
  const [petId, setPetId] = useState("");
  const [catalog, setCatalog] = useState<{ id: string; name: string; rarity: string }[]>([]);
  const [touched, setTouched] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [history, setHistory] = useState<TeacherRewardItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [layout, setLayout] = useState<{
    groupSize: number;
    assignMode: "sequential" | "snake";
    groups: Group[];
  }>({ groupSize: 6, assignMode: "snake", groups: [] });

  /* 预选（5.5.3）：从"给学生发奖励"进来时直接勾好，少点两次 */
  const presetApplied = useRef(false);
  /** ★ 7.0.5：本次发送的请求号（失败保留 → 重试复用，避免重复发放） */
  const sendRef = useRef("");
  useEffect(() => {
    if (presetApplied.current || !initialStudents?.length || !students.length) return;
    presetApplied.current = true;
    const want = new Set(initialStudents.map((n) => String(n).trim()).filter(Boolean));
    const keys = students.filter((s) => want.has(s.student)).map(keyOf);
    if (keys.length) {
      setScope("students");
      setSelected(new Set(keys));
    }
  }, [initialStudents, students]);

  const byKey = useMemo(
    () => new Map(students.map((s) => [keyOf(s), s])),
    [students],
  );

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await teacherApi.layout();
        if (!alive) return;
        const l = r.layout;
        const manual = (l?.groups || []).filter(
          (g) => g.manual && g.members.some((m) => !isHole(m) && byKey.has(m)),
        );
        setLayout({
          groupSize: l?.groupSize || 6,
          assignMode: l?.assignMode === "sequential" ? "sequential" : "snake",
          groups: manual.length
            ? manual.map((g) => ({ ...g, members: g.members.filter((m) => !isHole(m)) }))
            : buildGroups(students, l?.groupSize || 6,
                l?.assignMode === "sequential" ? "sequential" : "snake"),
        });
      } catch {
        if (alive) setLayout({
          groupSize: 6, assignMode: "snake",
          groups: buildGroups(students, 6, "snake"),
        });
      }
    })();
    return () => { alive = false; };
  }, [students, byKey]);

  const loadHistory = useCallback(async (silent = false) => {
    if (!silent) setHistoryLoading(true);
    try {
      const r = await teacherApi.rewards(20);
      setHistory(r.items ?? []);
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "读不到发送记录");
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  /* 宠物选择器：只在切到「指定宠物」时才拉目录（60 只，不必常驻） */
  useEffect(() => {
    if (kind !== "pet" || catalog.length) return;
    let alive = true;
    void petApi
      .catalog()
      .then((r) => { if (alive) setCatalog(r.items || []); })
      .catch(() => { /* 拉不到就留空，用户可重开面板 */ });
    return () => { alive = false; };
  }, [kind, catalog.length]);

  usePolling(() => loadHistory(true), POLL.event, { onMount: () => loadHistory() });

  const groups = layout.groups;
  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return students;
    return students.filter((s) => {
      const seat = seatInfoOf(s).text;
      return (
        s.student.toLowerCase().includes(q) ||
        s.host.toLowerCase().includes(q) ||
        // ★ 老师是按座位找人的（"03 号机那个"），机号必须能搜到
        (seat && seat.includes(q))
      );
    });
  }, [students, search]);

  const targets = useMemo<TeacherRewardTarget[]>(() => {
    const keys: string[] = [];
    if (scope === "class") {
      keys.push(...students.map(keyOf));
    } else if (scope === "groups") {
      for (const g of groups) {
        if (groupSel.has(g.id)) keys.push(...g.members);
      }
    } else {
      keys.push(...selected);
    }
    const seen = new Set<string>();
    const out: TeacherRewardTarget[] = [];
    for (const k of keys) {
      if (seen.has(k)) continue;
      const s = byKey.get(k);
      if (!s || isHole(k)) continue;
      seen.add(k);
      out.push({ klass: s.klass, student: s.student });
    }
    return out;
  }, [scope, groups, groupSel, selected, students, byKey]);

  const scopeLabel = useMemo(() => {
    if (scope === "class") return `全班 · ${targets.length} 人`;
    if (scope === "groups") {
      const chosen = groups.filter((g) => groupSel.has(g.id));
      const names = chosen.map((g) => `第 ${groups.indexOf(g) + 1} 组`);
      return `${names.slice(0, 2).join("、") || "未选组"}${names.length > 2 ? ` 等 ${names.length} 组` : ""} · ${targets.length} 人`;
    }
    return `部分学生 · ${targets.length} 人`;
  }, [scope, groups, groupSel, targets.length]);

  const urlOk = kind !== "url" || URL_RE.test(content.trim());
  /* ★ 5.5.3：必填项按类型判断。
     旧版是 `!!content.trim()` 一刀切 —— 钱包类（星/碎片/蛋）正文可以留空，
     但按钮会一直是灰的，老师会以为"这个功能没实装"。 */
  const contentOk = kind === "url" || kind === "text" ? !!content.trim() : true;
  const amountNum = Number(amount);
  const amountOk = !AMOUNT_KINDS.includes(kind)
    || (Number.isInteger(amountNum) && amountNum >= 1 && amountNum <= 1000);
  const petOk = kind !== "pet" || !!petId;
  const canSend = !sending && !loading && targets.length > 0
    && contentOk && urlOk && amountOk && petOk;

  const toggle = (set: Set<string>, key: string, setFn: (s: Set<string>) => void) => {
    const next = new Set(set);
    if (next.has(key)) next.delete(key); else next.add(key);
    setFn(next);
  };

  const send = async () => {
    setTouched(true);
    if (!targets.length) {
      setError("先从左侧选学生、小组或全班。");
      return;
    }
    /* ★ 5.5.3：只有「礼包卡」类（网址 / 文字）才需要正文；
       钱包类要的是数量或宠物，正文可选（可以留一句说明）。 */
    if ((kind === "url" || kind === "text") && !content.trim()) {
      setError(kind === "url" ? "请填要打开的网址。" : "请填奖励文字。");
      return;
    }
    if (!urlOk) {
      setError("网址要以 http:// 或 https:// 开头，且不能有空格。");
      return;
    }
    if (kind === "pet" && !petId.trim()) {
      setError("请先选择要发放的宠物。");
      return;
    }
    if (AMOUNT_KINDS.includes(kind)) {
      const n = Number(amount);
      if (!Number.isInteger(n) || n < 1 || n > 1000) {
        setError("数量要是 1~1000 的整数。");
        return;
      }
    }
    setSending(true);
    setError("");
    /* ★ 7.0.5：一次"发送"对应一个请求号。发送失败时**保留**它，老师点重试
       还是同一次请求 —— 后端按它派生批次号，钱包不会重复入账、卡片不会重投。
       成功后才换新的，下一次发送才是新批次。 */
    if (!sendRef.current) {
      sendRef.current = `rw-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
    }
    try {
      const r = await teacherApi.rewardSend({
        scope, scopeLabel, targets, kind,
        title: title.trim(),
        content: content.trim() || (kind === "pet" ? petId : ""),
        amount: AMOUNT_KINDS.includes(kind) ? Number(amount) : undefined,
        petId: kind === "pet" ? petId : undefined,
        klass: klass || undefined,
        reqId: sendRef.current,
      });
      sendRef.current = "";
      /* 钱包失败必须让老师看见：以前后端 except 掉，界面上永远显示"已发 N 份" */
      const failed = r.walletFailed || [];
      if (r.duplicate) {
        toast.push({ message: r.message || "这份礼包已经发过了，没有重复发放", tone: "ok" });
      } else if (failed.length) {
        toast.push({
          message: `礼包已发 ${r.sent} 份，但 ${failed.length} 份钱包没到账`,
          detail: failed.slice(0, 3).map((x) => `${x.student}：${x.reason}`).join("；"),
          tone: "danger",
        });
      } else if (r.walletOk) {
        toast.push({
          message: `已发 ${r.sent} 份礼包，钱包同步到账 ${r.walletOk} 份`,
          tone: "ok",
        });
      } else {
        toast.push({ message: r.message || `已写入 ${r.sent} 份礼包`, tone: "ok" });
      }
      await loadHistory(true);
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "礼包没发出去，请重试";
      setError(msg);
      toast.push({ message: msg, tone: "danger" });
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2 rounded-[12px] border border-line bg-card px-4 py-2.5">
        <GiftArt small />
        <div className="min-w-0">
          <div className="text-[13px] font-semibold text-ink">发一份礼包，学生自己拆</div>
          <div className="text-[12px] text-ink-sub">
            先选接收对象，再写内容；文字要学生确认、网址要点开，宠物类先到账再弹提示。
          </div>
        </div>
        <Badge tone="brand" className="ml-auto">
          预览即所得
        </Badge>
      </div>

      {error ? (
        <div className="rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] text-danger">
          {error}
        </div>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(320px,.9fr)]">
        {/* 左：接收对象 */}
        <Card className="min-w-0">
          <div className="flex items-center gap-3 border-b border-line bg-card-alt px-4 py-3">
            <h2 className="text-[13px] font-semibold text-ink">接收对象</h2>
            <div className="flex flex-wrap items-center gap-1 rounded-[8px] border border-line bg-card p-0.5">
              {SCOPES.map((s) => (
                <button
                  key={s.key}
                  type="button"
                  onClick={() => {
                    setScope(s.key);
                    setError("");
                  }}
                  className={cn(
                    "rounded-[8px] px-2.5 py-1 text-[12px] transition-colors dur-fast",
                    scope === s.key
                      ? "bg-brand font-medium text-white"
                      : "text-ink-sub hover:text-ink",
                  )}
                >
                  {s.label}
                </button>
              ))}
            </div>
            <span className="ml-auto text-[12px] text-ink-sub">
              已选 <b className="tnum text-brand-dark">{targets.length}</b> 人
            </span>
          </div>

          <div className="p-4">
            {loading ? (
              <div className="flex flex-col gap-2">
                {[0, 1, 2, 3].map((i) => (
                  <div key={i} className="h-8 animate-pulse rounded-[8px] bg-card-alt" />
                ))}
                <div className="pt-2 text-[12px] text-ink-faint">正在读取学生名单…</div>
              </div>
            ) : students.length === 0 ? (
              <Empty
                compact
                title="还没有学生登记"
                hint="学生端连上教师机后会出现在这里；也可以先上「学生」页确认班级。"
              />
            ) : scope === "class" ? (
              <div className="rounded-[12px] border border-brand/30 bg-brand-soft px-4 py-5">
                <div className="tnum text-[28px] font-bold leading-none text-brand-dark">
                  {targets.length}
                </div>
                <div className="mt-2 text-[13px] text-ink">
                  全班都会收到这份礼包
                </div>
                <div className="mt-1 text-[12px] text-ink-sub">
                  课中按本堂班级锁定；离线学生上线后仍会收到。
                </div>
              </div>
            ) : scope === "groups" ? (
              <div className="flex flex-col gap-3">
                <div className="text-[12px] text-ink-sub">
                  沿用「分组」页保存的分组；空座位不收礼包。
                </div>
                {groups.length === 0 ? (
                  <Empty compact title="还没有分组" hint="请先到「分组」页分好组。" />
                ) : (
                  <div className="grid gap-2 sm:grid-cols-2">
                    {groups.map((g, i) => {
                      const on = groupSel.has(g.id);
                      const names = g.members
                        .map((k) => byKey.get(k)?.student)
                        .filter(Boolean)
                        .slice(0, 4)
                        .join("、");
                      return (
                        <button
                          key={g.id}
                          type="button"
                          onClick={() => toggle(groupSel, g.id, setGroupSel)}
                          className={cn(
                            "rounded-[12px] border px-3 py-2 text-left transition-colors dur-fast",
                            on
                              ? "border-brand bg-brand-soft"
                              : "border-line bg-card hover:border-brand/40",
                          )}
                        >
                          <div className="flex items-center gap-2 text-[12px] font-semibold text-ink">
                            <span
                              className={cn(
                                "grid h-3.5 w-3.5 place-items-center rounded-[8px] border",
                                on ? "border-brand bg-brand" : "border-line-strong",
                              )}
                            >
                              {on ? (
                                <svg viewBox="0 0 10 10" className="h-2.5 w-2.5" fill="none" stroke="#fff" strokeWidth="1.6">
                                  <path d="M2 5.2l2 2 4-4.4" />
                                </svg>
                              ) : null}
                            </span>
                            第 {i + 1} 组
                            <span className="tnum ml-auto text-[11px] font-normal text-ink-sub">
                              {g.members.length} 人
                            </span>
                          </div>
                          <div className="mt-1 truncate text-[11px] text-ink-faint">
                            {names}{g.members.length > 4 ? "…" : ""}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                <TextInput
                  value={search}
                  onChange={setSearch}
                  placeholder="搜索姓名 / 机号"
                  ariaLabel="搜索接收学生"
                  className="w-full"
                />
                <div className="thin-scroll grid max-h-[260px] grid-cols-2 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-3">
                  {visible.map((s) => {
                    const key = keyOf(s);
                    const on = selected.has(key);
                    return (
                      <button
                        key={key}
                        type="button"
                        onClick={() => toggle(selected, key, setSelected)}
                        className={cn(
                          "flex min-w-0 items-center gap-2 rounded-[8px] border px-2.5 py-1.5 text-left text-[12px] transition-colors dur-fast",
                          on
                            ? "border-brand bg-brand-soft text-brand-dark"
                            : "border-line bg-card text-ink-sub hover:border-brand/40",
                        )}
                      >
                        <span
                          className={cn(
                            "grid h-3.5 w-3.5 shrink-0 place-items-center rounded-[8px] border",
                            on ? "border-brand bg-brand" : "border-line-strong",
                          )}
                        >
                          {on ? (
                            <svg viewBox="0 0 10 10" className="h-2.5 w-2.5" fill="none" stroke="#fff" strokeWidth="1.6">
                              <path d="M2 5.2l2 2 4-4.4" />
                            </svg>
                          ) : null}
                        </span>
                        <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", s.online ? "bg-ok" : "bg-ink-faint")} />
                        {/* ★ 5.5.0：原来显示计算机名（pc-114），老师要按座位找人还得换算；
                            改成「机号 + 姓名」，与卡片、呼叫窗、抽屉同一口径。 */}
                        <span className="tnum shrink-0 rounded-[8px] bg-card-alt px-1 text-[11px] text-ink-sub">
                          {seatInfoOf(s).text || "—"}
                        </span>
                        <span className="truncate">{s.student}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3 text-[12px] text-ink-faint">
              {scope === "students" ? (
                <>
                  <Button size="sm" variant="ghost" onClick={() => setSelected(new Set(visible.map(keyOf)))}>
                    全选
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
                    清空
                  </Button>
                </>
              ) : scope === "groups" ? (
                <>
                  <Button size="sm" variant="ghost" onClick={() => setGroupSel(new Set(groups.map((g) => g.id)))}>
                    全选
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setGroupSel(new Set())}>
                    清空
                  </Button>
                </>
              ) : null}
              <span>
                离线学生仍会写入待收，上线后由学生端轮询取走。
              </span>
            </div>
          </div>
        </Card>

        {/* 右：奖励内容 + 预览 + 发送 */}
        <Card className="min-w-0">
          <div className="flex items-center gap-3 border-b border-line bg-card-alt px-4 py-3">
            <h2 className="text-[13px] font-semibold text-ink">奖励内容</h2>
            <div className="flex flex-wrap items-center gap-1 rounded-[8px] border border-line bg-card p-0.5">
              {KINDS.map((k) => (
                <button
                  key={k.key}
                  type="button"
                  onClick={() => {
                    setKind(k.key);
                    setError("");
                    setTouched(false);
                  }}
                  title={k.hint}
                  className={cn(
                    "whitespace-nowrap rounded-[8px] px-2 py-1 text-[12px] transition-colors dur-fast",
                    kind === k.key
                      ? "bg-brand font-medium text-white"
                      : "text-ink-sub hover:text-ink",
                  )}
                >
                  {k.label}
                </button>
              ))}
            </div>
          </div>

          <div className="p-4">
            <div className="mb-3">
              <label className="mb-1.5 block text-[12px] text-ink-sub">
                礼包标题 <span className="text-ink-faint">（可留空，默认「老师送来的奖励」）</span>
              </label>
              <TextInput
                value={title}
                onChange={setTitle}
                placeholder="课堂小游戏：闪电口算"
                ariaLabel="礼包标题（可留空）"
                className="w-full"
              />
            </div>

            {kind === "url" ? (
              <div className="mb-3">
                <label className="mb-1.5 block text-[12px] text-ink-sub">
                  网址 <span className="text-danger">*</span>
                </label>
                <TextInput
                  value={content}
                  onChange={setContent}
                  placeholder="http://192.168.1.8:8787/math-race"
                  ariaLabel="奖励网址（必填）"
                  required
                  invalid={touched && !urlOk}
                  ariaDescribedBy={touched && !urlOk ? "reward-url-error" : undefined}
                  className="w-full"
                />
                <div className="mt-1.5 text-[12px] leading-5 text-ink-faint">
                  只接受 http/https。学生点击后用系统默认浏览器打开局域网小游戏。
                </div>
                {touched && !urlOk ? (
                  <div id="reward-url-error" role="alert" className="mt-1 text-[12px] text-danger">
                    网址要以 http:// 或 https:// 开头，且不能有空格。
                  </div>
                ) : null}
              </div>
            ) : kind === "text" ? (
              <div className="mb-3">
                <label className="mb-1.5 block text-[12px] text-ink-sub">
                  文字内容 <span className="text-danger">*</span>
                </label>
                <TextArea
                  value={content}
                  onChange={setContent}
                  rows={5}
                  placeholder="刚才的操作题步骤很完整，给全班做个示范…"
                  ariaLabel="奖励文字（必填）"
                  required
                  invalid={touched && !content.trim()}
                  ariaDescribedBy={touched && !content.trim() ? "reward-content-error" : undefined}
                />
                {touched && !content.trim() ? (
                  <div id="reward-content-error" role="alert" className="mt-1 text-[12px] text-danger">奖励文字不能为空。</div>
                ) : null}
              </div>
            ) : kind === "pet" ? (
              <div className="mb-3">
                <label className="mb-1.5 block text-[12px] text-ink-sub">
                  选一只宠物 <span className="text-danger">*</span>
                </label>
                <Select
                  value={petId}
                  onChange={setPetId}
                  options={catalog.map((p) => ({
                    value: p.id,
                    label: `${p.name} · ${RARITY_LABEL[p.rarity] || p.rarity}`,
                  }))}
                  className="w-full"
                  ariaLabel="选择要发放的宠物"
                />
                <div className="mt-1.5 text-[12px] leading-5 text-ink-faint">
                  {catalog.length
                    ? `共 ${catalog.length} 只。学生已经在养的同一只会记为发放失败，不会重复获得。`
                    : "正在读取宠物目录…"}
                </div>
              </div>
            ) : (
              /* 数量：星 / 碎片 / 蛋 —— 以前这里是个「文字内容」框，让老师往里敲数字 */
              <div className="mb-3">
                <label className="mb-1.5 block text-[12px] text-ink-sub">
                  发放数量 <span className="text-danger">*</span>
                </label>
                <div className="flex flex-wrap items-center gap-1.5">
                  {[1, 3, 5, 10].map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => setAmount(String(n))}
                      className={cn(
                        "h-8 min-w-[34px] rounded-[8px] border px-2 text-[12px] tnum transition-colors dur-fast",
                        Number(amount) === n
                          ? "border-brand bg-brand-soft font-medium text-brand-dark"
                          : "border-line text-ink-sub hover:border-brand/40",
                      )}
                    >
                      {n}
                    </button>
                  ))}
                  <TextInput
                    value={amount}
                    onChange={setAmount}
                    className="h-8 w-[84px] text-[12px]"
                    ariaLabel="发放数量"
                  />
                  <span className="text-[12px] text-ink-faint">1 ~ 1000</span>
                </div>
                <div className="mt-1.5 text-[12px] leading-5 text-ink-faint">
                  每人加 {amount || "?"} 个，下面是可选的说明文字（学生拆开礼包时一起看到）。
                </div>
                <TextInput
                  value={content}
                  onChange={setContent}
                  placeholder="可选：全班这次都很棒，追加奖励"
                  ariaLabel="可选说明"
                  className="mt-2 w-full"
                />
              </div>
            )}

            <div className="flex items-center gap-3 rounded-[12px] border border-dashed border-line-strong bg-card-alt px-3 py-3">
              <GiftArt />
              <div className="min-w-0">
                <div className="truncate text-[13px] font-semibold text-ink">
                  {title.trim() || "老师送来的奖励"}
                </div>
                <div className="mt-1 break-all text-[12px] leading-5 text-ink-sub">
                  {kind === "url"
                    ? (content.trim() || "还没填网址")
                    : kind === "text"
                      ? (content.trim() || "还没填奖励文字")
                      : kind === "pet"
                        ? (petId
                            ? `获得宠物：${catalog.find((p) => p.id === petId)?.name || petId}`
                            : "还没选宠物")
                        : `每人 ${amount || "?"} 个${KINDS.find((k) => k.key === kind)?.label || ""}${content.trim() ? ` · ${content.trim()}` : ""}`}
                </div>
                <div className="mt-1 text-[11px] text-ink-faint">
                  学生先看到未拆封礼包，点「拆开礼包」后才显示上面这份内容。
                </div>
              </div>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <span className="mr-auto text-[12px] text-ink-faint">
                预览对应 <b className="tnum text-[13px] text-brand-dark">{targets.length}</b> 份礼包
              </span>
              <Button size="sm" variant="outline" onClick={() => {
                setTitle(""); setContent(""); setTouched(false); setError("");
              }}>
                清空内容
              </Button>
              <Button
                size="sm"
                variant="primary"
                loading={sending}
                disabled={!canSend}
                title={
                  !targets.length ? "先从左侧选接收对象"
                    : !contentOk ? (kind === "url" ? "先填要打开的网址" : "先填奖励文字")
                      : !urlOk ? "网址格式不对"
                        : !petOk ? "先选要发放的宠物"
                          : !amountOk ? "数量要是 1~1000 的整数"
                            : "发送礼包"
                }
                onClick={() => void send()}
              >
                {sending ? "发送中…" : "发送礼包"}
              </Button>
            </div>

            <div className="mt-3 flex flex-wrap gap-1.5">
              <Badge tone={targets.length ? "ok" : "warn"}>
                {targets.length ? `范围已确认 · ${targets.length} 人` : "还没选接收对象"}
              </Badge>
              <Badge tone={urlOk ? "brand" : "danger"}>
                {kind === "url" ? (urlOk ? "URL 校验通过" : "URL 不合法") : "文字奖励"}
              </Badge>
              <Badge tone="muted">{scopeLabel}</Badge>
            </div>
          </div>
        </Card>
      </div>

      {/* 发送记录：按批次聚合，状态来自学生回执 */}
      <Card className="min-w-0">
        <div className="flex items-center gap-3 border-b border-line bg-card-alt px-4 py-3">
          <h2 className="text-[13px] font-semibold text-ink">发送记录</h2>
          <span className="text-[12px] text-ink-sub">按批次聚合，拆开状态来自学生回执</span>
          <Button size="sm" variant="ghost" className="ml-auto" loading={historyLoading} disabled={historyLoading} onClick={() => void loadHistory()}>
            刷新
          </Button>
        </div>
        {historyLoading && history.length === 0 ? (
          <div className="p-4 text-[12px] text-ink-faint">正在读取发送记录…</div>
        ) : history.length === 0 ? (
          <Empty
            compact
            title="还没有发过礼包"
            hint="选好接收对象、填好内容后点「发送礼包」，这里就会出现记录。"
          />
        ) : (
          <div className="thin-scroll overflow-x-auto">
            <table className="w-full min-w-[720px] border-collapse text-[12px]">
              <thead>
                <tr className="text-left text-[11px] text-ink-faint">
                  <th className="px-4 py-2 font-medium">时间</th>
                  <th className="px-3 py-2 font-medium">范围</th>
                  <th className="px-3 py-2 font-medium">内容</th>
                  <th className="px-3 py-2 text-right font-medium">目标</th>
                  <th className="px-3 py-2 text-right font-medium">已送达</th>
                  <th className="px-3 py-2 text-right font-medium">已拆开</th>
                  <th className="px-4 py-2 text-right font-medium">状态</th>
                </tr>
              </thead>
              <tbody>
                {history.map((x) => {
                  const st = statusOf(x);
                  return (
                    <tr key={x.batch} className="border-t border-line">
                      <td className="tnum whitespace-nowrap px-4 py-2.5 text-ink-sub">
                        {fmtTime(x.ts)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-ink-sub">
                        {x.scopeLabel || "—"}
                      </td>
                      <td className="max-w-[280px] px-3 py-2.5">
                        <div className="truncate font-medium text-ink" title={x.title}>
                          {x.title}
                        </div>
                        <div className="truncate text-[11px] text-ink-faint" title={x.content}>
                          {x.kind === "url" ? x.content : x.content.slice(0, 40)}
                        </div>
                      </td>
                      <td className="tnum px-3 py-2.5 text-right text-ink-sub">{x.targets}</td>
                      <td className="tnum px-3 py-2.5 text-right text-ink-sub">{x.delivered}</td>
                      <td className="tnum px-3 py-2.5 text-right font-medium text-brand-dark">
                        {x.opened}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5 text-right">
                        <Badge tone={st.tone}>{st.label}</Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

/* 座位表（5.0.7）
 *
 * 口径（用户拍板）：**座位由老师指定**，学生无权自己挑；改完就落库，
 * 下节课默认沿用（座位存在 roster.seat，跟名单一起持久化）。
 * 机号来源维持 IP 末两位 —— 机房每台机器固定 IP，够稳。
 *
 * 为什么是"网格 + 一格一操作"而不是拖拽：机房老师在投影/笔记本上点，
 * 拖拽容易失手（尤其触摸板），一格一格点更可控；真需要挪一排，用
 * 「按名单顺序排座」重排更快。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, Button, Card, Select } from "@/components/ui/kit";
import Empty from "@/components/ui/Empty";
import { Popconfirm, useToast } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { SeatPlan } from "@/lib/apiTeacher";

const COLS = 8;

function pad(n: number) {
  return String(n).padStart(2, "0");
}

function fmtTime(ts: number) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const p = (x: number) => String(x).padStart(2, "0");
  return `${d.getMonth() + 1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 调整方式 → 人话 */
const KIND: Record<string, string> = {
  manual: "手动指定",
  place: "安排座位",
  swap: "互换",
  auto: "一键排座",
  from_online: "按在线回填",
  clear: "清空",
  clear_all: "清空整表",
};

export default function SeatPanel({
  klass,
  onChanged,
}: {
  klass: string;
  onChanged?: () => void;
}) {
  const toast = useToast();
  const [plan, setPlan] = useState<SeatPlan | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [sel, setSel] = useState<string>(""); // 选中的座位号（"07"）
  const [pick, setPick] = useState<string>(""); // 选中格要安排的学生
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    try {
      setPlan(await teacherApi.seatPlan(klass));
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到座位表");
    } finally {
      setLoading(false);
    }
  }, [klass]);

  useEffect(() => {
    setSel("");
    setPick("");
    setLoading(true);
    if (klass) void load();
    else setLoading(false);
  }, [klass, load]);

  const act = async (
    body: Parameters<typeof teacherApi.seatAction>[0],
    okMsg?: string,
  ) => {
    setBusy(body.action);
    try {
      const p = await teacherApi.seatAction(body);
      setPlan(p);
      setSel("");
      setPick("");
      toast.push({ message: okMsg || p.message || "已保存", tone: "ok" });
      onChanged?.();
    } catch (e) {
      toast.push({
        message: e instanceof ApiError ? e.message : "没保存上",
        tone: "warn",
      });
    } finally {
      setBusy("");
    }
  };

  /** 座位总数：人数 + 余量，向上取整到整行；至少 8 个 */
  const total = useMemo(() => {
    const n = plan?.count ?? 0;
    const maxSeat = Object.keys(plan?.bySeat ?? {}).reduce(
      (m, k) => Math.max(m, Number(k) || 0), 0);
    const need = Math.max(n + 4, maxSeat, 32);
    return Math.ceil(need / COLS) * COLS;
  }, [plan]);

  const studentOptions = useMemo(() => {
    if (!plan) return [];
    const seatOfName = (n: string) => plan.byName[n] || "";
    return plan.rows.map((r) => ({
      value: r.student,
      label: seatOfName(r.student) ? `${r.student}（现 ${seatOfName(r.student)} 号）` : r.student,
    }));
  }, [plan]);

  if (!klass) {
    return (
      <Empty
        compact
        title="先选一个班级"
        hint="座位表是按班维护的：在页面顶部选择班级后再排座"
      />
    );
  }
  if (loading) {
    return <div className="py-10 text-center text-[12px] text-ink-faint">正在读取座位表…</div>;
  }
  if (err) {
    return <Empty compact tone="danger" title="读不到座位表" hint={err} />;
  }
  if (!plan || plan.count === 0) {
    return (
      <Empty
        title={`${klass} 班还没有名单`}
        hint="先在「名单」里导入学生，再回来排座位"
      />
    );
  }

  const occ = (seat: string) => plan.bySeat[seat]?.student ?? "";
  const selName = sel ? occ(sel) : "";

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      {/* 工具条 */}
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={plan.seated ? "ok" : "muted"}>
          {klass} 班 · 已排 {plan.seated}/{plan.count}
        </Badge>
        {/* ★ 5.1.4：这三个是**覆盖式**操作。座位一旦排好就长期沿用（只偶尔微调），
            点错一次整张表就重排了 —— 必须二次确认，别让一次误触毁掉一学期的座位。 */}
        <Popconfirm
          title="按名单顺序重排座位？"
          description={
            plan.seated > 0
              ? `会覆盖现有的 ${plan.seated} 个座位（名单先后顺序 → 1 号机起）。`
              : "名单先后顺序 → 1 号机起，逐格填满。"
          }
          okText="重排"
          onConfirm={() => void act({ action: "auto", klass, start: 1 })}
        >
          <Button size="sm" variant="secondary" disabled={!!busy}>
            {busy === "auto" ? "排座中…" : "按名单顺序排座"}
          </Button>
        </Popconfirm>
        <Popconfirm
          title="按当前在线回填座位？"
          description="只按此刻在线的人重排；没在线的人会**失去座位**。平时微调请直接点格子。"
          okText="回填"
          onConfirm={() => void act({ action: "from_online", klass })}
        >
          <Button size="sm" variant="secondary" disabled={!!busy}>
            {busy === "from_online" ? "回填中…" : "按当前在线回填"}
          </Button>
        </Popconfirm>
        <Popconfirm
          title="清空整张座位表？"
          description="只清座位，不动名单；清完可以重新排或逐格安排。"
          okText="清空"
          danger
          onConfirm={() => void act({ action: "clear_all", klass })}
        >
          <Button size="sm" variant="ghost" disabled={!!busy || plan.seated === 0}>
            清空座位表
          </Button>
        </Popconfirm>
        <span className="ml-auto text-[11px] text-ink-faint">
          点一格 → 下面选人「落座」，格子原来有人会自动互换
        </span>
        <span className="text-[11px] text-ink-faint/80">
          · 座位跨课堂保留，每次上课沿用这一张
        </span>
      </div>

      {/* 座位网格 */}
      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto">
        <div
          className="grid gap-1.5"
          style={{ gridTemplateColumns: `repeat(${COLS}, minmax(0, 1fr))` }}
        >
          {Array.from({ length: total }, (_, i) => pad(i + 1)).map((seat) => {
            const who = occ(seat);
            const mine = plan.byName[who] === seat;
            return (
              <button
                key={seat}
                type="button"
                onClick={() => {
                  setSel(seat);
                  setPick(who);
                }}
                className={cn(
                  "flex h-[52px] flex-col justify-center rounded-[8px] border px-1.5 text-left transition-colors",
                  sel === seat
                    ? "border-brand bg-brand-soft ring-2 ring-brand/25"
                    : who
                      ? "border-line bg-card hover:border-brand/40"
                      : "border-dashed border-line bg-card-alt/40 hover:border-brand/40",
                )}
                title={`${seat} 号机${who ? ` · ${who}` : " · 空座"}`}
              >
                <span className="tnum text-[10px] leading-none text-ink-faint">
                  {seat} 号
                </span>
                <span
                  className={cn(
                    "mt-1 truncate text-[12px] leading-tight",
                    who ? "font-medium text-ink" : "text-ink-faint/70",
                  )}
                >
                  {who || "空"}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* 选中格的操作条 */}
      {sel ? (
        <div className="flex flex-wrap items-center gap-2 rounded-[8px] border border-brand/30 bg-brand-soft/50 px-3 py-2">
          <span className="tnum shrink-0 text-[12px] font-semibold">
            {sel} 号机
          </span>
          <span className="shrink-0 text-[12px] text-ink-sub">
            {selName ? `现在是 ${selName}` : "现在空着"}
          </span>
          <Select
            value={pick}
            onChange={setPick}
            options={[{ value: "", label: "选择学生…" }, ...studentOptions]}
            className="w-[180px]"
            ariaLabel={`为 ${sel} 号机选择学生`}
          />
          <Button
            size="sm"
            variant="primary"
            disabled={!pick || busy === "place"}
            onClick={() => void act({ action: "place", klass, seat: sel, student: pick })}
          >
            {busy === "place" ? "保存中…" : "落座"}
          </Button>
          {selName ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy === "clear"}
              onClick={() => void act({ action: "clear", klass, seat: sel })}
            >
              清空这位
            </Button>
          ) : null}
          <Button size="sm" variant="ghost" onClick={() => setSel("")}>
            取消
          </Button>
        </div>
      ) : null}

      {/* 最近调整：用户要的"记录" */}
      {plan.log.length ? (
        <Card className="shrink-0 px-3 py-2">
          <div className="mb-1 text-[11px] font-medium text-ink-sub">最近调整</div>
          <div className="thin-scroll max-h-[92px] space-y-0.5 overflow-y-auto">
            {plan.log.map((l, i) => (
              <div key={i} className="flex items-center gap-2 text-[11px] text-ink-faint">
                <span className="tnum w-[64px] shrink-0">{fmtTime(l.ts)}</span>
                <span className="min-w-0 flex-1 truncate text-ink-sub">
                  {l.student || "—"}
                  {l.from && l.to ? `：${l.from} 号 → ${l.to} 号` : l.to ? `：排到 ${l.to} 号` : ""}
                </span>
                <span className="shrink-0">{KIND[l.kind] || l.kind}</span>
              </div>
            ))}
          </div>
        </Card>
      ) : null}
    </div>
  );
}

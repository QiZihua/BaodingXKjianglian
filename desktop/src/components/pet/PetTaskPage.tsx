/* 学生端宠物 · 任务页（5.6.0）：钱包常驻 + 内核判定的课堂任务卡。 */
import { useEffect, useState } from "react";
import {
  AlertIcon, CheckIcon, ClockIcon, EggIcon, EmptyBoxIcon, ShardIcon, StarIcon, TaskTargetIcon,
} from "@/components/icons";
import { Badge, Button, Card, Progress, Skeleton } from "@/components/ui/kit";
import {
  distanceToBox, isPetOfflineError, petApi, petLockReason, petNum,
  type PetAccessState, type PetState, type PetTask,
} from "@/lib/apiPets";

/** 钱包条：设计稿要求的星 / 碎片 / 蛋 + 距下次抽奖差额。
 *  由 PetDialog 放在页签上方常驻；单独使用本页时也能自己显示。 */
export function PetWalletBar({ state }: { state: PetState | null }) {
  const w = state?.wallet;
  const cfg = state?.config;
  const gap = distanceToBox(w, cfg);
  const pity = petNum(cfg, "pity_draws");
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-[12px] border border-line bg-card-alt px-3 py-2 text-[12px]">
      <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card px-2 py-1"
            title="钱包里的星：每道题全对且出彩蛋 +1，长期保留。与状态栏的「本堂满分 N 轮」不是同一个余额。">
        <StarIcon className="h-3.5 w-3.5 text-coin" />
        <b className="tnum">{w?.points ?? 0}</b><span className="text-ink-sub">星</span>
        <span className="text-[10px] text-ink-faint">长期</span>
      </span>
      <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card px-2 py-1">
        <ShardIcon className="h-3.5 w-3.5 text-rarity-rare" />
        <b className="tnum">{w?.shards ?? 0}</b><span className="text-ink-sub">碎片</span>
      </span>
      <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card px-2 py-1">
        <EggIcon className="h-3.5 w-3.5 text-warn" />
        <b className="tnum">{w?.eggs ?? 0}</b><span className="text-ink-sub">蛋</span>
      </span>
      <span className="ml-auto inline-flex items-center gap-1 rounded-full bg-brand-soft px-2 py-1 text-[11px] text-brand-dark">
        距下次抽奖还差 <b className="tnum">{gap}</b> 星
      </span>
      <Badge tone="warn">保底 {w?.pityCount ?? 0}/{pity}</Badge>
      <span className="text-[11px] text-ink-sub">图鉴 {state?.owned.length ?? 0}/{state?.catalog.length ?? 0}</span>
    </div>
  );
}

type Props = {
  state: PetState | null;
  access?: PetAccessState;
  busy: boolean;
  /** PetDialog 已在页签上方渲染钱包条时传 false，避免重复 */
  showWallet?: boolean;
  onClaim: (taskId: string) => Promise<boolean>;
};

export default function PetTaskPage({
  state, access, busy, showWallet = true, onClaim,
}: Props) {
  const [items, setItems] = useState<PetTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState(false);
  const [claiming, setClaiming] = useState("");

  const load = async () => {
    setLoading(true);
    try {
      const d = await petApi.tasks();
      setItems(d.items || []);
      setError("");
      setOffline(false);
    } catch (e) {
      /* 5.5.2 口径：内核重启期间静默，保留上次内容，不弹打扰提示 */
      if (isPetOfflineError(e)) { setOffline(true); setError(""); }
      else { setError((e as Error).message || "暂时读不到任务"); }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, []);

  const claim = async (id: string) => {
    if (busy || claiming) return;
    setClaiming(id);
    try {
      const ok = await onClaim(id);
      if (ok) await load();
    } finally { setClaiming(""); }
  };

  const lockReason = petLockReason(access, "claim_task");

  return (
    <div>
      {showWallet ? <div className="mb-3"><PetWalletBar state={state} /></div> : null}

      {offline ? (
        <div className="mb-2 flex items-center gap-1.5 rounded-[8px] border border-line bg-card-alt px-3 py-1.5 text-[11px] text-ink-sub">
          <ClockIcon className="h-3.5 w-3.5" />内核正在重启，稍后自动恢复
        </div>
      ) : null}
      {error ? (
        <div className="mb-2 flex flex-wrap items-center gap-2 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-1.5 text-[12px] text-danger">
          <AlertIcon className="h-3.5 w-3.5" />暂时读不到任务 · 保留上次内容
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void load()}>点此重试</Button>
        </div>
      ) : null}

      {loading && !items.length ? (
        <Card className="p-4"><Skeleton lines={4} /></Card>
      ) : !items.length && error ? (
        <Card className="p-8 text-center">
          <AlertIcon className="mx-auto h-8 w-8 text-danger" />
          <div className="mt-2 text-[13px] font-medium">暂时读不到任务</div>
          <div className="mt-1 text-[11px] text-ink-faint">保留上次内容 · 点此重试</div>
        </Card>
      ) : !items.length ? (
        <Card className="p-8 text-center">
          <EmptyBoxIcon className="mx-auto h-8 w-8 text-ink-faint" />
          <div className="mt-2 text-[13px] font-medium">本堂课还没有任务</div>
          <div className="mt-1 text-[11px] text-ink-faint">老师布置后会出现在这里</div>
        </Card>
      ) : (
        <div>
          {items.map((t) => {
            const ready = t.status === "ready";
            const done = t.status === "done";
            const gap = Math.max(0, t.target - t.progress);
            const disabled = done || !ready || busy || !!claiming || !!lockReason;
            const title = lockReason || (done ? "本堂课已领取" : !ready ? `还差 ${gap} 题` : "");
            return (
              <Card
                key={t.id}
                className="mb-2.5 p-3.5"
                {...(ready ? {
                  style: {
                    borderColor: "var(--color-ok)",
                    background: "var(--color-ok-soft)",
                    boxShadow: "0 0 0 3px var(--color-ok-soft)",
                  },
                } : {})}
              >
                <div className="flex items-start gap-2.5">
                  <div className={`grid h-9 w-9 shrink-0 place-items-center rounded-[12px] ${ready ? "bg-card text-ok" : "bg-card-alt text-ink-sub"}`}>
                    {ready ? <CheckIcon className="h-4 w-4" /> : <TaskTargetIcon className="h-4 w-4" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <b className="truncate text-[13px]">{t.title}</b>
                      <Badge tone={ready ? "ok" : done ? "muted" : "brand"}>
                        {ready ? "可领取" : done ? "已领取" : "进行中"}
                      </Badge>
                    </div>
                    <div className="mt-0.5 text-[11px] text-ink-faint">
                      {t.whenText || `已完成 ${t.progress}/${t.target} · 本堂课结束前`}
                    </div>
                  </div>
                </div>

                {t.rewardStars > 0 || t.rewardShards > 0 || t.rewardEggs > 0 ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {t.rewardStars > 0 ? (
                      <span className="inline-flex items-center gap-1 rounded-[8px] bg-card-alt px-2 py-0.5 text-[11px] text-ink-sub">
                        <StarIcon className="h-3.5 w-3.5 text-coin" />星 ×{t.rewardStars}
                      </span>
                    ) : null}
                    {t.rewardShards > 0 ? (
                      <span className="inline-flex items-center gap-1 rounded-[8px] bg-card-alt px-2 py-0.5 text-[11px] text-ink-sub">
                        <ShardIcon className="h-3.5 w-3.5 text-rarity-rare" />碎片 ×{t.rewardShards}
                      </span>
                    ) : null}
                    {t.rewardEggs > 0 ? (
                      <span className="inline-flex items-center gap-1 rounded-[8px] bg-card-alt px-2 py-0.5 text-[11px] text-ink-sub">
                        <EggIcon className="h-3.5 w-3.5 text-warn" />蛋 ×{t.rewardEggs}
                      </span>
                    ) : null}
                  </div>
                ) : null}

                <div className="mt-2.5 flex items-center gap-3">
                  <Progress
                    value={t.target > 0 ? (t.progress / t.target) * 100 : 0}
                    tone={ready || done ? "ok" : "brand"}
                    className="flex-1"
                  />
                  <span className="tnum shrink-0 text-[11px] text-ink-sub">{t.progress}/{t.target}</span>
                  <Button
                    size="sm" variant={ready ? "ok" : "secondary"}
                    disabled={disabled} title={title}
                    loading={claiming === t.id}
                    onClick={() => void claim(t.id)}
                  >
                    {done ? "已领取" : ready ? "领取奖励" : "未达成"}
                  </Button>
                </div>
                {t.hint ? <div className="mt-1.5 text-[11px] text-ink-faint">{t.hint}</div> : null}
              </Card>
            );
          })}
        </div>
      )}

      <div className="mt-3 rounded-[12px] border border-line bg-card-alt px-3 py-2 text-[11px] leading-5 text-ink-sub">
        领取幂等：重复点击只发一次（沿用 pet_grant）；达成由内核判定，前端只呈现状态。任务随下课清空。
      </div>
    </div>
  );
}

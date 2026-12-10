/* 学生端宠物 · 羁绊页（5.6.0）：只呈现激活结果与缺口，不暴露配置公式。 */
import { useEffect, useMemo, useState } from "react";
import {
  AlertIcon, CheckIcon, ClockIcon, EmptyBoxIcon, InfoIcon, LockIcon, StarIcon,
} from "@/components/icons";
import { Badge, Button, Card, Skeleton } from "@/components/ui/kit";
import {
  isPetOfflineError, petApi, type PetBond, type PetState,
} from "@/lib/apiPets";
import { rarityOf } from "@/lib/petRare";

const DOT_TONE = {
  normal: "border-rarity-normal bg-rarity-normal-soft text-rarity-normal",
  rare: "border-rarity-rare bg-rarity-rare-soft text-rarity-rare",
  shine: "border-rarity-shine bg-rarity-shine-soft text-rarity-shine",
} as const;

type Props = { state: PetState | null };

export default function PetBondPage({ state }: Props) {
  const [items, setItems] = useState<PetBond[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const d = await petApi.bonds();
      setItems(d.items || []);
      setError("");
      setOffline(false);
    } catch (e) {
      if (isPetOfflineError(e)) { setOffline(true); setError(""); }
      else { setError((e as Error).message || "暂时读不到羁绊"); }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, []);

  /* 服务端给的 owned 优先；本地图鉴补一遍，避免两个接口刷新错开时显示成虚线 */
  const bonds = useMemo(() => {
    const ownedIds = new Set((state?.owned || []).map((p) => p.petId));
    return items.map((b) => {
      const pets = b.pets.map((p) => ({ ...p, owned: p.owned || ownedIds.has(p.petId) }));
      const ownedCount = pets.filter((p) => p.owned).length;
      const requiredCount = pets.length;
      const status: PetBond["status"] =
        b.status === "active" || (requiredCount > 0 && ownedCount >= requiredCount)
          ? "active"
          : b.status === "locked" ? "locked" : "progress";
      return { ...b, pets, ownedCount, requiredCount, status };
    });
  }, [items, state?.owned]);

  const activeCount = bonds.filter((b) => b.status === "active").length;

  return (
    <div>
      {offline ? (
        <div className="mb-2 flex items-center gap-1.5 rounded-[8px] border border-line bg-card-alt px-3 py-1.5 text-[11px] text-ink-sub">
          <ClockIcon className="h-3.5 w-3.5" />内核正在重启，稍后自动恢复
        </div>
      ) : null}
      {error ? (
        <div className="mb-2 flex flex-wrap items-center gap-2 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-1.5 text-[11.5px] text-danger">
          <AlertIcon className="h-3.5 w-3.5" />暂时读不到羁绊 · 保留上次内容
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void load()}>点此重试</Button>
        </div>
      ) : null}

      {loading && !bonds.length ? (
        <Card className="p-4"><Skeleton lines={4} /></Card>
      ) : !bonds.length && error ? (
        <Card className="p-8 text-center">
          <AlertIcon className="mx-auto h-8 w-8 text-danger" />
          <div className="mt-2 text-[13px] font-medium">暂时读不到羁绊</div>
          <div className="mt-1 text-[11px] text-ink-faint">保留上次内容 · 点此重试</div>
        </Card>
      ) : !bonds.length ? (
        <Card className="p-8 text-center">
          <EmptyBoxIcon className="mx-auto h-8 w-8 text-ink-faint" />
          <div className="mt-2 text-[13px] font-medium">还没有羁绊</div>
          <div className="mt-1 text-[11px] text-ink-faint">解锁宠物后会自动显示进度</div>
        </Card>
      ) : (
        <div>
          <div className="mb-2 flex items-center gap-2 text-[12px] text-ink-sub">
            <b className="text-[13px] text-ink">宠物羁绊</b>
            <Badge tone="warn" className="bg-rarity-shine-soft text-rarity-shine">
              已激活 {activeCount} / {bonds.length}
            </Badge>
          </div>
          {bonds.map((b) => {
            const gap = Math.max(0, b.requiredCount - b.ownedCount);
            const needLine = b.needText || `${b.pets.map((p) => p.label || p.petId).join(" / ")} · 已收集 ${b.ownedCount}/${b.requiredCount}`;
            return (
              <Card key={b.id} className={`mb-2.5 flex flex-wrap items-center gap-3 p-3 ${b.status === "locked" ? "opacity-60" : ""}`}>
                <div className="flex shrink-0 gap-1.5">
                  {b.pets.map((p, i) => {
                    const tone = DOT_TONE[rarityOf(p.rarity)];
                    return (
                      <span
                        key={`${p.petId}-${i}`}
                        title={`${p.petId || "宠物"} · ${p.owned ? "已拥有" : "未拥有"}`}
                        className={`grid h-9 w-9 place-items-center rounded-[9px] border text-[10px] font-semibold tnum ${
                          p.owned ? `border-solid ${tone}` : "border-dashed border-line-strong bg-card-alt text-ink-faint"
                        }`}
                      >
                        {p.anyShine && !p.owned
                          ? <StarIcon className="h-3.5 w-3.5" />
                          : p.label || p.petId.slice(-2).toUpperCase() || "?"}
                      </span>
                    );
                  })}
                </div>

                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-semibold">{b.title}</div>
                  <div className="mt-0.5 text-[11px] text-ink-faint">{needLine}</div>
                  <div className={`mt-1 flex items-center gap-1 text-[11.5px] ${
                    b.status === "active" ? "text-ok" : b.status === "progress" ? "text-warn" : "text-ink-sub"
                  }`}>
                    {b.status === "active" ? <CheckIcon className="h-3.5 w-3.5" />
                      : b.status === "progress" ? <InfoIcon className="h-3.5 w-3.5" />
                        : <LockIcon className="h-3.5 w-3.5" />}
                    {b.status === "active"
                      ? `已激活 · ${b.effectText}`
                      : b.status === "progress"
                        ? `还差 ${gap} 只 · 激活后${b.effectText}`
                        : `激活后${b.effectText}`}
                  </div>
                </div>

                {b.status === "active" ? (
                  <Badge tone="warn" className="bg-rarity-shine-soft text-rarity-shine">已激活</Badge>
                ) : b.status === "progress" ? (
                  <Badge tone="warn">进行中</Badge>
                ) : (
                  <Badge>未解锁</Badge>
                )}
              </Card>
            );
          })}
        </div>
      )}

      <div className="mt-3 rounded-[9px] border border-brand/25 bg-brand-soft px-3 py-2 text-[11px] leading-5 text-brand-dark">
        <b>只呈现结果与缺口：</b>羁绊效果在抽奖 / 培养结算时读取，不改 pet_config 显示值；稀有度沿用普通灰 / 稀有紫 / 闪光金。
      </div>
    </div>
  );
}

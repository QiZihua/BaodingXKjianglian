/* 学生端宠物 · 碎片商店（5.6.0）：商品网格 + 就近二次确认（5.8.9 改标准 Popconfirm）+ 余额差额。 */
import { useEffect, useState } from "react";
import {
  AlertIcon, BoltIcon, ClockIcon, EggIcon, EmptyBoxIcon, LockIcon, PawIcon, ShardIcon, StarIcon,
} from "@/components/icons";
import { Badge, Button, Card, Skeleton } from "@/components/ui/kit";
import { Popconfirm } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import {
  isPetOfflineError, petApi, type PetPendingItem, type PetShopIcon,
  type PetShopItem, type PetState,
} from "@/lib/apiPets";

function ShopGlyph({ icon, className }: { icon: PetShopIcon; className?: string }) {
  switch (icon) {
    case "star": return <StarIcon className={className} />;
    case "egg": return <EggIcon className={className} />;
    case "paw": return <PawIcon className={className} />;
    case "gem": return <ShardIcon className={className} />;
    case "lock": return <LockIcon className={className} />;
    case "box":
    default: return <BoltIcon className={className} />;
  }
}

type Props = {
  state: PetState | null;
  busy: boolean;
  /** true = 内核确认成功，页面关闭二次确认；false = 保留确认框让学生改主意 */
  onBuy: (sku: string) => Promise<boolean>;
  /** ★ 5.8.1：「我的兑换」里点使用，真正到账 */
  onUse: (purchaseId: number) => Promise<boolean>;
};

export default function PetShopPage({ state, busy, onBuy, onUse }: Props) {
  const [items, setItems] = useState<PetShopItem[]>([]);
  const [pending, setPending] = useState<PetPendingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState(false);
  const [buyingSku, setBuyingSku] = useState<string | null>(null);
  const [usingId, setUsingId] = useState<number | null>(null);

  const shards = state?.wallet?.shards ?? 0;

  const load = async () => {
    setLoading(true);
    try {
      // 商品与「我的兑换」一起拉，兑换完立刻能在下方看到待领物品
      const [d, p] = await Promise.all([petApi.shop(), petApi.pending()]);
      setItems(d.items || []);
      setPending(p.items || []);
      setError("");
      setOffline(false);
    } catch (e) {
      if (isPetOfflineError(e)) { setOffline(true); setError(""); }
      else { setError((e as Error).message || "暂时读不到商品"); }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, []);

  /** 5.8.9：Popconfirm 确认后直接走「扣碎片 → 进我的兑换」，成功后刷新列表 */
  const doBuy = async (item: PetShopItem) => {
    if (buyingSku || busy) return;
    setBuyingSku(item.sku);
    try {
      const ok = await onBuy(item.sku);
      if (ok) await load();
    } finally {
      setBuyingSku(null);
    }
  };

  /** 待领物品的使用说明：让学生清清楚楚知道点了会得到什么 */
  const grantText = (it: PetPendingItem): string => {
    const g = it.granted || {};
    const bits: string[] = [];
    if (g.draws) bits.push(`抽盲盒 × ${g.draws}（点使用当场抽）`);
    if (g.points) bits.push(`星 × ${g.points}`);
    if (g.eggs) bits.push(`宠物蛋 × ${g.eggs}`);
    if (g.petId) bits.push(`宠物 ${g.petId}`);
    return bits.length ? bits.join(" · ") : "奖励到账";
  };

  const useOne = async (it: PetPendingItem) => {
    if (busy || usingId !== null) return;
    setUsingId(it.id);
    try {
      const ok = await onUse(it.id);
      if (ok) await load();
    } finally {
      setUsingId(null);
    }
  };

  const reasonOf = (item: PetShopItem): string => {
    if (!item.enabled) return "商品已下架";
    if (item.remaining === 0) return "兑换次数已用完";
    const gap = Math.max(0, item.price - shards);
    if (gap > 0) return `碎片不足，还差 ${gap}`;
    if (busy || buyingSku) return "正在处理上一笔操作";
    return "";
  };

  return (
    <div>
      {offline ? (
        <div className="mb-2 flex items-center gap-1.5 rounded-[8px] border border-line bg-card-alt px-3 py-1.5 text-[11px] text-ink-sub">
          <ClockIcon className="h-3.5 w-3.5" />内核正在重启，稍后自动恢复
        </div>
      ) : null}
      {error ? (
        <div className="mb-2 flex flex-wrap items-center gap-2 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-1.5 text-[12px] text-danger">
          <AlertIcon className="h-3.5 w-3.5" />暂时读不到商品 · 保留上次内容
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void load()}>点此重试</Button>
        </div>
      ) : null}

      {loading && !items.length ? (
        <Card className="p-4"><Skeleton lines={4} /></Card>
      ) : !items.length && error ? (
        <Card className="p-8 text-center">
          <AlertIcon className="mx-auto h-8 w-8 text-danger" />
          <div className="mt-2 text-[13px] font-medium">暂时读不到商品</div>
          <div className="mt-1 text-[11px] text-ink-faint">保留上次内容 · 点此重试</div>
        </Card>
      ) : !items.length ? (
        <Card className="p-8 text-center">
          <EmptyBoxIcon className="mx-auto h-8 w-8 text-ink-faint" />
          <div className="mt-2 text-[13px] font-medium">商品暂时没上架</div>
          <div className="mt-1 text-[11px] text-ink-faint">老师上架后会出现在这里</div>
        </Card>
      ) : (
        <div>
          {/* ★ 5.8.1：兑换 → 进「我的兑换」→ 点「使用」才到账。
              两步都可见，学生能看到碎片换来了一件具体东西、再亲手拆开，
              不会再有"碎片被吞"的错觉。 */}
          <section className="mb-4 rounded-[12px] border border-warn/30 bg-warn-soft/40">
            <div className="flex items-center gap-2 border-b border-warn/20 px-3 py-2">
              <EmptyBoxIcon className="h-4 w-4 text-warn" />
              <b className="text-[13px] text-ink">我的兑换</b>
              <Badge tone={pending.length ? "warn" : "muted"}>{pending.length} 件待使用</Badge>
              <span className="ml-auto text-[11px] text-ink-faint">兑换的东西点「使用」才到账</span>
            </div>
            {pending.length ? (
              <div className="divide-y divide-line">
                {pending.map((it) => (
                  <div key={it.id} className="flex items-center gap-3 px-3 py-2">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] font-medium text-ink">{it.name}</div>
                      <div className="mt-0.5 text-[11px] text-ink-sub">使用后可获得：{grantText(it)}</div>
                    </div>
                    <Button
                      size="sm" variant="primary"
                      loading={usingId === it.id}
                      disabled={busy || usingId !== null}
                      onClick={() => void useOne(it)}
                    >
                      使用
                    </Button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="px-3 py-3 text-center text-[11px] text-ink-faint">
                暂无待使用物品 · 兑换后会显示在这里
              </div>
            )}
          </section>

          <div className="mb-3 text-[12px] leading-5 text-ink-sub">
            兑换先扣碎片并放入上方「我的兑换」，
            <b className="text-ink">点「使用」后</b>星 / 宠物蛋 / 一次盲盒抽奖才会真正到账。
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((item) => {
            const reason = reasonOf(item);
            const gap = Math.max(0, item.price - shards);
            const artCls = item.rarity === "rare"
              ? "bg-rarity-rare-soft text-rarity-rare"
              : item.rarity === "shine"
                ? "bg-rarity-shine-soft text-rarity-shine"
                : "bg-card-alt text-ink-sub";
            return (
              <Card key={item.id} className={`relative p-3 text-center ${item.enabled ? "lift-hover" : "opacity-55"}`}>
                {item.limitText ? (
                  <Badge tone={item.rarity === "rare" ? "brand" : "warn"} className="absolute right-1.5 top-1.5">
                    {item.limitText}
                  </Badge>
                ) : null}
                <div className={`grid h-[74px] place-items-center rounded-[12px] ${artCls}`}>
                  <ShopGlyph icon={item.icon} className="h-9 w-9" />
                </div>
                <div className="mt-2 truncate text-[13px] font-semibold" title={item.name}>{item.name}</div>
                <div className="mt-1 min-h-[30px] text-[11px] leading-[15px] text-ink-faint" title={item.desc}>{item.desc}</div>
                <div className="mt-1 inline-flex items-center gap-1 text-[13px] font-semibold text-rarity-rare">
                  <ShardIcon className="h-3.5 w-3.5" />
                  <span className="tnum">{item.price}</span>碎片
                </div>
                <div className="mt-2.5">
                  {/* 5.8.9：就轻确认用标准 Popconfirm（金额摘要保留），不再自造页内确认卡 */}
                  <Popconfirm
                    className="w-full"
                    title={`确认兑换「${item.name}」？`}
                    description={
                      <span className="block">
                        <span className="flex justify-between border-b border-dashed border-line py-1">
                          <span className="text-ink-sub">当前碎片</span>
                          <b className="tnum text-ink">{shards}</b>
                        </span>
                        <span className="flex justify-between border-b border-dashed border-line py-1">
                          <span className="text-ink-sub">本次消耗</span>
                          <b className="tnum text-rarity-rare">−{item.price}</b>
                        </span>
                        <span className="flex justify-between py-1">
                          <span className="text-ink-sub">兑换后</span>
                          <b className={cn("tnum", gap > 0 ? "text-danger" : "text-ok")}>
                            {gap > 0 ? `不足（差 ${gap}）` : `${shards - item.price} 碎片`}
                          </b>
                        </span>
                      </span>
                    }
                    okText={gap > 0 ? "碎片不足" : "确认兑换"}
                    cancelText="再想想"
                    okDisabled={gap > 0 || !!reason}
                    okTitle={reason || undefined}
                    disabled={!!reason}
                    onConfirm={() => void doBuy(item)}
                  >
                    <Button
                      size="sm" variant="primary" className="w-full"
                      disabled={!!reason} title={reason}
                    >
                      {buyingSku === item.sku ? "兑换中…"
                        : !item.enabled ? "未开放"
                          : item.remaining === 0 ? "次数用完"
                            : reason.includes("碎片不足") ? "碎片不足"
                              : reason ? "请稍候" : "兑换"}
                    </Button>
                  </Popconfirm>
                </div>
              </Card>
            );
          })}
          </div>
        </div>
      )}
    </div>
  );
}

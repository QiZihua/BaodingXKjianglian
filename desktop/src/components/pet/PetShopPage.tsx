/* 学生端宠物 · 碎片商店（5.6.0）：商品网格 + 二次确认 + 余额差额。 */
import { useEffect, useState } from "react";
import {
  AlertIcon, BoltIcon, ClockIcon, EggIcon, EmptyBoxIcon, LockIcon, PawIcon, ShardIcon, StarIcon,
} from "@/components/icons";
import { Badge, Button, Card, Skeleton } from "@/components/ui/kit";
import {
  isPetOfflineError, petApi, type PetShopIcon, type PetShopItem, type PetState,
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
};

export default function PetShopPage({ state, busy, onBuy }: Props) {
  const [items, setItems] = useState<PetShopItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState(false);
  const [confirm, setConfirm] = useState<PetShopItem | null>(null);
  const [buying, setBuying] = useState(false);

  const shards = state?.wallet?.shards ?? 0;

  const load = async () => {
    setLoading(true);
    try {
      const d = await petApi.shop();
      setItems(d.items || []);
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

  const commit = async () => {
    if (!confirm || busy || buying) return;
    setBuying(true);
    try {
      const ok = await onBuy(confirm.sku);
      if (ok) { setConfirm(null); await load(); }
    } finally {
      setBuying(false);
    }
  };

  const reasonOf = (item: PetShopItem): string => {
    if (!item.enabled) return "商品已下架";
    if (item.remaining === 0) return "兑换次数已用完";
    const gap = Math.max(0, item.price - shards);
    if (gap > 0) return `碎片不足，还差 ${gap}`;
    if (busy) return "正在处理上一笔操作";
    return "";
  };

  const confirmGap = confirm ? Math.max(0, confirm.price - shards) : 0;
  const confirmReason = confirm ? reasonOf(confirm) : "";
  const confirmDisabled = !!confirmReason || buying;

  return (
    <div>
      {offline ? (
        <div className="mb-2 flex items-center gap-1.5 rounded-[8px] border border-line bg-card-alt px-3 py-1.5 text-[11px] text-ink-sub">
          <ClockIcon className="h-3.5 w-3.5" />内核正在重启，稍后自动恢复
        </div>
      ) : null}
      {error ? (
        <div className="mb-2 flex flex-wrap items-center gap-2 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-1.5 text-[11.5px] text-danger">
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
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((item) => {
            const reason = reasonOf(item);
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
                <div className={`grid h-[74px] place-items-center rounded-[10px] ${artCls}`}>
                  <ShopGlyph icon={item.icon} className="h-9 w-9" />
                </div>
                <div className="mt-2 truncate text-[13px] font-semibold" title={item.name}>{item.name}</div>
                <div className="mt-1 min-h-[30px] text-[11px] leading-[15px] text-ink-faint" title={item.desc}>{item.desc}</div>
                <div className="mt-1 inline-flex items-center gap-1 text-[13px] font-semibold text-rarity-rare">
                  <ShardIcon className="h-3.5 w-3.5" />
                  <span className="tnum">{item.price}</span>碎片
                </div>
                <div className="mt-2.5">
                  <Button
                    size="sm" variant="primary" className="w-full"
                    disabled={!!reason} title={reason}
                    onClick={() => setConfirm(item)}
                  >
                    {!item.enabled ? "未开放"
                      : item.remaining === 0 ? "次数用完"
                        : reason.includes("碎片不足") ? "碎片不足"
                          : reason ? "请稍候" : "兑换"}
                  </Button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {confirm ? (
        <Card className="anim-pop-in mx-auto mt-4 max-w-[400px] p-4">
          <div className="flex items-center gap-2 text-[15px] font-semibold">
            <ShardIcon className="h-4 w-4 text-rarity-rare" />
            确认兑换「{confirm.name}」？
          </div>
          <div className="mt-3">
            <div className="flex justify-between border-b border-dashed border-line py-1.5 text-[12px]">
              <span className="text-ink-sub">当前碎片</span><b className="tnum">{shards}</b>
            </div>
            <div className="flex justify-between border-b border-dashed border-line py-1.5 text-[12px]">
              <span className="text-ink-sub">本次消耗</span><b className="tnum text-rarity-rare">−{confirm.price}</b>
            </div>
            <div className="flex justify-between py-1.5 text-[12px]">
              <span className="text-ink-sub">兑换后</span>
              <b className={`tnum ${confirmGap > 0 ? "text-danger" : "text-ok"}`}>
                {confirmGap > 0 ? `不足（差 ${confirmGap}）` : `${shards - confirm.price} 碎片`}
              </b>
            </div>
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="ghost" className="flex-1" onClick={() => setConfirm(null)}>再想想</Button>
            <Button
              variant="primary" className="flex-1"
              loading={buying} disabled={confirmDisabled} title={confirmReason}
              onClick={() => void commit()}
            >
              {confirmGap > 0 ? "碎片不足" : "确认兑换"}
            </Button>
          </div>
        </Card>
      ) : null}

      <div className="mt-3 rounded-[9px] border border-warn/25 bg-warn-soft px-3 py-2 text-[11px] leading-5 text-warn">
        <b>二次确认必做：</b>先看「当前 / 消耗 / 兑换后」，不足时直接禁用并写明差额；成功后写流水并弹 Toast。
      </div>
    </div>
  );
}

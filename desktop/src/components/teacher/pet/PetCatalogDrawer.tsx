/* 教师端宠物图鉴抽屉（5.8.4）：60 只目录按稀有度/分类陈列。
 * 数据只拉一次（catalog 静置），不在 15 秒轮询里重复请求。 */
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/kit";
import { Drawer } from "@/components/ui/feedback";
import { petApi, type PetCatalogItem } from "@/lib/apiPets";
import { RARITY_META, rarityOf } from "@/lib/petRare";

const CATS = ["动物", "植物", "机甲", "文具", "武器"];

export default function PetCatalogDrawer({ open, onClose }: {
  open: boolean; onClose: () => void;
}) {
  const [items, setItems] = useState<PetCatalogItem[]>([]);
  const [cat, setCat] = useState<string>("全部");
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    if (!open || loaded) return;
    void petApi.catalog()
      .then((r) => { setItems(Array.isArray(r?.items) ? r.items : []); setLoaded(true); })
      .catch(() => { /* 内核离线时保留空态，不打扰 */ });
  }, [open, loaded]);

  const shown = cat === "全部" ? items : items.filter((p) => p.category === cat);
  const grouped = (["shine", "rare", "normal"] as const)
    .map((r) => ({ rarity: r, list: shown.filter((p) => rarityOf(p.rarity) === r) }))
    .filter((g) => g.list.length);

  return (
    <Drawer open={open} onClose={onClose} title="宠物图鉴"
      subtitle={`全库 ${items.length} 只 · 普通白 / 稀有紫 / 闪光金`} width={600}>
      <div className="mb-3 flex flex-wrap gap-1.5">
        {["全部", ...CATS].map((c) => (
          <button key={c} type="button" onClick={() => setCat(c)}
            className={`rounded-full border px-2.5 py-0.5 text-[11px] ${cat === c
              ? "border-brand bg-brand-soft font-semibold text-brand-dark"
              : "border-line bg-card text-ink-sub hover:bg-card-alt"}`}>{c}</button>
        ))}
        <span className="ml-auto self-center text-[11px] text-ink-faint">共 {shown.length} 只</span>
      </div>
      {grouped.length ? grouped.map((g) => {
        const m = RARITY_META[g.rarity];
        return (
          <div key={g.rarity} className="mb-4">
            <div className="mb-1.5 flex items-center gap-1.5">
              <span className={`text-[12px] font-semibold ${m.text}`}>{m.label}</span>
              <Badge tone="muted" className="!px-1.5 !text-[10px]">{g.list.length} 只</Badge>
            </div>
            <div className="grid grid-cols-5 gap-2">
              {g.list.map((p) => (
                <div key={p.id} title={`${p.name}（${m.label}）`}
                  className={`flex flex-col items-center gap-1 rounded-[10px] border px-1 py-2 ${m.border} ${m.soft} ${m.aura}`}>
                  <img src={`/pets/${p.id}.png`} alt="" className="h-9 w-9 object-contain" />
                  <span className={`max-w-full truncate text-[11px] ${m.text}`}>{p.name}</span>
                </div>
              ))}
            </div>
          </div>
        );
      }) : (
        <div className="py-10 text-center text-[11px] text-ink-faint">图鉴加载中…</div>
      )}
    </Drawer>
  );
}

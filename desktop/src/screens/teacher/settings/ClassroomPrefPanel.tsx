/* 设置 · 课堂偏好（5.5.0 新增）
 *
 * ★ 解决一个具体抱怨：「每次打开都要重新点一次分组、重新开竞赛」。
 *   根因是下课时代码把整份布局清空（`set_flag("students_layout","{}")`），
 *   连"上次看的视图"一起没了；竞赛也被强制关掉。
 *   5.5.0 后端改成两层：偏好层（视图 / 自动竞赛）永久保留，本堂层（分组 / 槽位）照旧清。
 *   这个面板就是偏好层的入口 —— 设一次，之后每堂课按它来。
 *
 * ★ 读写都走 /api/teacher/layout（不新增接口）：
 *   view 和 autoRace 就是同一份 JSON 里的两个键。
 */

import { useCallback, useEffect, useState } from "react";
import { Badge, Card } from "@/components/ui/kit";
import { Alert } from "@/components/ui/feedback";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import { cn } from "@/lib/cn";

type View = "grid" | "group";

const VIEW_OPTIONS: { key: View; label: string; hint: string }[] = [
  { key: "grid", label: "网格", hint: "按机号固定九列，拖拽可调座位" },
  { key: "group", label: "分组", hint: "直接看小组卡片与组间比分" },
];

export default function ClassroomPrefPanel() {
  const [view, setView] = useState<View>("grid");
  const [autoRace, setAutoRace] = useState(false);
  const [rest, setRest] = useState<Record<string, unknown>>({});
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await teacherApi.layout();
      const L = r.layout;
      if (L) {
        setView(L.view === "group" ? "group" : "grid");
        setAutoRace(!!L.autoRace);
        setRest({
          groupSize: L.groupSize,
          assignMode: L.assignMode,
          order: L.order,
          groups: L.groups,
        });
      }
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到课堂偏好");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /** 只写偏好，**保留**本堂的 order/groups，避免把老师分好的组冲掉 */
  const save = async (next: { view?: View; autoRace?: boolean }) => {
    setBusy(true);
    setSaved(false);
    setErr(null);
    try {
      await teacherApi.saveLayout({
        view: next.view ?? view,
        autoRace: next.autoRace ?? autoRace,
        groupSize: (rest.groupSize as number) ?? 6,
        assignMode: (rest.assignMode as "sequential" | "snake") ?? "snake",
        order: (rest.order as string[]) ?? [],
        groups: (rest.groups as { id: string; members: string[]; manual?: boolean }[]) ?? [],
      });
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2000);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  const pickView = (v: View) => {
    setView(v);
    void save({ view: v });
  };

  const toggleRace = () => {
    const next = !autoRace;
    setAutoRace(next);
    void save({ autoRace: next });
  };

  return (
    <div className="flex flex-col gap-4">
      {err ? <Alert tone="danger" title="读取失败">{err}</Alert> : null}

      <Card className="px-4 py-3.5">
        <div className="mb-1 flex items-center gap-2">
          <h3 className="text-[13px] font-semibold">打开软件先进哪个视图</h3>
          <span className="flex-1" />
          {saved ? <Badge tone="ok">已保存</Badge> : null}
        </div>
        <p className="mb-3 text-[11.5px] leading-[1.7] text-ink-faint">
          设一次就一直生效，下课、关软件都不会重置。上课时临时切换只影响当堂，不改这里的默认。
        </p>
        <div className="grid grid-cols-2 gap-2">
          {VIEW_OPTIONS.map((o) => {
            const on = view === o.key;
            return (
              <button
                key={o.key}
                type="button"
                disabled={busy}
                onClick={() => pickView(o.key)}
                className={cn(
                  "rounded-[10px] border px-3 py-2.5 text-left transition-colors dur-fast",
                  on
                    ? "border-brand/50 bg-brand-soft"
                    : "border-line bg-card hover:border-brand/30",
                )}
                aria-pressed={on}
              >
                <div className="flex items-center gap-2">
                  <span className={cn("text-[13px] font-medium", on && "text-brand-dark")}>
                    {o.label}
                  </span>
                  {on ? <Badge tone="brand">当前</Badge> : null}
                </div>
                <div className="mt-0.5 text-[11.5px] text-ink-faint">{o.hint}</div>
              </button>
            );
          })}
        </div>
      </Card>

      <Card className="px-4 py-3.5">
        <h3 className="mb-1 text-[13px] font-semibold">上课自动开启小组竞赛</h3>
        <p className="mb-3 text-[11.5px] leading-[1.7] text-ink-faint">
          打开后，每次开始上课自动把学生端右栏的实时榜打开。下课时榜数据仍会清空 ——
          新的一班进来看到的是「竞赛进行中、等待作答」，不会看到上一堂的排名。
        </p>
        <button
          type="button"
          disabled={busy}
          onClick={toggleRace}
          aria-pressed={autoRace}
          className={cn(
            "flex w-full items-center gap-3 rounded-[10px] border px-3 py-2.5 text-left transition-colors dur-fast",
            autoRace
              ? "border-brand/50 bg-brand-soft"
              : "border-line bg-card hover:border-brand/30",
          )}
        >
          <span
            className={cn(
              "relative h-5 w-9 shrink-0 rounded-full transition-colors dur-fast",
              autoRace ? "bg-brand" : "bg-line-strong",
            )}
          >
            <span
              className={cn(
                "absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all dur-fast",
                autoRace ? "left-[18px]" : "left-0.5",
              )}
            />
          </span>
          <span className="min-w-0 flex-1">
            <span className={cn("text-[13px] font-medium", autoRace && "text-brand-dark")}>
              {autoRace ? "已开启" : "已关闭"}
            </span>
            <span className="ml-2 text-[11.5px] text-ink-faint">
              {autoRace ? "每堂课开始就进竞赛状态" : "每堂课默认不竞赛，需要时手动开"}
            </span>
          </span>
        </button>
      </Card>

      <p className="text-[11.5px] leading-[1.75] text-ink-faint">
        说明：这两个偏好存在教师机本地（`students_layout`），不上云；换一台教师机要重新设一次。
        学生页的分组名单、卡片顺序属于「本堂数据」，下课时会清空 —— 上一班的分组对新班本来也无效。
      </p>
    </div>
  );
}

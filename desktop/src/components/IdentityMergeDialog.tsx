/* 身份核验 / 姓名合并（5.0.2 由 Modal 改为右侧 Drawer）
 *
 * 为什么换容器：
 *   · 这是"边看边改"的活（核验一屏名单），按项目交互规范（Modal 只用于不可逆
 *     重大操作、边看边编辑用 Drawer）本就该是 Drawer；
 *   · Modal 还会把学情热力图整块盖住，老师核对姓名时看不到人到底哪科差；
 *   · 5.0.2 之前的 Modal 还有个真 bug：行里 `TextInput` 用 `w-full`，在 flex
 *     行内解析成"父容器 100%"，姓名列被压成 0 宽、按钮被推出卡片 overflow
 *     之外裁掉 —— 老师看到的是"一列名字 + 没法确认"。这里一并修掉：
 *     输入框**固定宽**，姓名 flex-1 + min-w-0，行宽恒等于容器。
 *
 * 流程简化：90% 的情况就是"这些名字我都认得，都是本人" —— 所以默认「确认」，
 * 只有需要把两个名字并成一个人时才填右边的框（填了按钮变「合并」）；
 * 底部再给一个「全部确认为本人」兜住整屏。
 *
 * 数据来自 /api/teacher/diagnosis/identity，保存走 .../identity_merge。
 * （与既有的 IdentityDialog「登记班级姓名」不是同一个组件，互不干扰。）
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Drawer, Popconfirm, useDraft } from "@/components/ui/feedback";
import { Badge, Button, TextInput } from "@/components/ui/kit";
import { klassLabel } from "@/lib/format";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";

const kkey = (klass: string, name: string): string => klass + " " + name;

export default function IdentityMergeDialog({
  klass,
  onClose,
  onChanged,
}: {
  klass: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [groups, setGroups] = useState<{ klass: string; names: string[] }[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  /* canonical 输入草稿：关掉抽屉下次还在（合并成功后由外层刷新清场） */
  const [canon, setCanon] = useDraft<Record<string, string>>("identity-canon", {});
  const [busy, setBusy] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [bulk, setBulk] = useState<"idle" | "busy">("idle");

  const refresh = useCallback(async () => {
    try {
      const r = await teacherApi.diagnosisIdentity();
      setGroups(Array.isArray(r) ? r : []);
      setErr(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "读不到待确认姓名");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const visible = useMemo(() => {
    const kw = q.trim().toLowerCase();
    return (klass ? groups.filter((g) => g.klass === klass) : groups)
      .map((g) => ({
        ...g,
        names: kw
          ? g.names.filter((n) => String(n || "").toLowerCase().includes(kw))
          : g.names,
      }))
      .filter((g) => g.names.length > 0);
  }, [groups, klass, q]);

  const totalPending = useMemo(
    () => visible.reduce((s, g) => s + g.names.length, 0),
    [visible],
  );
  const allPending = useMemo(
    () => (klass ? groups.filter((g) => g.klass === klass) : groups)
      .reduce((s, g) => s + g.names.length, 0),
    [groups, klass],
  );

  const merge = useCallback(
    async (k: string, name: string, to?: string) => {
      const c = ((to ?? canon[kkey(k, name)]) || name).trim() || name;
      setBusy(kkey(k, name));
      try {
        await teacherApi.diagnosisIdentityMerge(k, name, c);
        setGroups((arr) =>
          arr
            .map((g) =>
              g.klass === k
                ? { ...g, names: g.names.filter((n) => n !== name) }
                : g,
            )
            .filter((g) => g.names.length > 0),
        );
        onChanged();
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : "合并失败");
      } finally {
        setBusy(null);
      }
    },
    [canon, onChanged],
  );

  /* 全部确认为本人：只处理**当前可见**的（有搜索词时就是"搜出来的这些"） */
  const confirmAll = useCallback(async () => {
    const todo = visible.flatMap((g) => g.names.map((n) => [g.klass, n] as const));
    if (todo.length === 0) return;
    setBulk("busy");
    let done = 0;
    for (const [k, n] of todo) {
      try {
        await teacherApi.diagnosisIdentityMerge(k, n, (canon[kkey(k, n)] || n).trim() || n);
        done += 1;
      } catch {
        /* 单条失败不打断整批，最后用列表状态说话 */
      }
    }
    setBulk("idle");
    await refresh();
    onChanged();
    if (done < todo.length) setErr(`批量确认完成 ${done}/${todo.length}，其余可单独重试`);
  }, [visible, canon, refresh, onChanged]);

  return (
    <Drawer
      open
      onClose={onClose}
      width={460}
      title="身份核验"
      subtitle="默认「确认为本人」。只有同一个人用过不同名字时，才在右边填要并到的名字。"
      footer={
        <>
          <Popconfirm
            title={`把这 ${allPending} 个姓名都确认为本人？`}
            description="确认后跨课堂数据会归并到各自名下；合并错了可以在「映射维护」里改。"
            okText={`确认 ${allPending} 个`}
            onConfirm={() => void confirmAll()}
          >
            <Button
              size="sm"
              variant="primary"
              disabled={bulk === "busy" || allPending === 0}
              title="把当前列表里的姓名一次性确认为本人（等同于一条条点确认）"
            >
              {bulk === "busy" ? "提交中…" : `全部确认为本人（${allPending}）`}
            </Button>
          </Popconfirm>
          <span className="ml-auto shrink-0" />
        </>
      }
    >
      {err ? (
        <div className="mb-2 rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[12px] text-danger">
          {err}
        </div>
      ) : null}

      <div className="mb-2 flex items-center gap-2">
        <TextInput
          value={q}
          onChange={setQ}
          placeholder="按姓名过滤…"
          ariaLabel="按姓名过滤待确认名单"
          className="h-8 flex-1 text-[12px]"
        />
        <Badge tone={totalPending ? "warn" : "ok"}>
          {totalPending} 个待确认
        </Badge>
      </div>

      {loading ? (
        <div className="py-10 text-center text-[12px] text-ink-faint">读取中…</div>
      ) : totalPending === 0 ? (
        <div className="py-10 text-center text-[12px] text-ink-faint">
          {allPending === 0
            ? "这个班（或全库）没有待确认的姓名，数据已经干净。"
            : "没有匹配的姓名。"}
        </div>
      ) : (
        <div className="space-y-2">
          {visible.map((g) => (
            <div key={g.klass}>
              <div className="mb-1 flex items-center gap-2 text-[11px] text-ink-faint">
                <span className="font-medium text-ink-sub">{klassLabel(g.klass)}</span>
                <span>{g.names.length} 个</span>
              </div>
              <div className="divide-y divide-line/60 overflow-hidden rounded-[8px] border border-line">
                {g.names.map((name) => {
                  const typed = (canon[kkey(g.klass, name)] || "").trim();
                  const same = !typed || typed === name;
                  return (
                    <div
                      key={name}
                      className="flex items-center gap-2 bg-card px-2 py-1.5"
                    >
                      <span
                        className="min-w-0 flex-1 truncate text-[12px]"
                        title={name}
                      >
                        {name}
                      </span>
                      {/* ★ 定宽外壳：TextInput 自带 w-full，在 flex 行里会吃掉整行，
                          直接把宽度写在它身上是无效的（width 工具类由生成顺序决定）。 */}
                      <span className="block w-[86px] shrink-0">
                        <TextInput
                          value={canon[kkey(g.klass, name)] ?? ""}
                          onChange={(v) =>
                            setCanon((m) => ({ ...m, [kkey(g.klass, name)]: v }))
                          }
                          placeholder="确认为本人"
                          ariaLabel={`确认为本人：${name}`}
                          className="h-7 px-2 text-[12px]"
                        />
                      </span>
                      <Button
                        size="sm"
                        variant={same ? "primary" : "outline"}
                        className="shrink-0"
                        disabled={busy === kkey(g.klass, name) || bulk === "busy"}
                        onClick={() => void merge(g.klass, name)}
                      >
                        {busy === kkey(g.klass, name)
                          ? "提交中…"
                          : same
                            ? "确认"
                            : "合并"}
                      </Button>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </Drawer>
  );
}

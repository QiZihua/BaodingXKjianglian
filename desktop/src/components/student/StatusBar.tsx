/* 学生端状态栏（5.9.0 P1 · 从 StudentMain 的渲染层搬出）
 *
 * 一屏最底下那 36px：班级姓名（可双击改）、连接状态、本堂积分、老师下发的批次说明、
 * 题库与内核版本。单独成组件的原因不是它复杂，而是它读的东西很杂
 * （身份 / 连接 / 积分 / 下发 / 内核），留在主组件里每加一个字段都要动主渲染树。
 */
import { PointsBadge } from "@/components/ui/kit";
import type { AssignState, Profile } from "@/lib/api";
import { klassLabel } from "@/lib/format";
import { cn } from "@/lib/cn";

export default function StatusBar({
  isTeach,
  isOffline,
  live,
  profile,
  points,
  assign,
  bankName,
  apiVersion,
  onEditIdentity,
}: {
  isTeach: boolean;
  isOffline: boolean;
  live: boolean;
  profile: Profile | null;
  /** 本堂积分：每轮下发题全部满分 +1 */
  points: number;
  assign: AssignState;
  bankName: string;
  apiVersion: string;
  onEditIdentity: () => void;
}) {
  return (
    <footer className="flex h-9 shrink-0 items-center gap-3 border-t border-line bg-card px-4 text-[12px] text-ink-sub">
      {!isTeach && !isOffline && (
        <>
          <span
            onDoubleClick={onEditIdentity}
            title="双击修改班级和姓名"
            className="cursor-pointer select-none"
          >
            班级：{profile?.klass || "—"}
          </span>
          <span className="text-line-strong">|</span>
          <span
            onDoubleClick={onEditIdentity}
            title="双击修改班级和姓名"
            className="cursor-pointer select-none"
          >
            姓名：{profile?.student || "—"}
          </span>
          <span className="text-line-strong">|</span>
        </>
      )}
      <span className="flex items-center gap-1">
        <span className={cn("h-1.5 w-1.5 rounded-full", live ? "bg-ok" : "bg-warn")} />
        {live ? (isTeach ? "讲题演示中" : "成绩已保存本机") : "演示数据"}
      </span>
      {/* 本堂积分：每轮下发题全部满分 +1，下课后自动清零 */}
      {!isTeach && !isOffline && points > 0 ? (
        <>
          <span className="text-line-strong">|</span>
          <PointsBadge n={points} title={`我的本堂积分：${points} 轮下发题全部满分（每轮全对 +1）`} />
        </>
      ) : null}
      {/* ★ 老师下发了题 → 说清"只剩这几道"和"做对几道"（3.x 同一口径）。
          讲题形态看到的是"我下发了什么"（教师视角），不是"我被下发"。 */}
      {!isOffline && assign.ids.length > 0 && (
        <>
          <span className="text-line-strong">|</span>
          <span className="text-brand">
            {isTeach
              ? `已下发 ${assign.ids.length} 道题${assign.klass ? ` · ${klassLabel(assign.klass)}` : ""} · 学生端题目栏只剩这几道（顶栏可随时结束，全班做完自动结束）`
              : `老师下发 ${assign.ids.length} 道题（已做对 ${assign.done}/${assign.total}，全部做对后恢复）`}
          </span>
        </>
      )}
      <span className="ml-auto flex items-center gap-3 text-ink-faint">
        <span className="truncate">题库：{bankName || "未加载"}</span>
        <span>
          内核 {apiVersion}
          {live ? " · 已连接" : " · 未连接"}
        </span>
      </span>
    </footer>
  );
}
/* 仪式层：彩蛋 + 本轮任务结算（5.9.0 P1）
 *
 * 这两个窗必须**互斥**：5.8.7 只用 ref 判断"彩蛋在不在"，而 ref 要等渲染提交后
 * 才更新；最后一题触发彩蛋、同时轮询刚好取回本轮结算时，两个 setState 落在同一批，
 * ref 还是 null，两张卡会同时出现（结算卡在彩蛋下面，3.8 秒后彩蛋一收，它已经
 * 烧掉一半停留时间）。所以互斥写在渲染层：彩蛋在 → 结算既不在场也不计时。
 *
 * 把这段渲染收成一个组件，是为了让"谁压谁、谁先播"只有一个地方可改。
 */
import CelebrationOverlay from "@/components/CelebrationOverlay";
import TaskSettleOverlay from "@/components/TaskSettleOverlay";
import type { EggStar } from "@/components/CelebrationOverlay";
import type { GradeReport } from "@/lib/api";
import type { TaskSettleItem } from "@/lib/apiPets";

export default function CeremonyLayer({
  celebrate,
  eggStar,
  settle,
  points,
  persist,
  onCloseCelebrate,
  onCloseSettle,
}: {
  celebrate: GradeReport | null;
  eggStar: EggStar | null;
  settle: TaskSettleItem | null;
  /** 本堂积分，彩蛋成绩条上的星数 */
  points: number;
  /** 评审钩子（?egg=mock）常驻；真实判分 3.8 秒自动收起 */
  persist?: boolean;
  onCloseCelebrate: () => void;
  onCloseSettle: () => void;
}) {
  return (
    <>
      <CelebrationOverlay
        report={celebrate}
        points={points}
        star={eggStar}
        persist={persist}
        onClose={onCloseCelebrate}
      />
      <TaskSettleOverlay item={celebrate ? null : settle} onClose={onCloseSettle} />
    </>
  );
}
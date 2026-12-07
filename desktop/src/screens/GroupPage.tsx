/* 分组模式（4.3.3）：把原来的「学生页 → 分组 tab」提升为教师端独立的一等公民页面。
 *
 * 设计意图（见「分组模式整合 + 独立页面 + 交互层优化」设计稿）：
 *   · 学生页只剩 网格 / 列表 两个 tab；
 *   · 分组视图（分好组 / 组评价 / 下发 / 连坐扣分 / 开始竞赛）全部收进本页；
 *   · 顶部一个「分组模式」总开关（L0/L1），开着再点「开始竞赛」（L2）学生端才进实时榜；
 *   · 分组 / 竞赛状态经 WebSocket 实时同步到学生端，消除原来 5 秒轮询延迟。
 *
 * 实现上直接复用 StudentsPage，用 forceView="group" 锁到分组视图，避免重复维护
 * 一套分组逻辑（GroupBoard 与分组状态都在 StudentsPage 里）。
 */
import type { TeacherCall, TeacherStudent } from "@/lib/apiTeacher";
import StudentsPage from "./teacher/StudentsPage";

type Props = {
  students: TeacherStudent[];
  calls: TeacherCall[];
  loading: boolean;
  onOpenStudent: (s: TeacherStudent) => void;
  /** ★ 4.3.3 本堂达标线（0 = 未上课，不显示达标相关控件） */
  goal?: number;
  autoGoal?: boolean;
  /** 机号范围里没签到的机位（未签到，不算未达标） */
  unsignedSeats?: number[];
  seatMax?: number;
  onGoalChange?: (n: number | "auto") => void;
};

export default function GroupPage(props: Props) {
  return <StudentsPage {...props} forceView="group" />;
}

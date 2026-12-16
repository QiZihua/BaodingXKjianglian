/* 学生端「与星有关」的弹窗 · 真实组件渲染板
 *
 * 不是重画的示意图：下面每一格都是把 shipping 组件（CelebrationOverlay /
 * TaskSettleOverlay）按真实 props 挂进去渲染的。固定定位的浮层套在一个
 * transform 容器里，于是 inset-0 只覆盖自己那一格，可以并排铺开。
 *
 * 用法：cd desktop && npx vite --port 5199
 *       打开 http://127.0.0.1:5199/preview/star-preview.html
 */
import { createRoot } from "react-dom/client";
import CelebrationOverlay from "@/components/CelebrationOverlay";
import TaskSettleOverlay from "@/components/TaskSettleOverlay";
import type { GradeReport } from "@/lib/api";
import type { TaskSettleItem } from "@/lib/apiPets";
import "@/styles/tokens.css";
import "./still.css";

const eggReport = (got: number, total: number, timeText: string) =>
  ({
    qid: 301001,
    subject: "信息科技",
    total,
    got,
    percent: total ? got / total : 0,
    error: "",
    unimplemented: [],
    steps: [],
    timeText,
    result: {
      kind: "egg",
      title: "精准且优雅",
      text: "一气呵成，用时 " + timeText,
    },
  }) as unknown as GradeReport;

function Stage({
  idx,
  title,
  when,
  children,
}: {
  idx: string;
  title: string;
  when: string;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col">
      <div className="mb-2 flex items-baseline gap-2">
        <span className="rounded bg-white/15 px-1.5 py-0.5 text-[11px] font-semibold text-white/80">
          {idx}
        </span>
        <span className="text-[15px] font-semibold text-white">{title}</span>
      </div>
      <div className="mb-1.5 text-[12px] leading-5 text-[#9fb2d4]">{when}</div>
      <div
        className="stage overflow-hidden rounded-[10px] border border-white/10 bg-white"
        style={{ width: 600, height: 420 }}
      >
        {children}
      </div>
    </section>
  );
}

const settle = (o: Partial<TaskSettleItem>) =>
  ({
    id: 1,
    taskId: "t-99-01",
    stars: 0,
    done: 0,
    total: 10,
    allDone: false,
    reason: "deadline",
    ...o,
  }) as TaskSettleItem;

function Board() {
  return (
    <div className="min-h-screen bg-[#0e1420] px-8 py-9">
      <div className="mx-auto w-[1300px]">
        <h1 className="text-[24px] font-bold text-white">
          学生端「星」弹窗 · 真实组件渲染
        </h1>
      <p className="mt-1.5 text-[13px] text-[#8fa3c4]">
        5.8.9 工作区实际组件（CelebrationOverlay / TaskSettleOverlay）按真实 props 挂载渲染，
        非示意图。每格下方的灰字是该弹窗的显示时机。
      </p>

      <div className="mt-7 grid grid-cols-[600px_600px] gap-x-10 gap-y-8">
        <Stage
          idx="①"
          title="单题彩蛋 · 星结算中"
          when="显示时机：某一题判分完成、且满足「满分 + 用时 ≤ 120 秒」时立刻弹出；此刻本机已判完、教师端还没回执，星徽章是转圈态（通常 0.2–2 秒）。"
        >
          <CelebrationOverlay
            report={eggReport(10, 10, "38 秒")}
            onClose={() => {}}
            points={12}
            persist
            star={{ state: "pending", delta: 1, total: 12 }}
          />
        </Stage>

        <Stage
          idx="②"
          title="单题彩蛋 · ★ 已到账"
          when="显示时机：同一张卡在原地翻态——教师端回执到达、钱包余额上涨后，右侧变成金色「★ +1 共 N」。卡高不变，不闪不重弹。"
        >
          <CelebrationOverlay
            report={eggReport(10, 10, "38 秒")}
            onClose={() => {}}
            points={12}
            persist
            star={{ state: "paid", delta: 1, total: 12 }}
          />
        </Stage>

        <Stage
          idx="③"
          title="单题彩蛋 · 离线待账"
          when="显示时机：满分且够快，但此刻连不上教师端（教师端没开 / 断网 / 上课未开始）。文案改为「已记录，连上教师端后到账」，不假装 +1。"
        >
          <CelebrationOverlay
            report={eggReport(10, 10, "41 秒")}
            onClose={() => {}}
            points={12}
            persist
            star={{ state: "wait", delta: 1, total: 12 }}
          />
        </Stage>

        <Stage
          idx="④"
          title="本轮任务结算 · 全对拿满"
          when="显示时机：本轮最后一题全对、任务达成的那一刻结算并入账；若同一刻还弹着彩蛋，结算卡压到彩蛋收起后再弹（5.8.9 互斥）。停留 7 秒。"
        >
          <TaskSettleOverlay
            item={settle({ allDone: true, done: 10, total: 10, stars: 20, reason: "complete" })}
            onClose={() => {}}
          />
        </Stage>

        <Stage
          idx="⑤"
          title="本轮任务结算 · 时间到（部分完成）"
          when="显示时机：老师设了限时，到点由学生端 4 秒轮询触发结算；只数截止前全对的题，floor(S×k/T) 入账。标题写「本轮时间到」，与「自己做完」区分。"
        >
          <TaskSettleOverlay
            item={settle({ allDone: false, done: 3, total: 10, stars: 6, reason: "deadline" })}
            onClose={() => {}}
          />
        </Stage>

        <Stage
          idx="⑥"
          title="本轮任务结算 · 时间到（0 星）"
          when="显示时机：截止时一题都没全对。仍要弹（学生需要知道本轮结束了），但胶囊改中性「本轮未产生星」，不再显示「+0 已存入钱包」。"
        >
          <TaskSettleOverlay
            item={settle({ allDone: false, done: 0, total: 10, stars: 0, reason: "deadline" })}
            onClose={() => {}}
          />
        </Stage>

        <Stage
          idx="⑦"
          title="本轮任务结算 · 老师提前下课"
          when="显示时机：限时还没到，老师先「下课」。口径与截止完全一致（按完成比例），标题写「本轮任务结束」，避免学生以为被截止了。"
        >
          <TaskSettleOverlay
            item={settle({ allDone: false, done: 6, total: 10, stars: 12, reason: "endclass" })}
            onClose={() => {}}
          />
        </Stage>

        <Stage
          idx="⑧"
          title="本轮任务结算 · 反复点击不重复发"
          when="显示时机：学生点任意处 / ESC / 7 秒自动收。同一个结算只播一次（教师端取走即标记已播），断线重连、重启学生端都不会再弹。"
        >
          <TaskSettleOverlay
            item={settle({ allDone: false, done: 8, total: 10, stars: 16, reason: "deadline" })}
            onClose={() => {}}
          />
        </Stage>
        </div>

        <p className="mt-9 text-[12px] leading-6 text-[#7f93b4]">
          说明：以上为真实组件 + 真实样式（tokens.css）渲染；仅 props 为构造的演示数据，
          动效在截图时已跑完到终帧。卡内文案、配色、层级、停留时长均与 5.8.9 安装包一致。
        </p>
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<Board />);
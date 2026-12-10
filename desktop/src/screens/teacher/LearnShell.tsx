/* 学情（5.5.0 合并页）
 *
 * ★ 为什么合并：原来「排名」「学情」「进度」「宠物」各占一个侧边栏项，共 2888 行，
 *   但它们是同一类东西 —— **看数据**。四个一级导航项挤在一起，把真正上课时要点的
 *   「学生 / 讲题 / 错题」压到下面，动线反而变长。
 *
 *   合并后侧边栏从 12 项降到 6 项，这四项变成同一页的四个标签。
 *   ★ 宠物降级：教师端的宠物页只有三块**只读**总览（班级快照 / 本班学生 / 最近记录），
 *     改规则、发宠物都在「设置」里 —— 它不构成独立一级入口，所以降成这里的一个标签。
 *
 * ★ 标签选择会记住（localStorage）：老师上次看「排名」，下次进来还是排名。
 */

import { useState } from "react";
import { Tabs } from "@/components/ui/kit";
import type { TeacherFilter } from "@/lib/teacherApi";
import RankPage from "./RankPage";
import LearnPage from "./LearnPage";
import ProgressPage from "./ProgressPage";
import PetPage from "./PetPage";

const TAB_KEY = "xk.learn.tab.v1";
const TABS = [
  { key: "rank", label: "排名" },
  { key: "learn", label: "学情" },
  { key: "progress", label: "进度" },
  { key: "pet", label: "宠物" },
];

type Props = {
  filter: TeacherFilter;
  klass: string;
  /** 学情页点学生 → 开学生抽屉（klass, student） */
  onOpenStudent: (klass: string, student: string) => void;
  onOpenWrong: (label: string) => void;
  /** 进度页「去讲题」：需要带上当前班级 */
  onGoTeach: (klass: string, qid?: number) => void;
  inClass: boolean;
  sessionKlass: string;
  students: string[];
  /** ★ 5.5.3：统一到发礼包抽屉（原宠物补偿弹窗已合并） */
  onOpenPetGrant: (names: string[] | null) => void;
};

function readTab(): string {
  try {
    const v = localStorage.getItem(TAB_KEY);
    if (v && TABS.some((t) => t.key === v)) return v;
  } catch {
    /* 隐私模式读不到就用默认 */
  }
  return "learn";
}

export default function LearnShell(props: Props) {
  const [tab, setTab] = useState<string>(readTab);

  const change = (k: string) => {
    setTab(k);
    try {
      localStorage.setItem(TAB_KEY, k);
    } catch {
      /* 存不下不影响使用 */
    }
  };

  return (
    <div className="flex h-full flex-col">
      <Tabs tabs={TABS} active={tab} onChange={change} className="mb-4 shrink-0" />

      <div className="min-h-0 flex-1 overflow-y-auto pb-4">
        {tab === "rank" ? <RankPage filter={props.filter} klass={props.klass} /> : null}

        {tab === "learn" ? (
          <LearnPage
            filter={props.filter}
            onOpenStudent={props.onOpenStudent}
            onOpenWrong={props.onOpenWrong}
          />
        ) : null}

        {tab === "progress" ? (
          <ProgressPage
            onGoTeach={() => props.onGoTeach(props.sessionKlass || props.klass)}
            inClass={props.inClass}
            sessionKlass={props.sessionKlass}
          />
        ) : null}

        {tab === "pet" ? (
          <PetPage
            klass={props.sessionKlass || props.klass}
            students={props.students}
            onOpenGrant={(s) => props.onOpenPetGrant(s ? [s] : [])}
          />
        ) : null}
      </div>
    </div>
  );
}

import StudentMain from "@/screens/StudentMain";
import TeacherMain from "@/screens/TeacherMain";
import type { EntryKind } from "@/lib/api";

/**
 * 入口分流：同一个前端，三种壳。
 *
 * 判定顺序（后面的覆盖前面的）：
 *   1. URL `?entry=student|teach|teacher`（浏览器调试用）
 *   2. `window.__XK__.entry`（Tauri 壳注入，见 src-tauri/src/lib.rs）
 *   3. 都没有 → 画廊（设计稿评审用，见 App.tsx）
 *
 * 讲题入口**复用学生端的同一套组件**（矩阵 B02：不复制）：
 * 差异只有"不登记身份、不联网"那几处，由 StudentMain 的 mode="teach" 开关控制；
 * 数据目录独立、不进班级统计那几处由内核按 --mode teach 分流（core/app.py）。
 */
export function Entry({ entry }: { entry: EntryKind }) {
  if (entry === "teacher") {
    return (
      <div className="h-screen w-screen overflow-hidden">
        <TeacherMain />
      </div>
    );
  }
  // student / teach / offline
  // ★ offline 复用整套学生界面，只裁掉局域网功能（不登记身份、不上报成绩、
  //   不求指教/下发/竞赛）；本机内核链路完整保留，否则做题按钮会全部变灰。
  return (
    <div className="h-screen w-screen overflow-hidden">
      <StudentMain
        mode={entry === "teach" ? "teach" : "student"}
        offline={entry === "offline"}
      />
    </div>
  );
}

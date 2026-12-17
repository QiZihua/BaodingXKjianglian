/* 学生端顶栏（5.9.0 P1 · 从 StudentMain 的渲染层搬出）
 *
 * 左：产品名 + 版本；中：题库 / 练习盘 / 教师机 / 待补发 / 演示数据 徽标；
 * 右：老师消息、求指教、导出成绩（离线版）、宠物入口、关于。
 *
 * 两条现场结论写在原处，搬过来别丢：
 *   ① 徽标区 `min-w-0 + overflow-hidden`，1024 宽屏时宁可徽标少显示一个字，
 *      也不能让右侧按钮折行；
 *   ② 「教师机连接」绿 ≠ 成绩已送达 —— 待补发是独立红徽标，连上后 reporter 自动补发。
 */
import { Badge, Button } from "@/components/ui/kit";
import PetMini from "@/components/PetMini";

export default function TopBar({
  isTeach,
  isOffline,
  live,
  appVersion,
  kernelVersion,
  apiVersion,
  bankOk,
  bankTitle,
  totalQuestions,
  driveMounted,
  driveLetter,
  teacherConnected,
  teacherStatus,
  teacherPending,
  callCount,
  helpBan,
  helpOn,
  helpTitle,
  exportBusy,
  onOpenTeacher,
  onOpenPet,
  onOpenAbout,
  onToggleHelp,
  onExport,
  onNotice,
}: {
  isTeach: boolean;
  isOffline: boolean;
  live: boolean;
  appVersion: string;
  kernelVersion: string;
  apiVersion: string;
  bankOk: boolean;
  /** 题库读不出来时的具体原因（悬停说明） */
  bankTitle: string;
  totalQuestions: number;
  driveMounted: boolean;
  driveLetter: string;
  teacherConnected: boolean;
  teacherStatus: string;
  /** 还没送达教师端的成绩条数 */
  teacherPending: number;
  /** 老师消息（教室呼叫）条数 */
  callCount: number;
  helpBan: boolean;
  helpOn: boolean;
  helpTitle: string;
  exportBusy: boolean;
  onOpenTeacher: () => void;
  onOpenPet: () => void;
  onOpenAbout: () => void;
  onToggleHelp: () => void;
  onExport: () => void;
  onNotice: () => void;
}) {
  return (
    <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-card px-4">
      <div className="flex items-baseline gap-2">
        <span className="text-[15px] font-semibold tracking-tight">
          {isTeach ? "信考讲练教师端 · 讲题" : isOffline ? "信考练习离线版" : "信考讲练学生端"}
        </span>
        <span
          className="tnum text-[12px] text-ink-faint"
          title={`内核 ${kernelVersion} · API ${apiVersion}`}
        >
          v{appVersion}
        </span>
      </div>

      {/* min-w-0 + overflow-hidden：顶栏元素多（1024 宽），徽标区可以被压缩，
          但按钮组永远不被挤扁 —— 宁可徽标少显示一个字，也不能让按钮折行 */}
      <div className="ml-4 flex min-w-0 items-center gap-2 overflow-hidden">
        {bankOk ? (
          <Badge tone="ok">● 题库就绪 · {totalQuestions} 题</Badge>
        ) : (
          <Badge tone="danger" title={bankTitle || "题库没读出来：检查安装目录下「题库」文件夹"}>
            ● 题库未加载
          </Badge>
        )}
        {driveMounted ? (
          <Badge tone="brand">练习盘 {driveLetter}</Badge>
        ) : (
          <Badge
            tone="muted"
            title="4.0 暂未启用虚拟盘（Z:）：素材在本机工作目录直接打开，操作与判分不受影响"
          >
            练习盘未启用
          </Badge>
        )}
        {!isTeach && !isOffline && (
          <button type="button" onClick={onOpenTeacher} title={teacherStatus}>
            <Badge tone={teacherConnected ? "ok" : "muted"} className="cursor-pointer">
              {teacherConnected ? "教师机 已连接" : "教师机 未连接"}
            </Badge>
          </button>
        )}
        {/* ★ 成绩送达状态独立显示：连接绿 ≠ 成绩到了。
            待补发时给红徽标，连上教师端后 reporter 会自动补发并消失。 */}
        {!isTeach && !isOffline && teacherPending > 0 ? (
          <Badge
            tone="danger"
            title={`有 ${teacherPending} 条成绩还没送达教师端；已存到本机，连上后自动补发`}
          >
            成绩待补发 {teacherPending}
          </Badge>
        ) : null}
        {!live && <Badge tone="warn">演示数据</Badge>}
      </div>

      <div className="ml-auto flex items-center gap-2">
        {/* 有老师的呼叫时给个显眼的提示（点一下直接弹屏幕正中的通知窗） */}
        {!isTeach && !isOffline && callCount > 0 && (
          <button type="button" onClick={onNotice} title="老师发来消息，点这里打开">
            <Badge tone="danger" className="cursor-pointer">
              老师消息 {callCount}
            </Badge>
          </button>
        )}
        {/* 班级 / 姓名只在状态栏（左下角）显示这一处：
            顶栏再挂一份会让人以为有两套身份，还白占 1024 宽的顶栏空间。*/}

        {/* 求指教：三态跟 3.x 一致 —— 橙=可求助、绿=已求助、灰=老师禁止请教。
            讲题模式没有"老师"，整个按钮不出现（3.x 讲题窗口同样没有）。 */}
        {!isTeach && !isOffline && (
          <Button
            size="sm"
            variant={helpBan ? "ghost" : helpOn ? "ok" : "warn"}
            disabled={helpBan}
            onClick={onToggleHelp}
            title={helpTitle}
          >
            {helpBan ? "禁止请教" : helpOn ? "已求助（点击取消）" : "求指教"}
          </Button>
        )}

        {isOffline ? (
          <>
            <Badge tone="ok" title="不联网、不连接教师机，成绩只保存在本机">
              离线版 · 不联网
            </Badge>
            <Button size="sm" variant="secondary" disabled={exportBusy} onClick={onExport}>
              {exportBusy ? "导出中…" : "导出成绩"}
            </Button>
          </>
        ) : null}

        <PetMini enabled={!isTeach && !isOffline} onOpen={onOpenPet} />
        <Button size="sm" variant="ghost" onClick={onOpenAbout}>
          关于
        </Button>
      </div>
    </header>
  );
}
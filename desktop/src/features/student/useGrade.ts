/* 学生端「判分 + 彩蛋加星跟踪」（5.9.0 P1 · 从 StudentMain 搬出）
 *
 * 这是全项目最容易被改坏的一段：先判分（本机）→ 再决定弹彩蛋还是弹明细 →
 * 再跟踪"星到没到"（教师端异步入账）。三类弹窗规则、三态星徽章、失败留屏，
 * 之前散在 2,400 行里，任何一个分支都容易被后来的改动踩掉。
 *
 * ★ 四条不变式（改这里时先读一遍）：
 *   ① 判分没完成（rep.error）**绝不**推进到"已评分"——以前照样 setStep(3) 并弹明细，
 *      学生看到 0/10 分以为自己考砸了，其实根本没判。
 *   ② 星徽章只按"钱包余额涨了"翻 paid，绝不先写 +1（那正是以前对不上的根源）。
 *   ③ 弹窗规则：学生端满分且够快（kind=egg）→ 只弹彩蛋；不满分或超时 → 直接弹明细；
 *      教师端讲题页一律弹明细、不弹彩蛋（彩蛋层会盖住明细 Drawer）。
 *   ④ 判分失败要留在屏幕上（文档没关、文件没读到），不能只闪一条 toast。
 */
import type { GradeReport, QuestionDetail } from "@/lib/api";
import { api, teachApi, awaitTask, ApiError } from "@/lib/api";
import { petApi } from "@/lib/apiPets";
import type { useToast } from "@/components/ui/feedback";
import type { EggStar } from "@/components/CelebrationOverlay";

type ToastApi = ReturnType<typeof useToast>;

/** 星徽章三态：pending 结算中 / paid 已到账 / wait 先记下、连上后到账 */
type StarSetter = (s: EggStar | null) => void;

export function useGrade(opts: {
  live: boolean;
  detail: QuestionDetail | null;
  isTeach: boolean;
  setBusy: (b: "" | "grade") => void;
  setStage: (s: string) => void;
  setActionErr: (s: string | null) => void;
  setLastTimeText: (s: string) => void;
  setChoiceResult: (r: GradeReport | null) => void;
  setReport: (r: GradeReport | null) => void;
  setReportOpen: (b: boolean) => void;
  setCelebrate: (r: GradeReport | null) => void;
  setEggStar: StarSetter;
  setStep: (n: number) => void;
  loadRecords: () => void;
  reloadTree: () => void;
  /** 本题是否打开过提示卡（用过则不触发彩蛋、教师端不给星） */
  isHintUsed: (qid: number) => boolean;
  toastApi: ToastApi;
  flash: (msg: string, tip?: string) => void;
}) {
  const {
    live, detail, isTeach, setBusy, setStage, setActionErr, setLastTimeText,
    setChoiceResult, setReport, setReportOpen, setCelebrate, setEggStar, setStep,
    loadRecords, reloadTree, isHintUsed, toastApi, flash,
  } = opts;

  /* 讲题页走 teachApi（同一内核、同一数据源，只是端点不同） */
  const A = isTeach ? teachApi : api;

  /** 判完后的"星到没到"：判分在本机，加星在教师端，走一趟异步上报 */
  const trackEggStar = async () => {
    setEggStar({ state: "pending", delta: 0, total: 0 });
    let base = -1;
    try {
      base = (await petApi.state()).wallet.points;
    } catch {
      base = -1;
    }
    if (base < 0) {
      setEggStar({ state: "wait", delta: 0, total: 0 });
      return;
    }
    for (let i = 0; i < 8; i += 1) {
      await new Promise((r) => window.setTimeout(r, 700));
      try {
        const s = await petApi.state();
        if (s.wallet.points > base) {
          setEggStar({ state: "paid", delta: s.wallet.points - base, total: s.wallet.points });
          return;
        }
      } catch {
        /* 内核重启或教师端离线：继续等下一轮，最终落到 wait 态 */
      }
    }
    setEggStar({ state: "wait", delta: 0, total: 0 });
  };

  const doGrade = async (ans?: string) => {
    if (!detail || !live) return;
    setBusy("grade");
    setStage("正在准备判分");
    try {
      // 选择题/判断题要把所选代号带上；实操题不带（答案在文档里）
      // usedHint：本题打开过提示卡 → 内核不触发彩蛋、教师端不给星
      const used = isHintUsed(detail.id);
      const t = await A.gradeExam(detail.id, ans, used);
      // 等任务跑完（进度有两路：WS 事件 + 250ms 轮询兜底）
      const cur = await awaitTask(t, (s) => setStage(s || "正在判分"));
      const rep = cur.result as GradeReport | null;
      if (!rep) throw new ApiError("NO_RESULT", "判分没有返回结果");
      // ★ 内核说"读不到文件 / 文档没关"这类问题要显式呈现，别只给一个 0 分报告
      if (rep.error) {
        setActionErr("判分没能完成：" + rep.error);
        setLastTimeText("");
        return; // finally 会复位 busy / stage
      }
      setActionErr(null);
      // 选择题就地显示（3.x 不弹报告窗）
      if (detail.is_choice) setChoiceResult(rep);
      else {
        setReport(rep);
        const egg =
          rep.result?.kind === "egg" ||
          (!!rep.result && !rep.result.kind && rep.result.title !== "本题用时");
        const full = rep.total > 0 && rep.got >= rep.total - 1e-6;
        toastApi.push({
          message: `本题 ${rep.got}/${rep.total} 分${rep.timeText ? ` · 用时 ${rep.timeText}` : ""}`,
          tone: full ? "ok" : "info",
          action: {
            label: "查看明细",
            onClick: () => setReportOpen(true),
            big: !isTeach && egg,
          },
        });
        if (isTeach || !egg) setReportOpen(true);
        else {
          setCelebrate(rep);
          void trackEggStar();
        }
      }
      // 用时记在步骤条上（3.x 是底部那行「用时 3 分 25 秒」）
      setLastTimeText(detail.is_choice ? "" : rep.timeText ?? "");
      setStep(3);
      loadRecords();
      reloadTree(); // 题库树的成绩列要跟着更新（3.x 判完就能看到百分比）
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "判分失败";
      // ★ 判分失败要**留在屏幕上**：文档还开着、文件没读到这类原因，
      // 闪一下就没了学生只会以为软件坏了（3.x 是写在报告区里常驻的）
      setActionErr("判分失败：" + msg);
      flash(msg);
    } finally {
      setBusy("");
      setStage("");
    }
  };

  return { doGrade, trackEggStar };
}
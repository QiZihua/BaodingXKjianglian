/* 学生端「下发」状态（5.9.0 P1 · 从 StudentMain 搬出）
 *
 * 关注点：老师下发了哪批题、学生栏里勾了哪些题、本轮限时多少、下发弹窗里填的星数。
 * 这些原本和判分、宠物、题面浮窗的 state 混在同一个 2,400 行组件里，读一次要横着翻。
 *
 * ★ 搬移不改行为。下面两段注释是现场踩过的坑，跟着逻辑一起搬过来，别删：
 *   ① 下发状态读取失败要**自动重试**（启动竞态：壳把前端拉起时内核还在加载题库）；
 *   ② 先分清「内核正在重启」和「真出问题」—— 内核换的那几秒所有请求都抛 OFFLINE，
 *      旧逻辑会因此给老师弹一次「下发状态读不到」，真机上「偶尔弹」就是这么来的。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { AssignState } from "@/lib/api";
import { ApiError } from "@/lib/api";
import { teacherApi } from "@/lib/teacherApi";
import type { useToast } from "@/components/ui/feedback";

type ToastApi = ReturnType<typeof useToast>;
type Tree = { groups: { key: string; questions: { id: number }[] }[] };

export function useAssign(opts: {
  live: boolean;
  isOffline: boolean;
  isTeach: boolean;
  tree: Tree;
  sel: number | null;
  /** = setSel：下发通知里的「查看第一题」 */
  openQuestion: (id: number) => void;
  api: { assign: () => Promise<AssignState> };
  toastApi: ToastApi;
  warnOnce: (key: string, msg: string) => void;
  /** 恢复正常后清掉该 key 的"已提示"记录，允许下次故障再提示 */
  clearWarn: (key: string) => void;
}) {
  const { live, isOffline, isTeach, tree, sel, openQuestion, api, toastApi, warnOnce, clearWarn } =
    opts;

  const [assign, setAssign] = useState<AssignState>({ ids: [], done: 0, total: 0, ts: 0 });
  const [assignBusy, setAssignBusy] = useState(false);

  /* ★ 讲题模式的多选下发（对齐 3.x teach.py：左边题目树带复选框、可勾整组，
     勾几道就下发几道 —— 一题也可以，几题也可以）。
     不勾任何题时，按钮退回"下发当前这道题"的老行为。 */
  const [picked, setPicked] = useState<number[]>([]);
  /* ★ 5.1.1 下发计时：单题预设从内核拿（不在前端写死 180/120），
     手改值 customMin 为 null 时 = 按题型自动 */
  const [presets, setPresets] = useState<{ op: number; choice: number }>({ op: 180, choice: 120 });
  const [customMin, setCustomMin] = useState<number | null>(null);
  const [timerEdit, setTimerEdit] = useState(false);
  /* ★ 5.7.0：下发弹窗 —— 任务与下发合并（方案 B）。
     点「下发」先弹窗：确认题数、选限时、可手填达标奖励；确认后一次完成
     "推题 + 限时 + 建任务（绑定本批）"，不再有独立的任务入口。 */
  const [assignDlg, setAssignDlg] = useState(false);
  const [dlgMin, setDlgMin] = useState<number | null>(null);
  /* ★ 5.8.7：弹窗只填一个"本轮总星数"。本轮题数 T 就是下发的题数，
     全对拿满 S，没全对按 floor(S×全对题数/T) 结算（见 docs/5.8.7 §2）。 */
  const [dlgStars, setDlgStars] = useState<number | "">("");

  const togglePick = (id: number) =>
    setPicked((ks) => (ks.includes(id) ? ks.filter((k) => k !== id) : [...ks, id]));

  const togglePickGroup = (ids: number[]) =>
    setPicked((ks) =>
      ids.every((i) => ks.includes(i))
        ? ks.filter((k) => !ids.includes(k))
        : Array.from(new Set([...ks, ...ids])),
    );

  useEffect(() => {
    if (!isTeach || !live) return;
    let alive = true;
    (async () => {
      try {
        const r = await teacherApi.timerPresets();
        if (alive && r) setPresets({ op: r.op_sec || 180, choice: r.choice_sec || 120 });
      } catch {
        /* 读不到就用默认 3′/2′，不影响下发 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [isTeach, live]);

  /** qid → 科目 key（判断"这题算操作题还是选择判断"） */
  const subjectOf = useCallback(
    (qid: number) => {
      for (const g of tree.groups) {
        if (g.questions.some((q) => q.id === qid)) return g.key;
      }
      return "";
    },
    [tree.groups],
  );

  /** 本轮自动时长（秒）：按勾选题型累加；一道没勾时按当前打开的题算 */
  const autoSec = useMemo(() => {
    const ids = picked.length ? picked : sel !== null ? [sel] : [];
    let sec = 0;
    for (const id of ids) {
      const k = subjectOf(id);
      sec += k === "single" || k === "judge" ? presets.choice : presets.op;
    }
    return sec;
  }, [picked, sel, subjectOf, presets]);

  /** 实际要下发的秒数：手改为空 = 自动；0 = 不计时 */
  const planSec = customMin === null ? autoSec : Math.round(customMin * 60);

  /* 上次下发的题号串：只在「新一批题」时主动通知学生（原来只有状态栏一行字，
     学生完全感知不到老师下发了题）。 */
  const prevAssign = useRef("");
  const loadAssignRef = useRef<(attempt?: number) => void>(() => {});
  /* ★ 5.7.0：下发弹窗打开时，把待下发的题号暂存在这里（弹窗确认后取用） */
  const pendingAssignRef = useRef<number[]>([]);
  /** 连续失败次数（跨轮询周期累计，成功即清零） */
  const assignFails = useRef(0);

  const loadAssign = useCallback(
    async (attempt = 0) => {
      if (!live || isOffline) return;
      try {
        const a = await api.assign();
        const ids = a.ids ?? [];
        const key = ids.join(",");
        if (key && key !== prevAssign.current) {
          toastApi.push({
            message: `老师下发了 ${ids.length} 道题`,
            tone: "info",
            action: { label: "查看第一题", onClick: () => openQuestion(ids[0]) },
          });
        }
        prevAssign.current = key;
        setAssign(a);
        assignFails.current = 0;
        clearWarn("assign");
      } catch (e) {
        /* ★ 5.5.2：内核重启是系统自己的事，兜底轮询会自动接上，不该打扰上课 */
        const offline = e instanceof ApiError && e.code === "OFFLINE";
        if (offline) {
          assignFails.current = 0;
          return;
        }
        if (attempt < 1) {
          window.setTimeout(() => loadAssignRef.current(attempt + 1), 1500);
          return;
        }
        assignFails.current += 1;
        if (assignFails.current >= 3) {
          warnOnce("assign", "下发状态暂时读不到，题目栏可能稍后自动更新");
        }
      }
    },
    [live, isOffline, api, toastApi, warnOnce, openQuestion],
  );

  useEffect(() => {
    loadAssignRef.current = (attempt?: number) => void loadAssign(attempt);
  }, [loadAssign]);

  useEffect(() => {
    void loadAssign();
    /* ★ 兜底轮询：讲题页 5 秒（它在顶栏点了「结束下发」要立刻看到按钮变灰）；
       普通学生端 10 秒 —— 学生端原来完全靠 WS 推送，事件一旦丢
       （内核重启、切换网络、托盘隐藏后恢复）题目栏就再也不会自愈。 */
    const gap = isTeach ? 5000 : 10000;
    const t = window.setInterval(() => void loadAssign(), gap);
    return () => window.clearInterval(t);
  }, [loadAssign, isTeach]);

  return {
    assign,
    assignBusy,
    setAssignBusy,
    picked,
    setPicked,
    presets,
    customMin,
    setCustomMin,
    timerEdit,
    setTimerEdit,
    assignDlg,
    setAssignDlg,
    dlgMin,
    setDlgMin,
    dlgStars,
    setDlgStars,
    togglePick,
    togglePickGroup,
    autoSec,
    planSec,
    pendingAssignRef,
    loadAssign,
  };
}
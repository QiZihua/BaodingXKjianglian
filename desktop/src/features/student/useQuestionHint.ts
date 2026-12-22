/* 操作提示窗（独立 webview · 第三个置顶原生窗）
 *
 * 与题面浮窗同一套约束：
 *   ① 关闭只是 hide，主窗口收不到通知 —— 按钮状态靠 1.5 秒查一次真实可见性复位；
 *   ② 换题要主动把新提示卡推进提示窗，返回值是"提示窗是否还可见"；
 *   ③ 选择题不发提示（hintHas 在父级判定，这里只负责窗口开关与预置）。
 *
 * 用过提示的标记（usedHint）由父级 StudentMain 持有，判分与轮次重置都从那里取；
 * 本 feature 只在打开提示窗时回调 markUsed 记一次，可重复打开、标记不重置。
 *
 * 浏览器里跑（isShell() 为假）全部静默降级，不影响做题。
 */
import { useEffect, useMemo, useState } from "react";

import type { QuestionDetail } from "@/lib/api";
import {
  hintHide,
  hintSet,
  hintShow,
  hintVisible,
  isShell,
  type HintQuestion,
} from "@/lib/tauri";

export function useQuestionHint(opts: {
  detail: QuestionDetail | null;
  /** 本题是否已判分（未判分不把提示内容发给提示窗，只发一句缘由） */
  graded: boolean;
  /** 本题是否已满分（满分也锁提示） */
  allCorrect: boolean;
  /** 打开提示窗时记下本题已用过提示（跨 webview 经壳回传主窗口） */
  markUsed: (qid: number) => void;
  flash: (msg: string, tip?: string) => void;
}) {
  const { detail, graded, allCorrect, markUsed, flash } = opts;
  const [hintOn, setHintOn] = useState(false);

  const hintPayload: HintQuestion | null = useMemo(() => {
    if (!detail) return null;
    const base = {
      id: detail.id,
      kind: detail.kind,
      title: detail.title,
      type: detail.type,
    };
    /* 未判分时提示内容不下发（判分后才解锁），窗里说明为什么是空的 */
    if (!graded) {
      return { ...base, hints: [], note: "先完成本题并提交判分，判分后就能查看操作提示" };
    }
    /* 已经满分：提示也锁着，免得学生对着满分题翻路径 */
    if (allCorrect) {
      return { ...base, hints: [], note: "本题已经满分，不用提示也能做对" };
    }
    const hints = detail.hints ?? [];
    if (!hints.length) return { ...base, hints: [] };
    return { ...base, hints };
  }, [detail, graded, allCorrect]);

  /** 显示/收起提示窗。主界面入口直接开（确认只在浮窗入口做）；打开即记 usedHint。 */
  const showHint = async (show: boolean) => {
    if (!isShell()) return;
    try {
      if (show) {
        if (detail) markUsed(detail.id);
        const on = await hintShow(hintPayload);
        setHintOn(on);
      } else {
        await hintHide();
        setHintOn(false);
      }
    } catch {
      /* 提示窗开不了不影响做题，给一句人话提示 */
      if (show) flash("操作提示没打开，点题面卡上的「提示」重试");
    }
  };

  const toggleHint = async () => {
    if (!isShell()) {
      flash("操作提示只能在桌面版里使用");
      return;
    }
    try {
      if (hintOn) {
        await hintHide();
        setHintOn(false);
        return;
      }
      if (detail) markUsed(detail.id);
      const on = await hintShow(hintPayload);
      setHintOn(on);
    } catch (e) {
      flash(e instanceof Error ? e.message : "操作提示打开失败");
    }
  };

  /* 提示窗被学生自己关掉（✕）时，主界面按钮跟着复位。 */
  useEffect(() => {
    if (!isShell() || !hintOn) return;
    let alive = true;
    const t = window.setInterval(() => {
      hintVisible()
        .then((v) => {
          if (alive && !v) setHintOn(false);
        })
        .catch(() => {});
    }, 1500);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [hintOn]);

  /* ★ 7.0.6：提示卡**始终**同步给壳，不再"窗开着才推"。
     题面浮窗的那个「提示」按钮走 `hintShow()` 不带参数 —— 浮窗是另一个 webview，
     拿不到主窗口内存里的 QuestionDetail，只能靠壳缓存的这一份。7.0.5 及以前这里
     先判"窗没开着就直接返回"，而那个开关只有从主界面开过提示才为真，
     于是壳里绝大多数时候什么都没有：从浮窗点提示，拉到的是空卡。
     hintSet 会把"窗是否可见"带回来，按钮状态顺手对齐。 */
  useEffect(() => {
    if (!isShell()) return;
    let alive = true;
    hintSet(hintPayload)
      .then((visible) => {
        if (alive && visible) setHintOn(true);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [hintPayload]);

  return { hintOn, showHint, toggleHint };
}

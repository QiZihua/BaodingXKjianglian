/* 题面浮窗（5.9.0 P1 · 从 StudentMain 搬出）
 *
 * 浮窗是**独立 webview**（Tauri 的 float_* 命令），所以有三条与普通组件不同的约束：
 *   ① 关闭只是 hide，主窗口收不到通知 —— 按钮状态只能靠 1.5 秒查一次真实可见性复位；
 *   ② 换题要主动把新题面推进浮窗，返回值是"浮窗是否还可见"，学生点 ✕ 后按钮不能又亮起来；
 *   ③ 选择题要在题面卡里作答，切到选择题必须收起浮窗，否则浮窗挡住自己的选项。
 *
 * 写在浏览器里跑（`isShell()` 为假）时全部静默降级，只给一次提示，不影响做题。
 */
import { useEffect, useMemo, useState } from "react";

import type { QuestionDetail } from "@/lib/api";
import { invoke, isShell, type FloatQuestion } from "@/lib/tauri";

export function useQuestionFloat(opts: {
  detail: QuestionDetail | null;
  /** 本题是否已打开过提示卡（带到浮窗按钮文案） */
  usedHint: boolean;
  /** 提示按钮是否禁用（未作答 / 满分） */
  hintLocked: boolean;
  flash: (msg: string, tip?: string) => void;
}) {
  const { detail, usedHint, hintLocked, flash } = opts;
  const [floatOn, setFloatOn] = useState(false);

  const floatPayload: FloatQuestion | null = useMemo(
    () =>
      detail
        ? {
            id: detail.id,
            kind: detail.kind,
            title: detail.title,
            stem: detail.stem,
            type: detail.type,
            hints: detail.hints ?? [],
            usedHint,
            hintLocked,
          }
        : null,
    [detail, usedHint, hintLocked],
  );

  /** 显示/收起题面浮窗（打开本题成功后自动浮出；按钮也能开关） */
  const showFloat = async (show: boolean) => {
    if (!isShell()) return;
    try {
      if (show) {
        const on = await invoke<boolean>("float_show", { payload: floatPayload });
        setFloatOn(on);
      } else {
        await invoke("float_hide");
        setFloatOn(false);
      }
    } catch {
      /* 浮窗开不了不影响做题，但要让学生知道，别以为已经浮出来了 */
      if (show) flash("题面浮窗没打开，点题面卡右上角的「题面浮窗」重试");
    }
  };

  const toggleFloat = async () => {
    if (!isShell()) {
      flash("题面浮窗只能在桌面版里使用");
      return;
    }
    try {
      const on = await invoke<boolean>("float_toggle", { payload: floatPayload });
      setFloatOn(on);
      flash(on ? "题面浮窗已打开" : "题面浮窗已关闭");
    } catch (e) {
      flash(e instanceof Error ? e.message : "题面浮窗打开失败");
    }
  };

  /* 浮窗被学生自己关掉（浮窗上的 ✕）时，主界面按钮要跟着复位。 */
  useEffect(() => {
    if (!isShell() || !floatOn) return;
    let alive = true;
    const t = window.setInterval(() => {
      invoke<boolean>("float_visible")
        .then((v) => {
          if (alive && !v) setFloatOn(false);
        })
        .catch(() => {});
    }, 1500);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [floatOn]);

  /* 切到选择题时收起浮窗：选择题在题面卡里作答，浮窗只会挡住自己的选项。 */
  useEffect(() => {
    if (detail?.is_choice && floatOn) void showFloat(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail?.id, detail?.is_choice]);

  /* 换题时把新题面推进浮窗（浮窗开着才推） */
  useEffect(() => {
    if (!floatOn) return;
    invoke<boolean>("float_set", { payload: floatPayload })
      .then((visible) => {
        if (!visible) setFloatOn(false);
      })
      .catch(() => {});
  }, [floatOn, floatPayload]);

  return { floatOn, showFloat, toggleFloat };
}
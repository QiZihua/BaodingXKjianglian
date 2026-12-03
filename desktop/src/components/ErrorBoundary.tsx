/* ------------------------------------------------------------------
   错误边界（2026-11-13）

   事故背景：教师端点「学情」时 LearnPage 在 useMemo 里抛 TypeError，
   全项目没有 ErrorBoundary → React 18 直接卸载整棵根树 → 整页白屏、
   侧栏/顶栏/轮询/WS 全消失，用户感知是「白屏卡死、点什么都没反应」。

   两层用法：
   · 全局层：main.tsx 包住 App，任何异常至少给提示 + 刷新入口，不再白屏；
   · 页面层：TeacherMain 主区包住子页，某个页面崩了只换掉主区，
     侧栏/顶栏/上课状态还在，老师能切到其它页继续上课。
   ------------------------------------------------------------------ */
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "@/components/ui/kit";

type Props = {
  children: ReactNode;
  /** 页面级边界用紧凑卡片；不传则是全屏保底卡片 */
  compact?: boolean;
  label?: string;
};

type State = { error: Error | null };

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // 控制台留痕，便于现场定位；不把堆栈直接糊给老师
    console.error("[xk] 页面渲染异常", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    const where = this.props.label ?? "这个页面";
    const msg = error?.message || "未知错误";

    if (this.props.compact) {
      return (
        <div className="m-3 rounded-[12px] border border-danger/25 bg-danger-soft p-4">
          <div className="text-[13px] font-semibold text-ink">
            {where}暂时打不开
          </div>
          <div className="mt-1 text-[12px] leading-6 text-ink-sub">
            数据可能不完整。可以先切到其它页面继续上课，稍后回来重试。
          </div>
          <div className="mt-2 text-[12px] text-ink-faint" title={msg}>
            {msg}
          </div>
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => this.setState({ error: null })}>
              重试加载
            </Button>
            <Button size="sm" variant="ghost" onClick={() => window.location.reload()}>
              刷新整个界面
            </Button>
          </div>
        </div>
      );
    }

    return (
      <div className="flex h-full w-full items-center justify-center bg-bg p-6">
        <div className="w-[420px] rounded-[12px] border border-line bg-card p-5 shadow-[0_18px_60px_rgba(27,34,51,.18)]">
          <div className="text-[15px] font-semibold text-ink">界面出了点问题</div>
          <div className="mt-2 text-[13px] leading-6 text-ink-sub">
            当前页面没能正常显示。你的作答与成绩已经存在本机，刷新后不会丢；
            如果反复出现，请把下面的信息告诉老师。
          </div>
          <div className="mt-3 max-h-[80px] overflow-auto rounded-[8px] bg-card-alt px-3 py-2 text-[12px] leading-5 text-ink-faint">
            {msg}
          </div>
          <div className="mt-4 flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => this.setState({ error: null })}>
              再试一次
            </Button>
            <Button size="sm" variant="primary" onClick={() => window.location.reload()}>
              刷新界面
            </Button>
          </div>
        </div>
      </div>
    );
  }
}

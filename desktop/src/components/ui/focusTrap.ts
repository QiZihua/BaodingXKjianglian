/* 焦点陷阱（focus trap）：模态框 / 抽屉打开时把键盘焦点锁在浮层内。
 *
 * 为什么需要：Modal 和 Drawer 是 `z-50` 覆盖层，视觉上盖住主界面，但 DOM 里
 * 背后的侧栏、顶栏、列表按钮仍然可 Tab 到达 —— 键盘 / 读屏用户按 Tab 会"跑到"
 * 被遮住的页面上，焦点不可见，操作完全失灵。全项目此前 0 处焦点陷阱。
 *
 * 行为约定（与 Modal.tsx 的交互规范一致）：
 *   · 打开：焦点移入浮层第一个可聚焦元素（没有则聚焦容器本身）；
 *   · Tab / Shift+Tab：在浮层内首尾循环，不会溢出到背景；
 *   · 关闭：焦点还给打开前的元素（触发按钮），键盘用户不会"丢"在页面顶部。
 * 注意：ESC 不在这里处理 —— 是否响应 ESC 由各浮层自己决定
 *   （Modal 的不可关闭场景必须拦住 ESC，Drawer / ConfirmDialog 才可关）。
 */
import { useEffect, useRef } from "react";

/** 可聚焦元素的 CSS 选择器。用 :not([disabled]) 排除禁用控件。 */
const FOCUSABLE =
  'a[href],area[href],button:not([disabled]),textarea:not([disabled]),' +
  'input:not([disabled]):not([type="hidden"]),select:not([disabled]),' +
  'iframe,object,embed,[contenteditable="true"],[tabindex]:not([tabindex="-1"])';

function isVisible(el: HTMLElement): boolean {
  // offsetParent 为 null 且不是 fixed 定位时，视为不可见（display:none / 被折叠）
  if (el.offsetParent !== null) return true;
  return getComputedStyle(el).position === "fixed";
}

/**
 * @param active 浮层是否打开；打开瞬间启用陷阱、关闭时自动清理并归还焦点
 * @returns 挂到浮层根节点上的 ref（该节点需 tabIndex={-1} 以便无子元素时兜底聚焦）
 */
export function useFocusTrap<T extends HTMLElement = HTMLDivElement>(active: boolean) {
  const ref = useRef<T>(null);

  useEffect(() => {
    if (!active) return;
    const root = ref.current;
    if (!root) return;

    const opener = document.activeElement as HTMLElement | null;

    const focusables = () =>
      Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(isVisible);

    // 初始焦点：等一帧，让进场动画 / 内容渲染完成再抢焦点，否则首个 input 可能还没挂上
    const initTimer = window.setTimeout(() => {
      const list = focusables();
      const target = list[0] ?? root;
      target.focus({ preventScroll: true });
    }, 0);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Tab") return;
      const list = focusables();
      if (list.length === 0) {
        // 浮层内没有可聚焦元素：把焦点钉在容器上，别让它跑出去
        e.preventDefault();
        root.focus({ preventScroll: true });
        return;
      }
      const first = list[0];
      const last = list[list.length - 1];
      const cur = document.activeElement as HTMLElement | null;

      // 焦点不在浮层内（例如用户点了一下遮罩）：先拉回第一个
      if (!cur || !root.contains(cur)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus({ preventScroll: true });
        return;
      }
      if (e.shiftKey && cur === first) {
        e.preventDefault();
        last.focus({ preventScroll: true });
      } else if (!e.shiftKey && cur === last) {
        e.preventDefault();
        first.focus({ preventScroll: true });
      }
    };

    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      window.clearTimeout(initTimer);
      document.removeEventListener("keydown", onKeyDown, true);
      // 归还焦点：只有原元素还在文档里才还，避免"还"到一个已被卸载的节点
      if (opener && document.contains(opener)) {
        opener.focus({ preventScroll: true });
      }
    };
  }, [active]);

  return ref;
}

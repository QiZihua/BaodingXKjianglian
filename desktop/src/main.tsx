import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ToastProvider } from "@/components/ui/feedback";
import ErrorBoundary from "@/components/ErrorBoundary";
import "./styles/tokens.css";

/* 首屏前先应用主题，避免浅色一闪再切深色。 */
try {
  const saved = localStorage.getItem("xk.teacher.theme");
  if (saved === "dark" || saved === "light") {
    document.documentElement.dataset.theme = saved;
  }
} catch {
  /* 存储不可用时用默认浅色 */
}

/* ToastProvider 挂在最外层：主界面 / 讲题窗口 / 设计稿画廊共用同一套
   成功反馈与撤销入口（独立浮窗有自己的 Provider 实例，互不影响）。 */
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <ToastProvider>
        <App />
      </ToastProvider>
    </ErrorBoundary>
  </StrictMode>,
);

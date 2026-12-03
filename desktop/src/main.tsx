import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ToastProvider } from "@/components/ui/feedback";
import ErrorBoundary from "@/components/ErrorBoundary";
import "./styles/tokens.css";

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

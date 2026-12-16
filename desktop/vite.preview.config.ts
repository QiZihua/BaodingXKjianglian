import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath, URL } from "node:url";

/* 仅供「星弹窗渲染板」用的构建配置：把 preview/star-preview.html 打成静态包，
   再用无头浏览器截图，避免 dev server 的 HMR websocket 干扰截图时序。
   不参与正式打包（build-release.ps1 仍用 vite.config.ts）。 */
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "./",
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  build: {
    outDir: "C:/xkbuild/preview-dist",
    emptyOutDir: true,
    rollupOptions: { input: "preview/star-preview.html" },
  },
});
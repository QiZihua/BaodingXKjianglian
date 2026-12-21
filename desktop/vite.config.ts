import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath, URL } from "node:url";
import { readFileSync } from "node:fs";

// 产品版本只留一处真相：package.json。构建期注入成 __APP_VERSION__，
// 顶栏显示它；内核版本（src/version.py，仍是 3.x 的数据内核号）单独显示，
// 两者混用会让老师以为装错了版本（4.0 界面顶着 v3.0.2 就是这个原因）。
const pkg = JSON.parse(
  readFileSync(new URL("./package.json", import.meta.url), "utf8"),
) as { version: string };

// ★ 2026-11-13：离线版是独立版本线（1.0.0），构建时由 build-shell.ps1
//   注入 VITE_PRODUCT_VERSION；双端不注入时仍取 package.json 的 5.1.3。
//   这样同一个工作树能同时产出 5.0.2 双端与 1.1.2 离线版，不用改仓库文件。
const productVersion = process.env.VITE_PRODUCT_VERSION || pkg.version;

// 设计稿阶段：纯前端，不连 Tauri、不连内核。
// 后续接内核时，只在这里加 /api 代理到 sidecar（见 docs/4.0/01-架构决策.md）。
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // ★ 6.4.1：相对基址。同一份 dist 既要能从 Tauri 打包资源里跑（`tauri://localhost/`），
  //   也要能被内核挂在 `/ui/` 下跑（外置界面热更）。绝对路径 `/assets/...` 在
  //   `/ui/` 下会打到根上 404，改成 `./assets/...` 两边都对。
  base: "./",
  define: { __APP_VERSION__: JSON.stringify(productVersion) },
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  // ★ 5.2.1 P1-2：React 运行时单独成块，业务入口按 lazy 分片。
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("react-dom") || id.includes("/react/") || id.includes("scheduler")) {
            return "react-vendor";
          }
          return "vendor";
        },
      },
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: false,
    // 开发态：前端直连本机内核（python -m core.main --dev --port 8787）
    proxy: {
      "/api": { target: "http://127.0.0.1:8787", changeOrigin: true },
      "/health": { target: "http://127.0.0.1:8787", changeOrigin: true },
      // 内核事件推送（E07）：ws: true 才会把 WebSocket 升级请求转过去
      "/ws": { target: "ws://127.0.0.1:8787", ws: true, changeOrigin: true },
    },
  },
});

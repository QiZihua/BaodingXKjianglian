# AGENTS.md — desktop

只写本子包特有约定，**不重复**根 `AGENTS.md`。

## 分层（只能向内依赖）
- `src/screens/` 页面装配：`StudentMain.tsx`、`TeacherMain.tsx`、`teacher/`；**不写业务算法**
- `src/features/` 业务 hook：学生端 `useAssign / useGrade / useCeremony / useQuestionHint / useQuestionFloat`
- `src/components/` 可复用件，`components/ui/` 是基础件（`Modal`/`Drawer`/`Popconfirm` 都在 `ui/feedback.tsx`）
- `src/lib/` 只碰 HTTP 与格式化：`api.ts` 出口、`poll.ts` 轮询、`useToggleFlag.ts` 开关、`types.gen.ts` 生成类型

## 约定
- 内核调用一律走 `lib/api.ts` 的 `request()`（统一 `X-KX-Token` 与 `{ok,data,error}` 信封）
- 轮询统一走 `lib/poll.ts` 的节奏，不要新开裸 `setInterval`
- 跨页面 UI 状态用 Zustand，服务端数据用 TanStack Query，不另造缓存层
- 样式只认 `styles/tokens.css` 令牌 + Tailwind 工具类；不写 CSS-in-JS、不引第三方组件库
- 弹层纪律：`Modal` 点蒙层不关、不响应 ESC；可取消的 `ConfirmDialog` 支持 ESC；`Drawer` 右侧 560、ESC 可关

## 测试
- 类型: `npx tsc -b`（必须 0 error）
- 构建: `npm run build`（产物 `dist/`，由内核托管在 `/ui`）
- 走查: `.venv\Scripts\python.exe tools\audit_ui.py` + 无头 Edge 截图对比 `设计稿/`（deviceScaleFactor 2）

## Don't
- **不要**在 `components/` 里 import `screens/`（`tools/check_layers.py` 会红）
- **不要**手改 `src/lib/types.gen.ts`（由 `tools/gen_types.py` 从 `core/schemas.py` 生成）
- **不要**往 `screens/` 里续写巨型组件（超约 300 行先抽 hook 或组件，5.9 就是这么把 StudentMain 从 2452 行拆到 1177 行的）
- **不要**直接 `fetch()` 或走 Tauri `invoke()` 调内核
- **不要**用 `any` / `@ts-ignore` 换 `tsc` 绿灯

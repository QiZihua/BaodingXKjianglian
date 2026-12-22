# AGENTS.md

本项目是面向中学信息技术**操作题**的「练习 + 自动判分 + 课堂讲评」桌面软件：Tauri 2 壳 + Python 内核，
机房 Windows + Office 2010（32 位）、纯局域网。定位与上手步骤见 `README.md`，本文只写动手前必须知道的约定。

## 技术栈
- Language: Python 3.14.8（解释器 `D:\dev\Python314\python.exe`；跑代码/冻结**只用**项目 `.venv`）
- Kernel: FastAPI 0.115.14 + Uvicorn 0.54.0 + pydantic 2.14.4，PyInstaller 6.22.3 冻成 sidecar `xk-core.exe`
- Shell: Tauri 2（CLI 2.12.4）+ Rust stable-msvc（`desktop/src-tauri`）
- Frontend: React 19.3.1 + TypeScript 5.9.3 + Vite 6.4.5 + Tailwind 4.3.3 + shadcn/ui（源码入库）
- DB: SQLite（WAL），教师端 `teacher.db` 30 张表 / 学生端 `records.db`
- Package manager: **npm**（`desktop/package-lock.json` 入库，**只用 npm**）；Python 依赖只装进 `.venv`

## 命令
项目根、普通 PowerShell 执行；Python 一律 `.venv\Scripts\python.exe`。

- 装内核依赖: `D:\dev\Python314\python.exe -m venv .venv` → `.venv\Scripts\python.exe -m pip install -r requirements.txt -r core\requirements.txt`
- 装前端依赖: `cd desktop; npm install`
- 跑内核: `.venv\Scripts\python.exe -m core.main --dev --port 8787`
- 跑前端: `cd desktop; npm run dev`（Vite 5173；界面走本机 HTTP，不走 Tauri IPC）
- 单套回归: `.venv\Scripts\python.exe tools\test_622_mixed_class.py`（按 `tools/test_all.py` 的 SUITES 挑相关套件）
- 全量回归: `.venv\Scripts\python.exe tools\test_all.py`（35 套，出包前才跑；`--ui` 追加表单冒烟）
- 门禁: `.venv\Scripts\python.exe tools\gate.py`（7 步；改前端可 `--quick` 跳回归）
- 版本同步: `.venv\Scripts\python.exe tools\sync_version.py`（`--check` 只校验不写）
- 契约类型: `.venv\Scripts\python.exe tools\gen_types.py --check`
- 文档口径: `.venv\Scripts\python.exe tools\check_docs.py`
- 前端构建: `cd desktop; npm run build`（判据是日志 `dist 已重建` 且 chunk 名变化，不是命令没报错）
- 出包: `powershell -ExecutionPolicy Bypass -File desktop\build-release.ps1 -Root . -OutDir ..\发布\<版本> -Python .\.venv\Scripts\python.exe`

## 目录职责
- `core/` — FastAPI 路由 / 事件 / 任务，`core.spec`、`core.student.spec` 是手写冻结配置；**判分不在这里**
- `src/` — 业务内核：判分算子 `checker/`、题库、成绩、上报、宠物规则 `pet_rules.py`、教师端 `src/teacher/`（`db_parts/` 分域）
- `desktop/src` — `screens/` 页面，`features/` 业务 hook，`components/ui/` 基础件，`lib/api.ts` 是内核唯一出口
- `tools/` — 回归、门禁、出包脚本；`题库/` 与 `课堂记录/` 是运行期按相对路径定位的目录
- `docs/` — `开发手册.md` 是规范与口径唯一真源，`项目记忆.md` 是状态快照，`开发历程/` 是历史

## Do
- 改版本只动 `version.json`，再跑 `tools/sync_version.py`（写七处，含 `Cargo.lock`）
- 改 `core/schemas.py` 后跑 `tools/gen_types.py` 重生成 `desktop/src/lib/types.gen.ts`
- 动过 `core/` 或 `src/` 任一 `.py`（含 `version.py`），打壳前先重冻 sidecar
- 页面/组件只经 `lib/api.ts` 调内核，组件不反向 import `screens/`（`tools/check_layers.py` 守卫）
- 界面先对齐 `设计稿/*.html` 与 `docs/` 说明再写代码，实装后跑 `tools/audit_ui.py`
- 每个版本同步 `README.md`、`docs/开发手册.md`、`信考讲练使用说明.txt` 三处版本口径

## Don't
- **不要**用系统 Python 或裸 `python` 装依赖/冻结（会打出缺包的 sidecar）
- **不要**在沙箱里出包：先 `Remove-Item Env:NODE_OPTIONS`，中文路径先 `subst X: "<项目根>"`
- **不要**手改 `types.gen.ts`、`desktop/node_modules/`、`src-tauri/target/`
- **不要**移动或改名 `题库/`、`课堂记录/`（代码按相对路径与 `parents[2]` 定位）
- **不要**把 `发布/`、`数据清理/`、`课堂记录/`、`binaries/*.exe`、`output/`、`tmp-ui/` 提交进 git
- **不要**为让测试变绿改金标期望值或加 `@ts-ignore`（改期望值等于改验收标准）
- **不要**把判分搬回教师端集中执行（`database is locked` 是结构性故障，ADR-013）

## Git
- 主线单分支 `main`；大改动开 `feat/xxx`、`fix/xxx`，合完删分支
- Commit: conventional commits + 中文主题，例 `fix(6.2.5): 课中学生页只签到未交卷时整班无卡片`
- 中文 message 先写文件再 `git commit -F .git\COMMIT_MSG_TMP.txt`（避开 PowerShell 引号与编码）
- 交付类提交用 `release: <版本> <一句话>`；**小改动也升版本号**（同号 NSIS 不覆盖安装）

## 何时读 README / 子文档
- 项目定位、30 秒上手、目录表 → `README.md`
- ADR、数据库与学情口径、构建发布、设计系统、协议 → `docs/开发手册.md`
- 新会话恢复现场（状态快照 / 踩坑 / 未决事项） → `docs/项目记忆.md`
- 「当初为什么这么做」、论文与复盘素材 → `docs/开发历程/README.md`
- 前端子包细节 → `desktop/AGENTS.md`

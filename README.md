# 信考讲练 6.1.0（当前版本）

面向中学信息技术**操作题**的练习 + 自动判分 + 课堂讲评软件。
机房环境：Windows + Microsoft Office 2010（32 位），不用 WPS。

**当前事实手册：[`docs/开发手册.md`](docs/开发手册.md)** ——
架构决策、数据库与学情口径、构建发布（含踩坑）、开发规范、设计系统、
协议、验证与风险全在里面；只写 5.0.0 起有效的内容。
4.x 阶段计划、3.x 文案冻结表、逐句变更记账见 `docs/归档/开发手册-5.0之前归档.md`；
开发类文档已全部合并进 `docs/开发手册.md`（唯一真源）。
新设备环境搭建见手册「5.1 环境自检与工具链」，日常自检跑 `tools/check-env.ps1`。

> 启动时会有一段约 **5.6 秒**过场动画：圆环一笔描出 → 对勾落笔 → 牌匾上下两条线长出 →
> 产品名浮起 → **邮箱 `liyang_lssz@outlook.com`（28px 大字，字距展开 + 下划线扫过）** → 静止 1.85 秒 → 淡出。
> 全程无闪烁/呼吸特效。预览：`docs/启动动画-预览.html`（含「立即重播」按钮）。

## 30 秒上手

新设备先跑一次环境自检，缺什么它会直接列出来：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\check-env.ps1
```

```powershell
# 前端
cd desktop && npm install && npm run dev      # http://127.0.0.1:5173

# 内核（浏览器直连调试；用项目专用虚拟环境，不用系统 Python）
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m core.main --dev --port 8787

# 出安装包（必须在普通 PowerShell，不要在沙箱里）
cd desktop
powershell -ExecutionPolicy Bypass -File .\build-shell.ps1 -Entry student -Bundle
powershell -ExecutionPolicy Bypass -File .\build-shell.ps1 -Entry teacher -Bundle
# 或用一键脚本：同时重打 sidecar、双端出包、收集到 发布\<版本>\ 并生成 SHA256SUMS
powershell -ExecutionPolicy Bypass -File .\build-release.ps1 -Root . -OutDir "..\发布\6.1.0" -Python ".\.venv\Scripts\python.exe"
```

产物：`desktop\src-tauri\target\release\bundle\nsis\信考讲练{学生端,教师端}_6.1.0_x64-setup.exe`。
**改过 `core/` 或 `src/` 下任何 .py，打壳之前必须先重打 sidecar**，否则装出来是旧内核。

**5.8 沿革**：5.8.0 版本基线（产物见 `发布/5.8.0/`）；5.8.1 碎片商店改为
「购买 → 使用」两步兑换；5.8.2 奖励通知链路大修 + 兑换两步化收口 + 真机三问题修复；
5.8.3 教师端前端全量审查修复（可访问性、布局细节、token/SVG/tab 语义、遮罩与超限提示），
并修复宠物页课中全空与内核未连接红条；5.8.4 教师端宠物页按设计稿重构（真聚合指标带 / 学生队列 / 学生卡 / 课堂高光 / 规则抽屉三段式），宠物权限简化为单一开关，并收敛 19100 信任模型（会话票据 + HMAC + 合理性校验）、判分金标回归与文档真源校验，另修碎片商店盲盒券"使用后无奖励"。发版哈希见 `发布/5.8.4/SHA256SUMS.txt`（2026-12-15 出包）；5.8.5 补齐宠物经济二、三批修复（任务进度认规范名、下架/已拥有券原价退碎片、指标与排序口径、羁绊生效、扣费幂等、限购剩余次数、下课自动结算未领奖励），并新增双端联调冒烟 `tools/e2e_pets.py`。5.8.6 修「轮询不认人」——上报按名单认人、轮询却按学生自报的班级名/姓名查，差一个字就学生端 0 星、图鉴空、兑换的道具「用了没奖励」而老师那边全正常；同批教师端宠物页把学生卡头像改成机号、快捷补发条移到详情卡顶部（按钮不再随流水下移）。5.8.7 按设计稿 `docs/5.8.7-加星与课堂任务结算改造设计.md` 改两条经济规则：单题星收紧为「彩蛋制」（满分且用时 ≤120 秒才给，星显示在彩蛋窗里、分三态确认到账），课堂任务收束为「下发弹窗只填一个总星数 S」——本轮 T 题全对拿满 S，否则 `floor(S×全对题数/T)`，完成即结算、截止/下课兜底、彩蛋窗播报，学生端宠物面板的「任务」页整页删除（学生不用查看进度、也不用点领取）。5.8.8 把宠物经济**全部内置**：单抽 10★、出蛋 60%、保底 5 抽、碎片 18=1★（星礼包口径），商品与 5 条羁绊写进 `src/pet_rules.py`，教师端「规则」抽屉改为只读说明，`PUT /teacher/pet/config|shop|bonds` 一律返回 LOCKED，老库里被改过的数值启动时按版本号覆盖回内置值；同批把 5.8.7 设计稿落地：彩蛋窗的本题星并入成绩条同一行（三态原地替换、卡高不变）、任务结算窗从米白卡换成与彩蛋层同族的深蓝卡、教师端下发弹窗奖励区改成「预设星胶囊 + 换算预览」。 5.8.9 修两处 5.8.8 遗留：① 星尘礼包碎片折算由 18 碎片 = 1★ 下调为 **2 碎片 = 1★**（10★ = 20 碎片，仍略贵于 16 碎片换 1 抽，只作「差几颗星凑一抽」的补差，不再是与盲盒券相差 11 倍的陷阱定价），盲盒券 16、稀有蛋 48、指定稀有宠物 120 保持不动；② 最后一题触发彩蛋时若本轮任务结算同时到达，两张卡会叠在一起（结算卡躲在彩蛋后面、彩蛋一收已烧掉一半停留时间），改为渲染层互斥——彩蛋窗开着时结算卡不渲染不计时，收起后重新计满 7 秒。 同批还修：截止结算按 `deadline_ts` 封口（截止后补做的题不再计入完成度、达成时间越界不再兜成满额）、结算卡按 reason 分「本轮时间到 / 本轮任务结束 / 已结算」且 0 星改中性「本轮未产生星」、结算卡误用彩蛋关键帧导致整体偏左上（新增 `xk-settle-pop` 原地弹入）。

**5.9 结构重构**（无功能变化）：按 `docs/5.9-深度优化计划.md` 做内聚/解耦，分四期落地。
P0 统一轮询节奏（`lib/poll.ts`，`setInterval` 22 → 16 处）、开关状态（`lib/useToggleFlag.ts`）、
版本真源收成 `version.json` 一处（`tools/sync_version.py` 写六处）、出包门禁 `tools/gate.py`。
P1 把 `StudentMain.tsx` 从 2,452 行拆到 1,177 行：仪式层（彩蛋+本轮结算）、下发、判分、
题面浮窗各自成 hook，顶栏/连接条/题目树/最近记录/题面卡/操作条各自成组件，全部纯搬移不改行为；
新增 `tools/check_layers.py` 挡住「组件反引页面」（据此把 `RewardPage`/`RosterPage` 下沉到
`features/teacher`、学生卡片下沉到 `components/teacher/students`）。P2 把
`db_parts/features.py`（1,105 行）按域拆成 `tasks.py` / `shop.py` / `bonds.py` + `_feat_common.py`，
`features.py` 退成 59 行门面，173 个方法名与方法派发不变。P3 新增 `tools/gen_types.py`：
从 `core/schemas.py` 的 62 个 pydantic 模型生成 `desktop/src/lib/types.gen.ts`，
`--check` 进门禁查契约漂移。门禁从 5 步扩到 7 步（版本 / 依赖边界 / 契约 / 前端类型 /
后端回归 21 套 / 宠物端到端 / 文档），结论只有「可以出包 / 不能出包」。

**5.10 题库热更新**：学生端每次开机从教师端**整包**同步题库
（`src/content_sync.py` ↔ `src/teacher/content_service.py`，HTTP 19101，被占用顺延到
19110）。同步是原子替换——先给旧目录改名再 rename 新目录，失败不留半个题库；
包体经 XKE1 混淆、密钥随清单下发；版本锁保证一堂课只认一套题，下课自动解锁。
设置页「题库与判分」因此多了「内容分发」卡，改完题点「重新生成内容包」即出更新总结。

**5.11 题库 + 评分综合热更新**：题库目录可以再带一份 `.judge/`（`ruleengine.py` +
`checker/` 全套），于是判分**算法**也跟着走热更新，不再只有"评分点/分值"能换。
加载在 `src/judge_pkg.py`：先逐文件编译查语法，再用当前题库的真实样题与内置引擎
对拍自检，运行期任何异常回退内置——最坏是「用旧算法判」，不会是「判不了分」。
`.judge` 就在题库目录里，内容指纹天然覆盖它，评分一改全班开机自动重拉。
配套 `src/teacher/bank_import.py` 做「预检 → 二次确认 → 替换留档」的导入流程
（旧题库整份进 `题库/_备份`，可手动拿回），设置页「本机题库」新增「导入内容包…」，
预检会报题数、题型中文名、体积、评分模块自检结果，坏包与课中一律拦下。

**6.0 设置页重排 + 内容版本改时间名**：设置页「题库与判分」按老师的动作顺序重写
（状态条 → 换内容 → 让它生效 → 发给学生 → 判分小卡 → 折叠的细节与排障），
三张卡五个按钮收成一条主线三个按钮。内容版本不再显示 8 位指纹，改成
「12-17 17:03」这种时间名：指纹一个字节没动（学生端比对、打包缓存、节流全还按它），
只是多记一份「这个指纹第一次启用的时刻」，同一份内容反复重新生成名字不变，
换回旧题库名字也回到当初那一刻；同一分钟内换两次自动补到秒，不会两个版本同一个名。
教师端设置页、更新总结、导入预检、学生端同步提示与「关于」窗口用的是同一个名字。

## 新设备开发环境（2026-11-11 补齐）

| 组件 | 本机位置 | 备注 |
| --- | --- | --- |
| Python | `D:\dev\Python314\python.exe` | 3.14.8；**只因它创建了 `.venv\`，冻结/打包一律用 `.venv\Scripts\python.exe`** |
| Rust | `%USERPROFILE%\.cargo\bin\cargo.exe` | stable-msvc；crates 走 rsproxy 镜像 |
| Node / npm | `%USERPROFILE%\.workbuddy\binaries\node\versions\22.22.2-6` | WorkBuddy 自带，已加入用户级 PATH |
| VS Build Tools | `D:\VSBuildTools` | 「使用 C++ 的桌面开发」+ Windows 11 SDK |
| WebView2 / Edge | 系统自带 | 运行时 149 + Edge 157，设计稿截图也用它 |
| Git | WorkBuddy PortableGit 2.55 | `git` 可用 |

用户级 PATH 已加入 Node、cargo、Python。`build-shell.ps1` 会自动探测 VS / cargo / npm，
个别机器找不到时设 `VS_BUILDTOOLS`、`CARGO_HOME` 环境变量即可。

## 目录

| 目录 | 内容 |
| --- | --- |
| `core/` | 4.0 内核（FastAPI + WebSocket，打包成 sidecar） |
| `src/` | 业务内核：判分算子 / 题库 / 成绩 / 上报 / 虚拟盘 |
| `desktop/` | Tauri 2 壳 + React 19 前端 + 构建脚本 |
| `tools/` | 题库打包与转储、判分对比、接口验证、环境自检脚本 |
| `data/` | 图标 / 题库转储 / 默认题库 zip |
| `题库/` | 题库源（`question.mdb` + 素材）；**打包脚本按相对路径引用，不能移动** |
| `发布/` | 各版本交付物（安装包 + `SHA256SUMS.txt`），4.0.1 ~ 5.8.4 统一在此 |
| `课堂记录/` | 开发态课堂归档；代码按 `parents[2] / "课堂记录"` 定位，**不能移动** |
| `docs/` | 开发手册 + 设计稿截图 + 启动动画预览 |
| `.venv/` | 项目专用虚拟环境（不入库） |

工作区外层另有 `设计稿/`（HTML + PNG 评审稿）、`宣传图/`、`logs/`（历史构建日志）。

## 开源协议

[MIT License](LICENSE) — 自由使用、修改与分发，保留原始版权声明即可。
作者：李阳（Copyright (c) 2026 李阳）。
开源仓库：https://github.com/QiZihua/BaodingXKjianglian

## 贡献

欢迎提交 Issue 与 PR。大型改动请先阅读 [`docs/开发手册.md`](docs/开发手册.md) 中的架构决策与开发规范。

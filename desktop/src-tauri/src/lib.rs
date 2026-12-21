//! 信考讲练 5.5.1 · Tauri 壳
//!
//! 职责只有三件，其余一律不碰（判分、题库、网络全在 Python 内核里）：
//!   1. 开窗口，加载前端（dev 走 vite，prod 用打包产物）；
//!   2. 拉起 sidecar `xk-core`，读它 stdout 的 `XKREADY {port,token}`；
//!   3. 把 `baseUrl/token/entry` 注入 `window.__XK__`，前端据此连内核；
//!      退出时确保子进程被回收（不留孤儿进程占端口和 Z: 盘）。
//!
//! 时序（和前端约定好的）：
//!   窗口先创建 → 立刻注入 entry（前端最多等 2.5s）→ 起 sidecar →
//!   拿到端口再注入 baseUrl/token（前端 api 层会等最多 16s）。
//!
//! ★ 为什么注入要"重复 6 秒"而不是注入一次：
//!   `win.eval` 在页面还没 load 完时执行，脚本可能落在被丢弃的旧文档上，
//!   看起来"注入了但前端收不到"。第一次接壳时就是这个症状：entry 丢了，
//!   教师端被当成学生端启动。这里改成一个短循环，把最新状态反复 Object.assign
//!   上去（幂等），代价是 40 次 eval，可以忽略。

use std::io::Write;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

/// 日志：release 版是 GUI 子系统，没有控制台，eprintln 无人接收。
/// 同时写一份到 %TEMP%\xk-shell.log —— 内核起不来时这是唯一线索。
fn log(msg: &str) {
    eprintln!("{msg}");
    let path = std::env::temp_dir().join("xk-shell.log");
    // ★ 日志文件**限量**：内核每 2.5 秒一条轮询日志，一节课下来能写好几 MB，
    //   每次启动都追加 → 文件无限涨。超过上限就轮换一份（保留 .1）。
    //   （这是排查问题时的主要线索，不能删；但也不能让它把磁盘吃满。）
    const MAX_BYTES: u64 = 2 * 1024 * 1024;
    if let Ok(meta) = std::fs::metadata(&path) {
        if meta.len() > MAX_BYTES {
            let _ = std::fs::rename(&path, path.with_extension("log.1"));
        }
    }
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
    {
        let _ = writeln!(f, "{msg}");
    }
}

/// 注入给前端的配置（entry 固定，baseUrl/token 由 sidecar 启动行补上）
#[derive(Default)]
struct Boot {
    entry: String,
    base_url: Option<String>,
    token: Option<String>,
}

/// 壳持有的运行时状态
struct ShellState {
    boot: Mutex<Boot>,
    /// ★ 620：内置 / 外置两种内核统一成 CoreProc（都有 kill）
    child: Mutex<Option<CoreProc>>,
    /// 题面浮窗当前显示的题面（主窗口 → 壳 → 浮窗）
    float: Mutex<Option<serde_json::Value>>,
    /// 操作提示窗当前显示的提示卡（主窗口/浮窗 → 壳 → 提示窗）
    hint: Mutex<Option<serde_json::Value>>,
    /// 本轮已打开过提示卡的题号（跨 webview：浮窗确认后记入，主窗口判分前读回）
    hint_used: Mutex<Vec<i64>>,
    /// 托盘是否真的建起来了（没建起来就**不能**把窗口藏起来，否则软件人间蒸发）
    tray_ok: Mutex<bool>,
    /// 是否正在弹「关闭时怎么办」的确认框（连点 X 别叠出一堆对话框）
    asking_close: Mutex<bool>,
    /// ★ 2026-12-10：壳是否正在退出（退出时看门狗不能再把内核拉起来）
    quitting: Mutex<bool>,
    /// 内核代数：每次重启 +1，前端据此知道"内核换了一个"，别抱着旧端口不放
    epoch: Mutex<u32>,
    /// 老师从托盘点了「重启内核」：看门狗据此立刻拉起，不走 5 秒起步的退避
    restart_req: Mutex<bool>,
    /// ★ 620：本次运行里外置内核已被判坏（起不来或就绪后秒退），后面一律用内置，
    ///   避免同一次运行里反复在坏内核上撞 5 次、把启动拖成白屏。
    external_failed: Mutex<bool>,
    /// ★ 6.4.1：主窗口是否已经切到外置界面（每个进程只切一次，避免内核重启时
    ///   把界面刷掉——那会在课上把老师的作答状态清空）。
    web_done: Mutex<bool>,
}

impl ShellState {
    fn new() -> Self {
        ShellState {
            boot: Mutex::new(Boot::default()),
            child: Mutex::new(None),
            float: Mutex::new(None),
            hint: Mutex::new(None),
            hint_used: Mutex::new(Vec::new()),
            tray_ok: Mutex::new(false),
            asking_close: Mutex::new(false),
            quitting: Mutex::new(false),
            epoch: Mutex::new(0),
            restart_req: Mutex::new(false),
            external_failed: Mutex::new(false),
            web_done: Mutex::new(false),
        }
    }

    /// 把当前状态拼成一段幂等的注入脚本
    fn js(&self) -> String {
        let b = self.boot.lock().unwrap();
        let mut parts = vec![format!("entry: \"{}\"", b.entry)];
        if let Some(base) = &b.base_url {
            parts.push(format!("baseUrl: \"{}\"", base));
        }
        if let Some(t) = &b.token {
            parts.push(format!("token: \"{}\"", t));
        }
        format!(
            "window.__XK__ = Object.assign({{}}, window.__XK__, {{{}}});",
            parts.join(", ")
        )
    }
}

/// 入口：编译期写死（两端各一个安装包），运行时环境变量可以覆盖（开发调试用）。
///
/// 优先级：运行时 XK_ENTRY > 编译期 XK_ENTRY_BUILD > student。
fn entry_kind() -> &'static str {
    match std::env::var("XK_ENTRY").as_deref() {
        Ok("teacher") => "teacher",
        Ok("teach") => "teach",
        Ok("offline") => "offline",
        _ => match env!("XK_ENTRY_BUILD") {
            "teacher" => "teacher",
            "teach" => "teach",
            "offline" => "offline",
            _ => "student",
        },
    }
}

/* ==========================================================================
   题面浮窗（3.x practice/floatwin 的 4.0 版）

   打开素材做题时 Office 会盖住主界面，学生看不到题面。3.x 用一个置顶的
   Qt 顶层窗口把题面单独浮出来；4.0 的界面是 WebView，所以这里由壳开
   **第二个原生窗口**（置顶、不占任务栏、可拖动），内容还是同一段题面。

   数据流：主窗口 → 壳（ShellState.float）→ eval 推进浮窗。
   用 eval 而不是事件总线，是为了让壳这边不依赖 @tauri-apps/api；
   浮窗页面轮询 window.__XK_FLOAT_Q__ 读内容。
   ========================================================================== */

/// 浮窗宽度（与 3.x 一致：470）
const FLOAT_W: f64 = 470.0;
const FLOAT_H: f64 = 320.0;

/// 题面内容 → 一段注入脚本
///
/// ★ initialization_script 必须在页面脚本之前跑：浮窗靠它打上
///   `window.__XK_FLOAT__` 标记来决定"渲染浮窗页面还是主界面"，
///   页面加载后再 eval 就晚了（那时已经在渲染主界面了）。
fn float_script(payload: Option<&serde_json::Value>) -> String {
    let q = payload.cloned().unwrap_or(serde_json::Value::Null);
    format!(
        "window.__XK_FLOAT__ = true; window.__XK_FLOAT_Q__ = {};",
        q
    )
}

/// 浮窗默认位置：主屏**工作区**右下角（3.x 也是右下角）。
///
/// ★ 用 work_area 而不是整块屏幕：任务栏占掉的那一条别压住，
///   浮窗整个躲在任务栏后面就等于看不见了。
/// ★ work_area() 给的是物理像素，除以 scale_factor 才是 Tauri 定位用的逻辑像素。
fn float_default_pos(app: &tauri::AppHandle) -> (f64, f64) {
    if let Ok(Some(m)) = app.primary_monitor() {
        let scale = m.scale_factor();
        let wa = *m.work_area();
        // PhysicalRect 的字段是 position/size，没有 width()/height() 方法
        let sw = wa.size.width as f64 / scale;
        let sh = wa.size.height as f64 / scale;
        let sx = wa.position.x as f64 / scale;
        let sy = wa.position.y as f64 / scale;
        return (sx + sw - FLOAT_W - 16.0, sy + sh - FLOAT_H - 16.0);
    }
    (120.0, 120.0)
}

/// 开一个题面浮窗
fn build_float_window(app: &tauri::AppHandle, script: &str) -> Result<(), String> {
    let (x, y) = float_default_pos(app);
    let win = WebviewWindowBuilder::new(app, "float", web_url(app))
        .title("题面")
        .inner_size(FLOAT_W, FLOAT_H)
        .min_inner_size(320.0, 160.0)
        .position(x, y)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(true)
        .decorations(false)
        // 浮窗不抢焦点：学生正开着 Office 打字，被抢走很烦（3.x 同款处理）
        .focused(false)
        .initialization_script(script)
        .build()
        .map_err(|e| e.to_string())?;
    let _ = win.set_always_on_top(true);
    Ok(())
}

/// 记下题面并推进浮窗。
///
/// ★ 只更新内容，**不负责显示**：浮窗上的 ✕ 关掉之后，主窗口下一次换题
///   不该把它又弹出来。返回值 = 浮窗当前是否可见，主窗口据此同步按钮状态。
#[tauri::command]
fn float_set(app: tauri::AppHandle, payload: Option<serde_json::Value>) -> bool {
    let script = float_script(payload.as_ref());
    if let Some(st) = app.try_state::<ShellState>() {
        *st.float.lock().unwrap() = payload;
    }
    if let Some(win) = app.get_webview_window("float") {
        let _ = win.eval(script.clone());
        return win.is_visible().unwrap_or(false);
    }
    false
}

/// 题面浮窗当前是否可见。
///
/// ★ 为什么需要它：浮窗上的 ✕ 只是把窗口 hide 掉，**主窗口并不知道**
///   （两个 webview 各自独立）。主窗口的「题面浮窗已开」按钮于是停在
///   "已开"，学生以为还浮着，再点一次却变成"打开"——状态与事实相反。
///   主窗口在按钮为"已开"时轻量查这个命令（本地 IPC，1.5s 一次），
///   发现已经不可见就把按钮状态复位。
#[tauri::command]
fn float_visible(app: tauri::AppHandle) -> bool {
    app.get_webview_window("float")
        .and_then(|w| w.is_visible().ok())
        .unwrap_or(false)
}

/// 收起题面浮窗（浮窗上的 ✕ 按钮走这里）
#[tauri::command]
fn float_hide(app: tauri::AppHandle) -> bool {
    if let Some(win) = app.get_webview_window("float") {
        let _ = win.hide();
        return true;
    }
    false
}

/// 开/关题面浮窗。返回 true = 现在是"开着"。
///
/// ★ 必须是 **async command**（理由同 float_show）：``build()`` 要等 event loop
///   处理"创建窗口"，在同步 command 里等就是死锁 —— 浮窗会建出来但永远
///   白屏（这正是 3.x 用户反馈过的现象）。
#[tauri::command]
async fn float_toggle(app: tauri::AppHandle, payload: Option<serde_json::Value>) -> bool {
    let script = float_script(payload.as_ref());
    if let Some(st) = app.try_state::<ShellState>() {
        *st.float.lock().unwrap() = payload.clone();
    }
    if let Some(win) = app.get_webview_window("float") {
        // 已经开着 → 关掉（3.x 的「题面浮窗」也是开关）
        if win.is_visible().unwrap_or(false) {
            let _ = win.hide();
            return false;
        }
        let _ = win.eval(script.clone());
        let _ = win.show();
        return true;
    }
    match build_float_window(&app, &script) {
        Ok(()) => true,
        Err(e) => {
            log(&format!("[shell] 题面浮窗创建失败：{e}"));
            false
        }
    }
}

/// 重启内核（教师端设置页「运行诊断」里的按钮 / 托盘同款动作）。
///
/// 卡住时的最短恢复路径：杀掉当前内核 → 看门狗 1 秒后拉新的
/// （新内核会重新拿单实例锁、重新绑 19100/19101）。
#[tauri::command]
fn restart_core(app: tauri::AppHandle) -> bool {
    log("[shell] 界面请求「重启内核」");
    if let Some(st) = app.try_state::<ShellState>() {
        *st.restart_req.lock().unwrap() = true;
        {
            let mut b = st.boot.lock().unwrap();
            b.base_url = None;
            b.token = None;
        }
        if let Some(child) = st.child.lock().unwrap().take() {
            child.kill();
            return true;
        }
        // 没有子进程句柄（内核已经死了/看门狗还在退避）→ 直接催它起来
        return false;
    }
    false
}

/// 显示题面浮窗（不切换）。打开本题成功后由主窗口调用 ——
/// Office 会盖住主界面，得把题面浮出来才能边看边做（3.x `_on_opened` 同款）。
#[tauri::command]
async fn float_show(app: tauri::AppHandle, payload: Option<serde_json::Value>) -> bool {
    let script = float_script(payload.as_ref());
    if let Some(st) = app.try_state::<ShellState>() {
        *st.float.lock().unwrap() = payload.clone();
    }
    if let Some(win) = app.get_webview_window("float") {
        let _ = win.eval(script.clone());
        let _ = win.show();
        return true;
    }
    match build_float_window(&app, &script) {
        Ok(()) => true,
        Err(e) => {
            log(&format!("[shell] 题面浮窗创建失败：{e}"));
            false
        }
    }
}

/* ==========================================================================
   操作提示窗（提示卡）

   做题时 Office 盖住主界面，学生忘了某个操作可以点开提示卡看路径。
   与题面浮窗一样由壳开**第三个独立原生置顶窗**：居中、不抢焦点、不占
   任务栏；与浮窗同时在时，提示窗打开后 raise 压在浮窗之上。

   数据流与浮窗一致：主窗口 → 壳（ShellState.hint）→ eval 推进提示窗；
   提示窗页面轮询 window.__XK_HINT_Q__ 读预置内容，不再回连内核。
   ========================================================================== */

/// 提示窗尺寸（路径卡片，可拖动可调大小）
const HINT_W: f64 = 480.0;
const HINT_H: f64 = 420.0;

/// 提示窗页面标记 + 内核配置（页面脚本之前跑）
fn hint_script(app: &tauri::AppHandle, payload: Option<&serde_json::Value>) -> String {
    let boot = app
        .try_state::<ShellState>()
        .map(|st| st.js())
        .unwrap_or_default();
    let q = payload.cloned().unwrap_or(serde_json::Value::Null);
    format!(
        "window.__XK_HINT__ = true; window.__XK_HINT_Q__ = {}; {}",
        q, boot
    )
}

/// 屏幕正中坐标（按主屏逻辑像素算，与通知窗同口径）
fn hint_center(app: &tauri::AppHandle) -> (f64, f64) {
    if let Ok(Some(m)) = app.primary_monitor() {
        let scale = m.scale_factor();
        let size = m.size();
        let pos = m.position();
        let sw = size.width as f64 / scale;
        let sh = size.height as f64 / scale;
        let sx = pos.x as f64 / scale;
        let sy = pos.y as f64 / scale;
        return (
            sx + (sw - HINT_W) / 2.0,
            sy + (sh - HINT_H) / 2.0,
        );
    }
    (200.0, 200.0)
}

/// 开一个操作提示窗
fn build_hint_window(app: &tauri::AppHandle, script: &str) -> Result<(), String> {
    let (x, y) = hint_center(app);
    let win = WebviewWindowBuilder::new(app, "hint", web_url(app))
        .title("操作提示")
        .inner_size(HINT_W, HINT_H)
        .min_inner_size(360.0, 220.0)
        .position(x, y)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(true)
        .decorations(false)
        // 提示窗不抢焦点：学生正开着 Office 打字，被抢走很烦
        .focused(false)
        .initialization_script(script)
        .build()
        .map_err(|e| e.to_string())?;
    let _ = win.set_always_on_top(true);
    Ok(())
}

/// 记下提示卡并推进提示窗（只更新内容，不负责显示）。
#[tauri::command]
fn hint_set(app: tauri::AppHandle, payload: Option<serde_json::Value>) -> bool {
    let script = hint_script(&app, payload.as_ref());
    if let Some(st) = app.try_state::<ShellState>() {
        *st.hint.lock().unwrap() = payload;
    }
    if let Some(win) = app.get_webview_window("hint") {
        let _ = win.eval(script.clone());
        return win.is_visible().unwrap_or(false);
    }
    false
}

/// 提示窗当前是否可见（主窗口按钮状态复位用）。
#[tauri::command]
fn hint_visible(app: tauri::AppHandle) -> bool {
    app.get_webview_window("hint")
        .and_then(|w| w.is_visible().ok())
        .unwrap_or(false)
}

/// 收起提示窗（提示窗上的 ✕ 按钮走这里）。
#[tauri::command]
fn hint_hide(app: tauri::AppHandle) -> bool {
    if let Some(win) = app.get_webview_window("hint") {
        let _ = win.hide();
        return true;
    }
    false
}

/// 显示提示窗（不切换）。async 理由同 float_show：build() 要等 event loop。
#[tauri::command]
async fn hint_show(app: tauri::AppHandle, payload: Option<serde_json::Value>) -> bool {
    let script = hint_script(&app, payload.as_ref());
    if let Some(st) = app.try_state::<ShellState>() {
        // 不传 payload 时保留壳里已预置的本题提示卡（浮窗入口只负责拉起窗口）
        if let Some(p) = payload {
            *st.hint.lock().unwrap() = Some(p);
        }
    }
    if let Some(win) = app.get_webview_window("hint") {
        let _ = win.eval(script.clone());
        let _ = win.show();
        // 两个置顶窗同时在时，后 show 的提示窗压在浮窗之上（Tauri 2 无 raise API）
        return true;
    }
    match build_hint_window(&app, &script) {
        Ok(()) => true,
        Err(e) => {
            log(&format!("[shell] 提示窗创建失败：{e}"));
            false
        }
    }
}

/// 开/关提示窗。返回 true = 现在是"开着"。
#[tauri::command]
async fn hint_toggle(app: tauri::AppHandle, payload: Option<serde_json::Value>) -> bool {
    let script = hint_script(&app, payload.as_ref());
    if let Some(st) = app.try_state::<ShellState>() {
        if let Some(p) = payload {
            *st.hint.lock().unwrap() = Some(p);
        }
    }
    if let Some(win) = app.get_webview_window("hint") {
        if win.is_visible().unwrap_or(false) {
            let _ = win.hide();
            return false;
        }
        let _ = win.eval(script.clone());
        let _ = win.show();
        // 后 show 的提示窗压在浮窗之上（Tauri 2 无 raise API）
        return true;
    }
    match build_hint_window(&app, &script) {
        Ok(()) => true,
        Err(e) => {
            log(&format!("[shell] 提示窗创建失败：{e}"));
            false
        }
    }
}

/// 记下本题已用过提示卡（浮窗确认「仍然查看提示」后调用）。去重，不重复入列。
#[tauri::command]
fn hint_mark_used(app: tauri::AppHandle, qid: i64) {
    if let Some(st) = app.try_state::<ShellState>() {
        let mut used = st.hint_used.lock().unwrap();
        if !used.contains(&qid) {
            used.push(qid);
        }
    }
}

/// 取本轮用过提示卡的题号列表（主窗口并入本地 usedHint）。
#[tauri::command]
fn hint_used_list(app: tauri::AppHandle) -> Vec<i64> {
    match app.try_state::<ShellState>() {
        Some(st) => st.hint_used.lock().unwrap().clone(),
        None => Vec::new(),
    }
}

/// 清空本轮用过提示卡的记录（新一轮下发时调用）。
#[tauri::command]
fn hint_clear_used(app: tauri::AppHandle) {
    if let Some(st) = app.try_state::<ShellState>() {
        st.hint_used.lock().unwrap().clear();
    }
}

/* ==========================================================================
   讲题窗口（B01）

   3.x 的讲题是**独立进程**（teacher_main.py --teach），保护是：
   「讲题时 Office 崩了不会拖垮正在收数据的教师端监控」。
   4.0 同款：教师端点按钮 → 拉起同目录下的 xk-teach.exe（内核 --mode teach）。

   为什么必须独立进程（而不是教师端再开一个窗口）：
     · 内核的 mode 是**进程级**的 —— 讲题要挂练习盘、要独立数据目录，
       教师监控不要练习盘，两者不能共用一个内核；
     · 讲题时 Office 崩了不能带走教师端正在收成绩的内核。
   ========================================================================== */

/// 拉起讲题窗口（xk-teach.exe）。
///
/// 返回 Ok(()) = 已经起来了；Err(msg) = 没找到 exe，给界面一句能看懂的提示。
#[tauri::command]
async fn teach_open(app: tauri::AppHandle) -> Result<(), String> {
    // ★ 4.0：讲题是**教师端里的第二个原生窗口**（同一进程、同一内核）。
    //   为什么不再拉独立 exe：
    //     · 老师在一个程序里既看全班成绩、又打开素材讲题 —— 符合直觉；
    //     · 讲题与收成绩共用同一个内核 → 下发的题直接进教师端的 assign 表，
    //       不用再绕回环 TCP；
    //     · 少一个 exe = 少一份安装、少一个单实例 identifier、少一处
    //       "找不到 exe" 的故障点。
    //   代价：教师机上也会出现练习盘 Z:（讲题要开素材，这是必须的）。
    //   （3.x 也是「教师端 → 点讲题 → 另一个窗口」，只是那边是独立进程。）
    // ★ 讲题窗口是**启动之后**才开的：壳的注入循环只跑开头 6 秒
    //   （inject_loop 40×150ms），那时这个窗口还不存在。所以必须像
    //   「老师的消息」窗一样，建窗时就把 baseUrl / token 塞进
    //   initialization_script —— 否则前端 window.__XK__ 里没有 baseUrl，
    //   fetch 走相对路径 → 命中 Tauri 的 index.html（HTTP 200 但不是 JSON）→
    //   界面报「内核返回了无法解析的内容（HTTP 200）」，题库退回演示数据。
    //   （2026-11 机房实测：讲题窗口一打开就"内核未连接"，正是这个原因。）
    let boot = app
        .try_state::<ShellState>()
        .map(|st| st.js())
        .unwrap_or_default();
    let script = format!("window.__XK_TEACH__ = true; {}", boot);

    // 已经开过就唤起，别报"窗口已存在"
    if let Some(win) = app.get_webview_window("teach") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
        return Ok(());
    }

    let win = WebviewWindowBuilder::new(&app, "teach", web_url(&app))
        .title("信考讲练教师端 · 讲题")
        .inner_size(1180.0, 820.0)
        .min_inner_size(900.0, 640.0)
        .center()
        .resizable(true)
        .initialization_script(&script)
        .build()
        .map_err(|e| format!("开讲题窗口失败：{e}"))?;
    log("[shell] 已开讲题窗口（教师端内的第二个窗口，同一内核）");
    let _ = win;
    Ok(())
}

/// 挑一个文件（成绩包导入用）。
///
/// 返回 Some(路径) = 老师选好了；None = 取消了。
/// 只给 .json —— 3.x 导入的也是成绩包，不是随便什么文件。
#[tauri::command]
async fn pick_file(app: tauri::AppHandle, title: Option<String>) -> Option<String> {
    use tauri_plugin_dialog::DialogExt;
    let (tx, rx) = std::sync::mpsc::channel();
    app.dialog()
        .file()
        .set_title(title.as_deref().unwrap_or("选择成绩包"))
        .add_filter("成绩包", &["json"])
        .pick_file(move |p| {
            let _ = tx.send(p.map(|f| f.to_string()));
        });
    rx.recv().ok().flatten()
}

/// 挑一个内容包（.zip）—— 换题库 / 换评分用。
///
/// 与 pick_file 分开：那边只认 .json（成绩包），别让老师在这里选错东西。
#[tauri::command]
async fn pick_content_pkg(app: tauri::AppHandle, title: Option<String>) -> Option<String> {
    use tauri_plugin_dialog::DialogExt;
    let (tx, rx) = std::sync::mpsc::channel();
    app.dialog()
        .file()
        .set_title(title.as_deref().unwrap_or("选择内容包"))
        .add_filter("内容包", &["zip"])
        .pick_file(move |p| {
            let _ = tx.send(p.map(|f| f.to_string()));
        });
    rx.recv().ok().flatten()
}

/// 挑一个更新包（.xkupd）—— 6.4.2 设置 →「程序更新」用。
///
/// 与 pick_content_pkg 分开：那边是换题库（.zip），这边是换程序，选错东西的后果
/// 差很远，所以对话框的过滤器也分开。6.4.3 起这里只列 `*.xkupd`：6.4.2 放行了
/// `zip`，结果老师在"程序更新"里能选中题库包，等着装内核其实在换题。
#[tauri::command]
async fn pick_update_pkg(app: tauri::AppHandle, title: Option<String>) -> Option<String> {
    use tauri_plugin_dialog::DialogExt;
    let (tx, rx) = std::sync::mpsc::channel();
    app.dialog()
        .file()
        .set_title(title.as_deref().unwrap_or("选择程序更新包（.xkupd）"))
        .add_filter("程序更新包", &["xkupd"])
        .pick_file(move |p| {
            let _ = tx.send(p.map(|f| f.to_string()));
        });
    rx.recv().ok().flatten()
}

/// 重启整个软件（装完更新包之后用）。
///
/// ★ 为什么不是 restart_core：外置内核与外置界面都在**启动时**才解析
///   （壳的 `web_url` / `boot_core` 只跑一次），只重启内核不会把界面换过去。
///   这里直接让进程整体重启，和老师手动关掉再打开等价，但不用他自己动手。
#[tauri::command]
fn relaunch_app(app: tauri::AppHandle) {
    log("[shell] 收到重启请求（装完更新包），正在重启…");
    app.restart();
}

/// 在资源管理器里定位到某个文件（把它选中，而不是只打开文件夹）。
/// 「导出运行日志」之后要让老师一眼看到那个 zip 在哪，比只打开目录省事。
#[tauri::command]
async fn reveal_path(path: String) -> bool {
    let p = std::path::PathBuf::from(&path);
    if !p.exists() {
        return false;
    }
    #[cfg(windows)]
    {
        // explorer 的 /select, 后面跟带引号的完整路径；不加引号遇到空格会截断
        let arg = format!("/select,\"{}\"", p.display());
        let _ = std::process::Command::new("explorer").arg(arg).spawn();
        true
    }
    #[cfg(not(windows))]
    {
        let _ = p;
        false
    }
}

/// 挑一个文件夹 —— 题库也可以直接是解开的文件夹。
#[tauri::command]
async fn pick_folder(app: tauri::AppHandle, title: Option<String>) -> Option<String> {
    use tauri_plugin_dialog::DialogExt;
    let (tx, rx) = std::sync::mpsc::channel();
    app.dialog()
        .file()
        .set_title(title.as_deref().unwrap_or("选择题库文件夹"))
        .pick_folder(move |p| {
            let _ = tx.send(p.map(|f| f.to_string()));
        });
    rx.recv().ok().flatten()
}

/* ==========================================================================
   屏幕正中的「通知窗」（5.8.0）
   ==========================================================================

   屏幕正中的无边框置顶窗，承载**必须立即处理**的一件事：
   点名/指导/文字奖励（点确认）、网址奖励（点链接）、钱包奖励（10 秒 Toast）。
   一次只显示一条，学生不点就一直在，避免漏消息。

   ★ 5.8.0 起它取代了旧的「老师的消息」列表窗（CallWindow）；5.8.9 把已无调用方的
     call 窗与 call_show / call_hide 命令正式归档移除。关掉即回执，状态不会卡死。
   ========================================================================== */

/// 通知窗尺寸（比 call 窗大，居中显示一整条消息）
const NOTICE_W: f64 = 560.0;
const NOTICE_H: f64 = 320.0;

/// 通知窗的页面标记 + 当时的内核配置（页面脚本之前跑）
fn notice_script(app: &tauri::AppHandle) -> String {
    let boot = app
        .try_state::<ShellState>()
        .map(|st| st.js())
        .unwrap_or_default();
    format!("window.__XK_NOTICE__ = true; {}", boot)
}

/// 屏幕正中坐标（按主屏逻辑像素算）
fn notice_center(app: &tauri::AppHandle) -> (f64, f64) {
    if let Ok(Some(m)) = app.primary_monitor() {
        let scale = m.scale_factor();
        let size = m.size();
        let pos = m.position();
        let sw = size.width as f64 / scale;
        let sh = size.height as f64 / scale;
        let sx = pos.x as f64 / scale;
        let sy = pos.y as f64 / scale;
        return (
            sx + (sw - NOTICE_W) / 2.0,
            sy + (sh - NOTICE_H) / 2.0,
        );
    }
    (200.0, 200.0)
}

/// 开一个屏幕正中的通知窗（async 理由同 float_show：避免 event loop 死锁）
#[tauri::command]
async fn notice_show(app: tauri::AppHandle) -> bool {
    if let Some(win) = app.get_webview_window("notice") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_always_on_top(true);
        let _ = win.set_focus();
        return true;
    }
    let (x, y) = notice_center(&app);
    match WebviewWindowBuilder::new(
        &app,
        "notice",
        web_url(&app),
    )
    .title("老师的消息")
    .inner_size(NOTICE_W, NOTICE_H)
    .min_inner_size(380.0, 220.0)
    .position(x, y)
    .always_on_top(true)
    .skip_taskbar(true)
    .resizable(false)
    .decorations(false)
    .focused(true)
    .initialization_script(notice_script(&app))
    .build()
    {
        Ok(w) => {
            let _ = w.set_always_on_top(true);
            true
        }
        Err(e) => {
            log(&format!("[shell] 通知窗创建失败：{e}"));
            false
        }
    }
}

/// 隐藏通知窗（学生确认 / Toast 到时 / 老师结束呼叫）
#[tauri::command]
fn notice_hide(app: tauri::AppHandle) -> bool {
    if let Some(win) = app.get_webview_window("notice") {
        let _ = win.hide();
        return true;
    }
    false
}

/// 奖励礼包里的网址：用系统默认浏览器打开局域网小游戏。
///
/// ★ 只接受 http/https，**绝不**把学生端收到的字符串当本地路径/命令执行。
///   奖励内容来自教师端，但教师机 LAN 里谁都能连 19100，仍按不可信输入处理。
///   打开失败由前端在弹层内显示原因和「重试」，不跳走、不丢网址。
#[tauri::command]
fn open_url(app: tauri::AppHandle, url: String) -> Result<(), String> {
    let u = url.trim();
    let lower = u.to_ascii_lowercase();
    if !(lower.starts_with("http://") || lower.starts_with("https://")) {
        return Err("只支持 http:// 或 https:// 网址".into());
    }
    #[allow(deprecated)]
    app.shell().open(u, None).map_err(|e| e.to_string())
}

/// 题库总目录：优先环境变量，其次开发态的 `项目根/题库`。
/// 生产环境返回 None，让内核按"exe 同级/题库"自己找。
fn bank_root() -> Option<String> {
    if let Ok(v) = std::env::var("XK_BANK_ROOT") {
        if !v.trim().is_empty() {
            return Some(v);
        }
    }
    // ★ 安装态：题库随安装包装在 exe 同级（题库\）或 resources 下
    //   （resources\题库\）—— 打包脚本把它塞进 bundle.resources。
    //   ⚠ 这里**必须运行时探测**：原来用的是 env!("CARGO_MANIFEST_DIR")
    //     （编译期常量 = 编译机的绝对路径），开发机上凑巧能读到题库，
    //     装到别的机器上那个路径根本不存在 → 装完做不了题。
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            for cand in [dir.join("题库"), dir.join("resources").join("题库")] {
                if cand.is_dir() {
                    return Some(cand.to_string_lossy().into_owned());
                }
            }
        }
    }
    // 开发态：项目根的「题库」
    let dev = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..")
        .join("题库");
    if dev.is_dir() {
        return Some(dev.to_string_lossy().into_owned());
    }
    None
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let entry = entry_kind();
    log(&format!(
        "[shell] ===== run() 开始 entry={entry} v{} =====",
        env!("XK_APP_VERSION")
    ));
    log("[shell] 注册插件 / Builder 开始");

    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        // ★ 文件对话框（矩阵 C16：导入成绩包）—— 老师不该手贴路径
        .plugin(tauri_plugin_dialog::init())
        // ★ C20 单实例：二次启动不新开进程，改为唤起已有窗口并把它显示出来。
        //   （教师机上一个班只有一个教师端；两个内核抢同一个端口，
        //     学生端会连不上、成绩记到另一个库里。）
        .plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
            log(&format!(
                "[shell] 已有实例在运行，唤起它的窗口（额外参数 {:?}）",
                argv
            ));
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.unminimize();
                let _ = win.show();
                let _ = win.set_focus();
            }
        }))
        .manage(ShellState::new())
        .invoke_handler(tauri::generate_handler![
            float_toggle, float_set, float_hide, float_show, float_visible,
            hint_toggle, hint_set, hint_hide, hint_show, hint_visible,
            hint_mark_used, hint_used_list, hint_clear_used,
            notice_show, notice_hide, open_url,
            teach_open, pick_file, pick_content_pkg, pick_folder, reveal_path, restart_core,
            pick_update_pkg, relaunch_app
        ])
        .setup(move |app| {
            log("[shell] setup 进入（build() 已返回，窗口已创建）");
            if let Some(st) = app.try_state::<ShellState>() {
                st.boot.lock().unwrap().entry = entry.to_string();
            }
            log("[shell] 状态已初始化，准备托盘/标题");
            // ★ C19 托盘保活（**教师端才有**）：
            //   3.x 的教师端关窗口 = 缩到托盘继续收成绩 —— 一节课中间老师误关
            //   窗口，学生成绩就断了。学生端不做托盘（误关就该关）。
            if entry == "teacher" {
                log("[shell] 开始建托盘…");
                setup_tray(app.handle());
                log("[shell] 托盘函数返回");
            }
            if let Some(win) = app.get_webview_window("main") {
                // 标题跟着入口走：任务栏里能一眼分清学生端/教师端
                let title = match entry {
                    "teacher" => "信考讲练教师端",
                    "teach" => "信考讲练 · 讲题",
                    "offline" => "信考练习离线版",
                    _ => "信考讲练学生端",
                };
                let _ = win.set_title(title);
            }

            let handle = app.handle().clone();
            log("[shell] 准备 spawn boot_core");
            // ★ 启动前先清孤儿内核：上一个进程没退干净时，它会一直占着
            //   teacher.db 的写锁和 19101（见 kill_orphan_cores 的说明）。
            kill_orphan_cores();
            tauri::async_runtime::spawn(async move {
                // 先起 sidecar，注入循环同时覆盖「sidecar 就绪」前后的两个阶段
                let h2 = handle.clone();
                tauri::async_runtime::spawn(async move { core_supervisor(h2).await });
                inject_loop(handle).await;
            });
            Ok(())
        })
        // ★ C19：教师端点关闭按钮 → 隐藏到托盘，**继续收学生成绩**。
        //   （3.x 同款：老师一节课中间误关窗口，成绩就断了。）
        //   学生端不做这个：学生点了关闭就是要关掉。
        //
        //   ★ on_window_event 是 **Builder** 上的方法，不是 App 上的 ——
        //   挂在 App 上编译不过（E0599）。
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                // ★ 只管**主窗口**：讲题窗口（label=teach）点关闭就该关掉，
                //   否则它会变成一个"隐藏但还在"的窗口，再点一次又冒出来。
                if window.label() != "main" {
                    return;
                }
                let is_teacher = window
                    .app_handle()
                    .try_state::<ShellState>()
                    .map(|st| st.boot.lock().unwrap().entry == "teacher")
                    .unwrap_or(false);
                if is_teacher {
                    // ★ 只有**托盘真的建起来了**才允许"缩到托盘"。
                    //   托盘没建起来还隐藏窗口 = 软件人间蒸发（任务栏、通知区都没有），
                    //   老师只能去任务管理器杀进程 —— 4.0 机房反馈过的现象。
                    //   这种时候退化成"正常关闭"，至少行为可预期。
                    let has_tray = window
                        .app_handle()
                        .try_state::<ShellState>()
                        .map(|st| *st.tray_ok.lock().unwrap())
                        .unwrap_or(false);
                    if !has_tray {
                        log("[shell] 托盘不存在 → 关闭窗口即退出（不会再躲起来）");
                        return;
                    }

                    // ★ 关窗口时**让老师自己选**（2026-11 用户要求）：
                    //   默认（回车/主按钮）仍是「缩到托盘继续收成绩」——这是一节课
                    //   中间误关窗口时的安全兜底；想彻底停下就点「退出程序」；
                    //   点「取消」或直接关掉对话框 = 什么都不做，窗口留着。
                    //   ★ 用 show_with_result 而不是 show：show 只回 true/false，
                    //     用户把对话框叉掉会被当成 false（= 退出），太危险。
                    let busy_now = window
                        .app_handle()
                        .try_state::<ShellState>()
                        .map(|st| {
                            let mut b = st.asking_close.lock().unwrap();
                            if *b {
                                true
                            } else {
                                *b = true;
                                false
                            }
                        })
                        .unwrap_or(false);
                    if busy_now {
                        // 已经有一个确认框在等着，别再叠一个
                        api.prevent_close();
                        return;
                    }

                    api.prevent_close();
                    let app = window.app_handle().clone();
                    let app2 = app.clone();
                    let win = window.clone();
                    use tauri_plugin_dialog::{DialogExt, MessageDialogButtons,
                                              MessageDialogResult};
                    app.dialog()
                        .message(
                            "关闭窗口后，教师端会缩到系统托盘，继续接收学生成绩。\n\
                             \n要彻底退出（停止接收成绩）请选「退出程序」。",
                        )
                        .title("信考讲练教师端")
                        .buttons(MessageDialogButtons::YesNoCancelCustom(
                            "缩到托盘".into(),
                            "退出程序".into(),
                            "取消".into(),
                        ))
                        .parent(&win)
                        .show_with_result(move |r| {
                            if let Some(st) = app2.try_state::<ShellState>() {
                                *st.asking_close.lock().unwrap() = false;
                            }
                            // ★★ 自定义按钮在 Windows 上回的是 **Custom("缩到托盘")**，
                            //   不是 Yes/No！(2026-11 机房实测：三个按钮点了全都没反应，
                            //   日志里连刷四条"关闭确认已取消"。)
                            //   所以除了标准枚举，还要按**按钮文案**兜底判断。
                            let label = match r {
                                MessageDialogResult::Yes | MessageDialogResult::Ok => {
                                    "缩到托盘".to_string()
                                }
                                MessageDialogResult::No => "退出程序".to_string(),
                                MessageDialogResult::Cancel => "取消".to_string(),
                                MessageDialogResult::Custom(s) => s,
                                _ => "取消".to_string(),
                            };
                            if label.contains("退出") {
                                log("[shell] 老师选择「退出程序」→ 停止接收并退出");
                                mark_quitting(&app2);
                                app2.exit(0);
                            } else if label.contains("托盘") {
                                let _ = win.hide();
                                log("[shell] 老师选择「缩到托盘」→ 继续接收成绩");
                            } else {
                                log(&format!(
                                    "[shell] 关闭确认已取消（{label}），窗口保持打开"
                                ));
                            }
                        });
                } else {
                    // ★ 2026-11-13 学生反馈「容易误关闭」：以前这里直接 exit(0)，
                    //   误点系统标题栏 X 就丢掉未保存作答、卸载练习盘，且没有任何
                    //   挽回机会。现在先 prevent_close，弹原生确认（复用教师端
                    //   同款 show_with_result + asking_close 互斥锁）。
                    //   ★ 默认/回车 = 「继续做题」，叉掉对话框 = Cancel = 不退出，
                    //     只有**明确点「退出程序」**才真的退出。
                    //   注意：退出仍需走 exit(0)，不能只关窗口 —— 学生开过题面
                    //   浮窗/消息窗时还有别的窗口活着，主窗口关了进程不退、Z: 盘
                    //   也不卸（机房实测的「关了软件 Z 盘还在」）。
                    let busy_now = window
                        .app_handle()
                        .try_state::<ShellState>()
                        .map(|st| {
                            let mut b = st.asking_close.lock().unwrap();
                            if *b {
                                true
                            } else {
                                *b = true;
                                false
                            }
                        })
                        .unwrap_or(false);
                    if busy_now {
                        // 已经有一个确认框在等着，别再叠一个
                        api.prevent_close();
                        return;
                    }

                    api.prevent_close();
                    let app = window.app_handle().clone();
                    let app2 = app.clone();
                    let win = window.clone();
                    use tauri_plugin_dialog::{DialogExt, MessageDialogButtons,
                                              MessageDialogResult};
                    app.dialog()
                        .message(
                            "退出后软件会关闭，正在编辑的文档与未保存的作答不会保留，练习盘也会卸载。\n\
                             \n请确认已经保存并关闭文档；只是误点关闭按钮请选「继续做题」。",
                        )
                        .title("信考讲练学生端")
                        .buttons(MessageDialogButtons::YesNoCancelCustom(
                            "继续做题".into(),
                            "退出程序".into(),
                            "取消".into(),
                        ))
                        .parent(&win)
                        .show_with_result(move |r| {
                            if let Some(st) = app2.try_state::<ShellState>() {
                                *st.asking_close.lock().unwrap() = false;
                            }
                            // Windows 上自定义按钮回的是 Custom("...")，不是 Yes/No；
                            // 标准枚举也要兜住（教师端同款坑，见上方注释）。
                            let label = match r {
                                MessageDialogResult::Yes | MessageDialogResult::Ok => {
                                    "继续做题".to_string()
                                }
                                MessageDialogResult::No => "退出程序".to_string(),
                                MessageDialogResult::Cancel => "取消".to_string(),
                                MessageDialogResult::Custom(s) => s,
                                _ => "取消".to_string(),
                            };
                            if label.contains("退出") {
                                log("[shell] 学生选择「退出程序」→ 退出（含 sidecar 与练习盘）");
                                mark_quitting(&app2);
                                app2.exit(0);
                            } else {
                                log(&format!(
                                    "[shell] 学生选择「{label}」，窗口保持打开"
                                ));
                            }
                        });
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("Tauri 初始化失败")
        .run(|app, event| {
            if matches!(event, RunEvent::Exit) {
                /* ★ 这里**不再 kill 子进程**。
                 *
                 * 之前在这里 kill，结果是 sidecar 没机会收尾：练习盘（Z:）没卸载，
                 * 学生机上会留下一个空盘符（资源管理器里一直有）。
                 *
                 * 现在交给 EOF 机制：壳一退出（不管是点关闭按钮还是被任务管理器
                 * 强杀），它持有的 stdin 管道写端关闭 → sidecar 的 parent-watch
                 * 线程读到 EOF → 先卸载练习盘、再自我了断。
                 * 壳被强杀时管道同样关闭，这条路一样成立。
                 */
                log("[shell] 壳已退出，sidecar 将收到 stdin EOF 后自行收尾");
            }
            if matches!(event, RunEvent::ExitRequested { .. }) {
                // ★ 2026-12-10：先给看门狗打上「别重启」的标记，
                //   否则退出途中内核一死，它又拉起一个新的，壳就退不干净。
                if let Some(st) = app.try_state::<ShellState>() {
                    *st.quitting.lock().unwrap() = true;
                }
            }
        });
}

/// 建托盘图标（教师端保活）。
///
/// 菜单：
///   · 「显示主窗口」—— 老师点了托盘图标要能找回窗口；
///   · 「退出」—— 只有这里才真正退出（收尾：停 sidecar、卸练习盘）。
fn setup_tray(app: &tauri::AppHandle) {
    use tauri::menu::{Menu, MenuItem};
    use tauri::tray::TrayIconBuilder;

    let show_i = match MenuItem::with_id(app, "show", "显示主窗口", true, None::<&str>) {
        Ok(v) => v,
        Err(e) => {
            log(&format!("[shell] 托盘菜单项创建失败：{e}"));
            return;
        }
    };
    let restart_i = match MenuItem::with_id(app, "restart-core", "重启内核（修复连不上/不能评分）",
                                          true, None::<&str>) {
        Ok(v) => v,
        Err(e) => {
            log(&format!("[shell] 托盘菜单项创建失败：{e}"));
            return;
        }
    };
    let quit_i = match MenuItem::with_id(app, "quit", "退出", true, None::<&str>) {
        Ok(v) => v,
        Err(e) => {
            log(&format!("[shell] 托盘菜单项创建失败：{e}"));
            return;
        }
    };
    let menu = match Menu::with_items(app, &[&show_i, &restart_i, &quit_i]) {
        Ok(m) => m,
        Err(e) => {
            log(&format!("[shell] 托盘菜单创建失败：{e}"));
            return;
        }
    };

    // ★ 托盘图标必须**显式给**（2026-11 机房反馈：教师端缩到托盘后通知区看不到图标）。
    //   TrayIconBuilder 不给 icon 时，只要应用的 default_window_icon 为空，
    //   Windows 上就只生成一个没有位图的占位项 —— 看不见、也找不到「退出」。
    //   这里直接用**编译期内嵌的 32×32 RGBA**（icons/tray-32.rgba，
    //   由 icon-32.png 离线解出来的原始像素）：
    //     · 不依赖 default_window_icon 是否为空；
    //     · 不做运行时 PNG 解码，不需要额外的 image 特性。
    let icon = tauri::image::Image::new_owned(
        include_bytes!("../icons/tray-32.rgba").to_vec(),
        32,
        32,
    );

    let tb = TrayIconBuilder::with_id("xk-tray")
        .icon(icon)
        .tooltip("信考讲练教师端\n正在接收学生端成绩 —— 关闭窗口不会停止接收")
        .menu(&menu)
        .on_menu_event(move |app, event| match event.id.as_ref() {
            "show" => {
                if let Some(win) = app.get_webview_window("main") {
                    let _ = win.unminimize();
                    let _ = win.show();
                    let _ = win.set_focus();
                }
            }
            // ★ 2026-12-10：内核卡死（不能评分 / 结束下发失败）时，
            //   老师不用再任务管理器杀进程 —— 这里一刀，看门狗 1 秒内拉新的。
            "restart-core" => {
                log("[shell] 托盘选择「重启内核」");
                if let Some(st) = app.try_state::<ShellState>() {
                    *st.restart_req.lock().unwrap() = true;
                    {
                        let mut b = st.boot.lock().unwrap();
                        b.base_url = None;      // 前端会显示"正在重连"
                        b.token = None;
                    }
                    if let Some(child) = st.child.lock().unwrap().take() {
                        child.kill();
                    }
                }
            }
            "quit" => {
                log("[shell] 托盘退出");
                mark_quitting(app);
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            // 左键单击 → 显示/唤起主窗口
            if let tauri::tray::TrayIconEvent::Click {
                button: tauri::tray::MouseButton::Left,
                button_state: tauri::tray::MouseButtonState::Up,
                ..
            } = event
            {
                if let Some(win) = tray.app_handle().get_webview_window("main") {
                    let _ = win.unminimize();
                    let _ = win.show();
                    let _ = win.set_focus();
                }
            }
        });

    match tb.build(app) {
        Ok(_) => {
            if let Some(st) = app.try_state::<ShellState>() {
                *st.tray_ok.lock().unwrap() = true;
            }
            log("[shell] 托盘已建立（通知区可右键「退出」）");
        }
        Err(e) => log(&format!(
            "[shell] 托盘创建失败：{e}（关闭窗口将直接退出，不会缩到托盘）"
        )),
    }
}

/// 6 秒内反复注入（每 150ms 一次）：cover 掉"页面未 load 完 eval 丢失"的竞态。
async fn inject_for(app: &tauri::AppHandle, rounds: u32) {
    for _ in 0..rounds {
        if let Some(st) = app.try_state::<ShellState>() {
            let js = st.js();
            // ★ 注入给**所有**窗口，不只是主窗口：
            //   「老师的消息」窗要自己连内核拉内容（/api/calls）与发回执，
            //   它跟主窗口一样需要 baseUrl + token。漏了它就永远是空白页。
            for (_, win) in app.webview_windows() {
                let _ = win.eval(js.clone());
            }
        }
        tokio::time::sleep(Duration::from_millis(150)).await;
    }
}

async fn inject_loop(app: tauri::AppHandle) {
    inject_for(&app, 40).await;
}

/// 标记「壳正在退出」：看门狗看到它就停止拉起内核（否则退出途中又起一个）。
fn mark_quitting(app: &tauri::AppHandle) {
    if let Some(st) = app.try_state::<ShellState>() {
        *st.quitting.lock().unwrap() = true;
    }
}

/// 启动/重启前清掉「本实例上一次留下的」孤儿内核。
///
/// ★ 2026-12-10 恶性故障：壳先退出/被强杀时，sidecar 的 parent-watch 本该让
///   它自杀，但它可能正卡在锁死的 teacher.db 上 —— 于是活成孤儿：一手握着
///   teacher.db 的写锁，一手握着已经死掉的 19101 监听（accept 循环被旧内核
///   带走后 WinError 64）。之后再启动教师端，新内核既抢不到写锁、也绑不上
///   19101，现场就是"下发不了 / 评分不了 / 重建题库也没用"。
///
/// ★★ 5.6.0 修复连锁重启：旧实现用 `taskkill /F /T /IM xk-core.exe`
///   按**进程名通杀**——教师机上同时跑着教师端内核(mode=teacher)、本机
///   学生端内核(mode=student)、讲题内核时，任意一端启动或看门狗重启都会
///   把其他端的内核一起杀掉；被杀方看门狗自动重启又通杀 → 连锁重启，
///   现场就是 5.5.2「偶尔弹下发状态读不到」+ kernel.log 里 code=-1。
///   现在改为只杀**本实例数据目录 core.lock 里记的旧 PID**（内核启动时
///   由 core/main.py:143 写入），按用户目录天然隔离：
///     teacher → %LOCALAPPDATA%\XKTeacher\core.lock
///     teach   → %LOCALAPPDATA%\XKTeacher\teach\core.lock
///     student → %LOCALAPPDATA%\XKPractice\core.lock
///     offline → %LOCALAPPDATA%\XKPracticeOffline\core.lock
///   这样只清自己的残留，绝不碰同机其他端正在跑的内核。
///   调用时机：还没 spawn 自己子进程的时候。
fn kill_orphan_cores() {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;

        let local = std::env::var("LOCALAPPDATA").unwrap_or_default();
        if local.is_empty() {
            log("[shell] 无 LOCALAPPDATA，跳过残留内核清理");
            return;
        }
        let dir_name = match entry_kind() {
            "teacher" => "XKTeacher",
            "teach" => "XKTeacher\\teach",
            "offline" => "XKPracticeOffline",
            _ => "XKPractice",
        };
        let lock = std::path::Path::new(&local).join(dir_name).join("core.lock");
        let pid: u32 = match std::fs::read_to_string(&lock)
            .ok()
            .and_then(|s| s.trim().parse::<u32>().ok())
        {
            Some(p) if p > 4 => p,  // 0/1/4 不是有效用户态 PID
            _ => {
                log(&format!("[shell] 无可清理的旧内核 PID（{}）", lock.display()));
                return;
            }
        };
        // 只杀记录的旧 PID。若它已经退出，taskkill 会返回"没有找到"——无害。
        let out = std::process::Command::new("taskkill")
            .args(["/F", "/PID", &pid.to_string()])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
        match out {
            Ok(o) if o.status.success() => {
                log(&format!("[shell] 已清理本实例残留内核 PID={pid}"));
            }
            Ok(o) => {
                let txt = String::from_utf8_lossy(&o.stderr).trim().to_string();
                if !txt.is_empty()
                    && !txt.contains("没有找到")
                    && !txt.contains("not found")
                    && !txt.contains("NOT FOUND")
                {
                    log(&format!("[shell] 清理旧内核 PID={pid}：{txt}"));
                }
            }
            Err(e) => log(&format!("[shell] 清理旧内核 PID={pid} 失败：{e}")),
        }
    }
}

// ============================================================ 内核来源（620 热更）
//
// 620：内核从"唯一内置一份"变成"可以外置换一份"。
//   · 更新目录：%LOCALAPPDATA%\<entry>\kernel\current.json + <ver>\xk-core.exe
//   · 解析链：current.json 指向的 exe 存在 → 优先拉起它；否则 → 内置（exe 同级的 xk-core.exe）
//   · 回退：外置这份拉不起来（spawn 失败 / 25~60 秒没就绪 / 就绪后 15 秒内退出）
//           → 立刻改拉内置，并把 external_failed 立起来，本次运行不再试外置。
//
// ★ 为什么哈希校验不放在壳里：壳没有 sha2 依赖，为"换内核"这种低频动作多引一个
//   crate，等于把编译链风险塞进每次发版。哈希由引导器（tools/stage_kernel.py、
//   将来的 xk-updater.exe）在**落盘时**校验；壳只负责"能用就用、不能用就退"——
//   最坏结果是退回旧内核，而不是装了个坏内核起不来。
// ★ 为什么必须自己握着 stdin：内核带 --parent-watch，壳一死它就靠 stdin EOF
//   自我了断。用 std::process 自己拉起时要**一直持有** ChildStdin，退出时才 drop。

/// 外置内核目录（不存在 = 没做过热更）
fn kernel_dir() -> Option<std::path::PathBuf> {
    let local = std::env::var("LOCALAPPDATA").unwrap_or_default();
    if local.is_empty() {
        return None;
    }
    let dir_name = match entry_kind() {
        "teacher" => "XKTeacher",
        "teach" => "XKTeacher\\teach",
        "offline" => "XKPracticeOffline",
        _ => "XKPractice",
    };
    Some(std::path::Path::new(&local).join(dir_name).join("kernel"))
}

/// 读 current.json，返回 (exe 绝对路径, 版本号)。任何一步不对就返回 None。
fn resolve_external_kernel() -> Option<(std::path::PathBuf, String)> {
    let dir = kernel_dir()?;
    let meta_path = dir.join("current.json");
    let text = std::fs::read_to_string(&meta_path).ok()?;
    let v: serde_json::Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(e) => {
            log(&format!("[shell] current.json 解析失败：{e}"));
            return None;
        }
    };
    let exe_rel = v
        .get("exe")
        .and_then(|x| x.as_str())
        .unwrap_or("")
        .trim()
        .replace('/', "\\");
    let ver = v
        .get("version")
        .and_then(|x| x.as_str())
        .unwrap_or("")
        .trim()
        .to_string();
    if exe_rel.is_empty() {
        log("[shell] current.json 里没有 exe 字段");
        return None;
    }
    let candidate = dir.join(&exe_rel);
    let canon_dir = dir.canonicalize().ok()?;
    let canon = match candidate.canonicalize() {
        Ok(p) => p,
        Err(_) => {
            log(&format!("[shell] 外置内核不存在：{}", candidate.display()));
            return None;
        }
    };
    // 只接受 kernel 目录内的文件，挡住 ../ 穿越
    if !canon.starts_with(&canon_dir) {
        log("[shell] 外置内核路径越界（必须在 kernel 目录内）");
        return None;
    }
    Some((canon, if ver.is_empty() { "unknown".into() } else { ver }))
}

/// 外置界面目录（M4）：`%LOCALAPPDATA%\<entry>\kernel\web`
///
/// 为什么和内核放同一个 kernel 目录下：两者是同一份更新包解出来的，
/// 更换版本时一起进退，只留一个"当前版本"指针（current.json）。
fn external_web_dir() -> Option<std::path::PathBuf> {
    Some(kernel_dir()?.join("web"))
}

/// 外置界面是否可用（有 index.html 才算）
fn external_web_ready() -> bool {
    external_web_dir()
        .map(|d| d.join("index.html").is_file())
        .unwrap_or(false)
}

/// 窗口加载哪个 URL：
/// 外置界面存在 **且** 内核已就绪 → 本机 `http://127.0.0.1:<port>/ui/`；
/// 否则一律走打包进安装包的资源（默认路径，行为与 6.4.0 完全一致）。
fn web_url(app: &tauri::AppHandle) -> WebviewUrl {
    if external_web_ready() {
        if let Some(st) = app.try_state::<ShellState>() {
            let base = st.boot.lock().unwrap().base_url.clone();
            if let Some(b) = base {
                if let Ok(u) = tauri::Url::parse(&format!("{b}/ui/index.html")) {
                    return WebviewUrl::External(u);
                }
            }
        }
    }
    WebviewUrl::App("index.html".into())
}

/// 主窗口是建在"内核还没起来"之前的，只能先用打包资源；
/// 内核就绪后如果发现外置界面，切过去一次（每个进程只切一次）。
///
/// ★ 切完必须重新注入：navigate 会换文档，之前 eval 进去的 __XK__ 全丢。
/// ★ 也不做"白屏自动回退"：判不准是真的坏了还是只是慢（课堂上 15 秒白屏比
///   旧界面更糟），运维侧留 `xk-core --apply-update --drop-web` 一键退回。
fn switch_main_web(app: &tauri::AppHandle, base: &str) {
    if !external_web_ready() {
        return;
    }
    let Some(st) = app.try_state::<ShellState>() else {
        return;
    };
    {
        let mut done = st.web_done.lock().unwrap();
        if *done {
            return;
        }
        *done = true;
    }
    let url_text = format!("{base}/ui/index.html");
    let Ok(u) = tauri::Url::parse(&url_text) else {
        log("[shell] 外置界面 URL 非法，继续用内置界面");
        return;
    };
    if let Some(win) = app.get_webview_window("main") {
        match win.navigate(u) {
            Ok(_) => {
                log(&format!("[shell] 主窗口已切到外置界面：{url_text}"));
                let a = app.clone();
                tauri::async_runtime::spawn(async move {
                    inject_for(&a, 40).await;
                });
            }
            Err(e) => log(&format!("[shell] 主窗口切外置界面失败（继续用内置）：{e}")),
        }
    }
}

/// 内核事件：内置/外置两条来源统一成这一种，等待循环只写一遍。
enum Ev {
    Out(Vec<u8>),
    Err(Vec<u8>),
    End(Option<i32>),
}

/// 壳手里的内核句柄：内置走 tauri sidecar，外置走 std::process，对外只暴露 kill。
struct CoreProc {
    inner: ProcKind,
}

enum ProcKind {
    Tauri(CommandChild),
    Native {
        child: std::process::Child,
        /// 必须一直持有：drop 掉就是 stdin EOF → 内核自我了断（--parent-watch）
        stdin: Option<std::process::ChildStdin>,
    },
}

impl CoreProc {
    fn tauri(child: CommandChild) -> Self {
        CoreProc {
            inner: ProcKind::Tauri(child),
        }
    }

    fn native(child: std::process::Child, stdin: Option<std::process::ChildStdin>) -> Self {
        CoreProc {
            inner: ProcKind::Native { child, stdin },
        }
    }

    /// 注意：tauri 的 CommandChild::kill 吃所有权，所以这里也按值消费。
    fn kill(self) {
        match self.inner {
            ProcKind::Tauri(c) => {
                let _ = c.kill();
            }
            ProcKind::Native { mut child, stdin } => {
                drop(stdin); // 先关管道，给 parent-watch 一次收尾的机会
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

/// 逐行读一个管道；EOF 时把存活计数减一，最后一个退出的向事件通道报告 End。
fn spawn_reader(
    pipe: impl std::io::Read + Send + 'static,
    tx: tokio::sync::mpsc::UnboundedSender<Ev>,
    live: std::sync::Arc<std::sync::atomic::AtomicUsize>,
    is_stdout: bool,
) {
    std::thread::spawn(move || {
        use std::io::BufRead;
        let mut rd = std::io::BufReader::new(pipe);
        let mut buf: Vec<u8> = Vec::new();
        loop {
            buf.clear();
            match rd.read_until(b'\n', &mut buf) {
                Ok(0) => break,
                Ok(_) => {
                    let ev = if is_stdout {
                        Ev::Out(buf.clone())
                    } else {
                        Ev::Err(buf.clone())
                    };
                    if tx.send(ev).is_err() {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
        if live.fetch_sub(1, std::sync::atomic::Ordering::SeqCst) == 1 {
            let _ = tx.send(Ev::End(None));
        }
    });
}

/// 内核来源：内置（随安装包）或外置（更新目录）
enum KernelSource {
    Bundled,
    External(std::path::PathBuf, String),
}

/// 拉起一次内核并等它 XKREADY。
///
/// 返回 `Err` = **从未就绪**（调用方据此回退）；
/// 返回 `Ok(reason)` = 曾经就绪，之后退出了（reason 是退出原因）。
async fn run_kernel(app: &tauri::AppHandle, src: KernelSource) -> Result<String, String> {
    let mut args: Vec<String> = vec!["--parent-watch".into()];
    if let Some(root) = bank_root() {
        args.push("--bank-root".into());
        args.push(root);
    }
    match entry_kind() {
        "teacher" => {
            args.push("--mode".into());
            args.push("teacher".into());
        }
        "teach" => {
            args.push("--mode".into());
            args.push("teach".into());
        }
        "offline" => args.push("--offline".into()),
        _ => {}
    }

    let (source_tag, who) = match &src {
        KernelSource::Bundled => ("bundled".to_string(), "内置内核".to_string()),
        KernelSource::External(exe, ver) => (
            format!("external:{ver}"),
            format!("外置内核 {ver}（{}）", exe.display()),
        ),
    };

    let (mut rx, proc) = match &src {
        KernelSource::Bundled => {
            let cmd = match app.shell().sidecar("xk-core") {
                Ok(c) => c,
                Err(e) => {
                    log(&format!("[shell] 找不到 sidecar xk-core：{e}"));
                    return Err(format!("找不到 sidecar xk-core：{e}"));
                }
            };
            let (mut raw, child) = match cmd
                .args(args)
                .env("XK_APP_VERSION", env!("XK_APP_VERSION"))
                .env("XK_API_VERSION", env!("XK_API_VERSION"))
                .env("XK_KERNEL_SOURCE", &source_tag)
                // ★ 6.4.2：内置内核版本 = 壳的版本号（安装包里两者同版发布）。
                //   界面「程序更新」靠它显示"回退会回到哪一版"，不用再去猜安装目录。
                .env("XK_SHELL_VERSION", env!("XK_APP_VERSION"))
                .env("PYTHONUTF8", "1")
                .env("PYTHONIOENCODING", "utf-8")
                .spawn()
            {
                Ok(v) => v,
                Err(e) => {
                    log(&format!("[shell] 启动内核失败：{e}"));
                    return Err(format!("启动失败：{e}"));
                }
            };
            let (tx, rx) = tokio::sync::mpsc::unbounded_channel::<Ev>();
            tauri::async_runtime::spawn(async move {
                while let Some(ev) = raw.recv().await {
                    let mapped = match ev {
                        CommandEvent::Stdout(b) => Ev::Out(b),
                        CommandEvent::Stderr(b) => Ev::Err(b),
                        CommandEvent::Terminated(p) => Ev::End(p.code),
                        _ => continue,
                    };
                    if tx.send(mapped).is_err() {
                        break;
                    }
                }
            });
            (rx, CoreProc::tauri(child))
        }
        KernelSource::External(exe, _) => {
            use std::process::Stdio;
            let mut cmd = std::process::Command::new(exe);
            cmd.args(&args)
                .env("XK_APP_VERSION", env!("XK_APP_VERSION"))
                .env("XK_API_VERSION", env!("XK_API_VERSION"))
                .env("XK_KERNEL_SOURCE", &source_tag)
                // ★ 6.4.2：内置内核版本 = 壳的版本号（安装包里两者同版发布）。
                //   界面「程序更新」靠它显示"回退会回到哪一版"，不用再去猜安装目录。
                .env("XK_SHELL_VERSION", env!("XK_APP_VERSION"))
                .env("PYTHONUTF8", "1")
                .env("PYTHONIOENCODING", "utf-8")
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                const CREATE_NO_WINDOW: u32 = 0x0800_0000;
                cmd.creation_flags(CREATE_NO_WINDOW);
            }
            let mut child = match cmd.spawn() {
                Ok(c) => c,
                Err(e) => {
                    log(&format!("[shell] 启动{who}失败：{e}"));
                    return Err(format!("启动失败：{e}"));
                }
            };
            let stdin = child.stdin.take();
            let stdout = child.stdout.take();
            let stderr = child.stderr.take();
            let (tx, rx) = tokio::sync::mpsc::unbounded_channel::<Ev>();
            let live = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(2));
            match stdout {
                Some(p) => spawn_reader(p, tx.clone(), live.clone(), true),
                None => {
                    live.fetch_sub(1, std::sync::atomic::Ordering::SeqCst);
                }
            }
            match stderr {
                Some(p) => spawn_reader(p, tx, live.clone(), false),
                None => {
                    live.fetch_sub(1, std::sync::atomic::Ordering::SeqCst);
                }
            }
            (rx, CoreProc::native(child, stdin))
        }
    };

    if let Some(st) = app.try_state::<ShellState>() {
        *st.child.lock().unwrap() = Some(proc);
    }

    // 等 XKREADY，拿到端口与 token 后写进状态（注入循环会自动带上）
    let started = Instant::now();
    let mut got_ready = false;
    let mut ready_at: Option<Instant> = None;
    let mut saw_output = false; // 内核有启动日志 = 进程活着在慢慢起，别误杀
    #[allow(unused_assignments)]
    let mut reason = String::new();
    loop {
        /* ★ 5.6.0：旧实现 25 秒一到就 break → supervisor 无条件 child.kill()，
           把一个只是"题库/练习盘加载慢"的内核掐死，制造本可避免的重启。
           现在：25 秒没就绪但**有启动日志**（进程活着）→ 宽限到 60 秒；
           完全没有任何输出或超过 60 秒才判失败。 */
        if !got_ready && started.elapsed() > Duration::from_secs(if saw_output { 60 } else { 25 }) {
            log(&format!(
                "[shell] {} 秒内没等到 XKREADY（有启动日志={}），放弃注入",
                if saw_output { 60 } else { 25 },
                saw_output
            ));
            reason = "启动超时未就绪".into();
            break;
        }
        let next = tokio::time::timeout(Duration::from_millis(500), rx.recv()).await;
        let ev = match next {
            Err(_) => continue, // 这 500ms 没输出，继续等
            Ok(None) => {
                reason = "输出管道已关闭".into();
                break;
            }
            Ok(Some(ev)) => ev,
        };
        match ev {
            Ev::Out(bytes) => {
                let line = String::from_utf8_lossy(&bytes).trim().to_string();
                // 启动行只可能来一次；之后 stdout 也照旧当日志转出来
                if let Some(rest) = line.strip_prefix("XKREADY ") {
                    match serde_json::from_str::<serde_json::Value>(rest) {
                        Ok(v) => {
                            let port = v.get("port").and_then(|x| x.as_u64()).unwrap_or(0);
                            let token = v
                                .get("token")
                                .and_then(|x| x.as_str())
                                .unwrap_or("")
                                .to_string();
                            if port == 0 {
                                log("[shell] XKREADY 里没有有效端口");
                                continue;
                            }
                            if let Some(st) = app.try_state::<ShellState>() {
                                let mut b = st.boot.lock().unwrap();
                                b.base_url = Some(format!("http://127.0.0.1:{port}"));
                                b.token = Some(token);
                            }
                            got_ready = true;
                            ready_at = Some(Instant::now());
                            log(&format!("[shell] {who}就绪：127.0.0.1:{port}"));
                            // ★ 内核（重新）就绪后补一轮注入：看门狗重启内核会换端口，
                            //   已经打开的前端必须拿到新的 baseUrl，否则一直打旧端口。
                            let a2 = app.clone();
                            tauri::async_runtime::spawn(async move {
                                inject_for(&a2, 12).await;
                            });
                            // ★ 6.4.1：外置界面存在就切过去（内部自带"只切一次"）
                            switch_main_web(app, &format!("http://127.0.0.1:{port}"));
                        }
                        Err(e) => log(&format!("[shell] XKREADY 解析失败：{e}")),
                    }
                } else if !line.is_empty() {
                    saw_output = true;
                    log(&format!("[core] {line}"));
                }
            }
            Ev::Err(bytes) => {
                let line = String::from_utf8_lossy(&bytes).trim().to_string();
                if !line.is_empty() {
                    saw_output = true;
                    log(&format!("[core] {line}"));
                }
            }
            Ev::End(code) => {
                log(&format!("[shell] 内核退出：code={:?}", code));
                // ★ 620：就绪后 15 秒内又退出，按"这个内核是坏的"处理 ——
                //   交给 boot_core 回退内置，而不是在同一个坏内核上连撞 5 次。
                if let Some(t) = ready_at {
                    if t.elapsed() < Duration::from_secs(15) {
                        return Err(format!(
                            "就绪后 {} 秒内退出（code={:?}）",
                            t.elapsed().as_secs(),
                            code
                        ));
                    }
                }
                reason = format!("退出码 {:?}", code);
                break;
            }
        }
    }
    if !got_ready {
        return Err(if reason.is_empty() { "未能就绪".into() } else { reason });
    }
    if reason.is_empty() {
        Ok("内核已退出".to_string())
    } else {
        Ok(reason)
    }
}

async fn boot_core(app: tauri::AppHandle) -> String {
    // 1) 外置（更新目录）内核优先 —— 只要本次运行还没把它判坏
    let allow_external = app
        .try_state::<ShellState>()
        .map(|st| !*st.external_failed.lock().unwrap())
        .unwrap_or(false);
    if allow_external {
        if let Some((exe, ver)) = resolve_external_kernel() {
            log(&format!("[shell] 使用外置内核 {ver}：{}", exe.display()));
            match run_kernel(&app, KernelSource::External(exe, ver)).await {
                Ok(reason) => return reason,
                Err(why) => {
                    log(&format!("[shell] 外置内核不可用（{why}）→ 回退内置内核"));
                    if let Some(st) = app.try_state::<ShellState>() {
                        *st.external_failed.lock().unwrap() = true;
                    }
                    // 外置那份可能已经起了半个进程：先收干净再拉内置，
                    // 否则两个内核抢同一个 core.lock / 19100。
                    if let Some(st) = app.try_state::<ShellState>() {
                        if let Some(c) = st.child.lock().unwrap().take() {
                            c.kill();
                        }
                    }
                }
            }
        }
    }

    // 2) 内置内核（随安装包，永远不会"没有内核"）
    match run_kernel(&app, KernelSource::Bundled).await {
        Ok(reason) => reason,
        Err(why) => why,
    }
}

/// 内核看门狗：**意外退出自动拉起**，托盘「重启内核」也走这条路。
///
/// ★ 2026-12-10：原来的 boot_core 收到 Terminated 就 break，壳还开着、内核却
///   永远不再回来 —— 老师看到的就是"界面在、学生全掉线、什么都不能做"。
///   现在由这个循环统一负责拉起/重启，并把失败次数、等待时间都记进日志。
async fn core_supervisor(app: tauri::AppHandle) {
    let mut fails: u32 = 0;
    let mut round: u32 = 0;
    loop {
        // 第二轮开始前先清残留：上一轮的内核可能没死透（锁在库上时 kill 也要等）
        if round > 0 {
            kill_orphan_cores();
        }
        if let Some(st) = app.try_state::<ShellState>() {
            let mut b = st.boot.lock().unwrap();
            b.base_url = None;
            b.token = None;
            drop(b);
            *st.epoch.lock().unwrap() += 1;
        }
        let started = Instant::now();
        let reason = boot_core(app.clone()).await;
        round += 1;

        let quitting = app
            .try_state::<ShellState>()
            .map(|st| *st.quitting.lock().unwrap())
            .unwrap_or(true);
        if quitting {
            log("[shell] 壳正在退出，不再拉起内核");
            break;
        }
        // 句柄必须丢掉：留着会让下一次 kill 打到错误的对象上
        if let Some(st) = app.try_state::<ShellState>() {
            if let Some(child) = st.child.lock().unwrap().take() {
                child.kill();
            }
        }
        // 活过一分钟说明是"跑着跑着崩"，不算启动失败，重置计数
        if started.elapsed() > Duration::from_secs(60) {
            fails = 0;
        }
        fails += 1;
        // 老师主动点的「重启内核」：不等退避，1 秒后就拉起来
        let manual = app
            .try_state::<ShellState>()
            .map(|st| {
                let mut r = st.restart_req.lock().unwrap();
                let was = *r;
                *r = false;
                was
            })
            .unwrap_or(false);
        if manual {
            fails = 0;
        }
        if fails > 5 {
            log("[shell] 内核连续 5 次异常退出，已停止自动重启（详见 kernel.log）");
            break;
        }
        let wait = if manual { 1 } else { std::cmp::min(5 * fails, 20) as u64 };
        log(&format!(
            "[shell] 内核退出（{reason}），{wait} 秒后第 {fails} 次自动重启{}",
            if manual { "（老师手动重启）" } else { "" }
        ));
        tokio::time::sleep(Duration::from_secs(wait)).await;
    }
}

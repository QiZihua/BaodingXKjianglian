fn main() {
    // ★ 前端产物是 `generate_context!` 在**宏展开时**嵌进二进制的，cargo 并不知道
    //   ../dist 变了（tauri-codegen 不会为它 emit rerun-if-changed）。于是改完界面
    //   只重跑 cargo build 时，crate 被判定为 fresh → 二进制里还是上一版前端。
    //   实测踩过：package.json 版本从 4.0.0-design 改成 -dev 后重新构建，窗口顶栏
    //   依旧显示 design，而同时改的其它界面文案又都是新的（那些是上一次编译时
    //   就一起嵌进去的），排查起来非常迷惑。
    //   显式声明依赖后，dist 里任何文件变化都会让本 crate 重编，宏重新展开。
    println!("cargo:rerun-if-changed=../dist");
    println!("cargo:rerun-if-changed=../dist/index.html");

    // ★ 产品版本只留一处真相 = **desktop/package.json**（前端 vite define 已经
    //   从这里取 __APP_VERSION__）。这里把同一个值读出来编进 Rust，
    //   壳再通过环境变量传给内核 sidecar —— 于是标题栏、关于页、设置页、
    //   内核接口里显示的版本号永远是同一个。
    //   （以前 Cargo.toml 一个 4.0.0、package.json 一个 4.0.0-dev，
    //     再加源码里写死的 3.0.2 —— 同一屏三个版本号。）
    let pkg = std::path::Path::new("../package.json");
    let pkg_version = std::fs::read_to_string(pkg)
        .ok()
        .and_then(|s| {
            // 不引 serde：只取 "version" 后面那个字符串，够用了
            let i = s.find("\"version\"")?;
            let rest = &s[i + 9..];
            let a = rest.find('"')? + 1;
            let b = rest[a..].find('"')? + a;
            Some(rest[a..b].to_string())
        })
        .unwrap_or_else(|| "0.0.0".to_string());
    // ★ 2026-11-13：离线版是独立版本线（1.0.0），由构建脚本注入
    //   XK_PRODUCT_VERSION；仓库里的 package.json 仍保持双端 4.3.6 不被污染。
    let product_version = std::env::var("XK_PRODUCT_VERSION")
        .unwrap_or_else(|_| pkg_version.clone());
    println!("cargo:rustc-env=XK_APP_VERSION={product_version}");
    // ★ 内核 API 版本与产品版本拆开：离线版产品显示 1.0.0，但
    //   /health.api_version / XKREADY.api 仍是 4.3.6（同一套 API 契约）。
    //   否则 1.0.0 会被未来任何版本门控误判成「旧内核」。
    println!("cargo:rustc-env=XK_API_VERSION={pkg_version}");
    println!("cargo:rerun-if-changed=../package.json");

    // ★ 入口在**编译期**定下来（两端各一个安装包）：
    //   build-shell.ps1 -Entry teacher → 编出教师端 exe。
    //   编进二进制后，用户双击图标不用设任何环境变量就是对的入口。
    let entry = std::env::var("XK_ENTRY").unwrap_or_else(|_| "student".to_string());
    let entry = match entry.as_str() {
        "teacher" | "teach" | "student" | "offline" => entry,
        other => {
            panic!("XK_ENTRY 只能是 student / teach / teacher / offline，收到：{other}");
        }
    };
    println!("cargo:rustc-env=XK_ENTRY_BUILD={entry}");

    // ★★ 应用图标：学生端与教师端**必须不一样**（3.x 就是两个图标：
    //   data/assets/app_icon.ico 与 app_icon_teacher.ico）。
    //   tauri-build 默认取 `bundle.icon` 里的第一个 .ico（icons/icon.ico），
    //   两个入口共用 → 装出来两个端图标一模一样（老师分不清哪个是教师端）。
    //   → 这里按编译期的 entry 显式指定：
    //       student → icons/icon.ico
    //       teacher → icons/icon_teacher.ico
    //       teach   → icons/icon_teacher.ico（备用形态，同教师端）
    //   ★ 必须是 .ico 格式（tauri-winres 只认 ico），且要有 16/32/48 尺寸 ——
    //   缺了小尺寸，Windows 取不到就回退成 WebView2 的默认图标（蓝地球）。
    let icon = match entry.as_str() {
        "student" | "offline" => "icons/icon.ico",
        _ => "icons/icon_teacher.ico",
    };
    // ★ 打印出来：图标这件事出过"改了但没生效"的坑，日志里能一眼看出
    //   到底选了哪个文件、有没有真的存在。
    let icon_abs = std::path::Path::new(&std::env::current_dir().unwrap()).join(icon);
    println!(
        "cargo:warning=应用图标：entry={} → {}（存在={}）",
        entry,
        icon,
        icon_abs.exists()
    );
    tauri_build::try_build(
        tauri_build::Attributes::new().windows_attributes(
            tauri_build::WindowsAttributes::new().window_icon_path(icon),
        ),
    )
    .expect("failed to run tauri-build");
}

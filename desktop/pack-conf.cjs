/**
 * 按入口改写 tauri.conf.json / Cargo.toml（打包用），打完再还原。
 *
 * ★ 为什么不能只靠环境变量 TAURI_CONFIG：
 *   TAURI_CONFIG 只在 **tauri-build**（编译期的 generate_context!）里被合并，
 *   **tauri CLI 的打包器读配置走的是 tauri_utils::config::parse::read_from**，
 *   那条路**不合并** TAURI_CONFIG。
 *   后果（实测踩过）：讲题端打出来的安装包叫
 *   「信考讲练**学生端**_4.0.0_x64-setup.exe」，而且会装进
 *   %LOCALAPPDATA%\信考讲练学生端\ —— 三个包的安装目录、卸载注册表项全撞车，
 *   老师装哪个都分不清。
 *
 * ★ 为什么用 Node 而不是 Python：
 *   这台机器上 PowerShell 里的 `python` 解析到的是 Windows Store 的
 *   **占位符**（WindowsApps 目录下的 python.exe），执行它只会返回 9009，
 *   什么也不干。Node 则是打包流程本来就要用的（npm/node），稳。
 *
 * ★ 题库为什么必须进安装包：
 *   3.x 把题库打进 PyInstaller 的 _internal，NSIS 整个带上，运行时落到
 *   「安装目录\题库」。4.0 的壳原来用的是**编译期绝对路径**
 *   （env!("CARGO_MANIFEST_DIR")/../../题库）—— 那是编译机上的路径，
 *   开发机上凑巧能读到，换台机器装上就"题库未加载"，**装完根本做不了题**。
 *   → 题库作为 bundle resource 打包（装到 resources\题库 下），
 *     壳与内核都改成运行时探测这个位置。
 *
 * ★★★ 打包后怎么还原（这一段改过三次才对）：
 *   原来的做法是「改之前把当前文件复制成 .packbak，打完再移回来」。
 *   失败过两次：
 *     ① PowerShell 的 Copy-Item / Move-Item 改不动编码与换行
 *        （CRLF → LF，git diff 凭空多几百行）；
 *     ② **基准会被污染** —— 上一次打包失败没还原，仓库里留着
 *        「教师端配置」，下一次打包把它当基准备份，打完还原回去
 *        还是「教师端配置」→ 仓库永远是脏的，而且下一次的包名会错。
 *   现在的做法：**每次都从 git 的干净版本重新生成**（git show HEAD:…），
 *   基准永远是确定的，不受上一次打包的影响。
 *   · 不在 git 里（或没装 git）时退回到"就地改 + 不还原"。
 *
 * 用法：
 *   node pack-conf.cjs <student|teacher|teach>    改写成对应入口
 *   node pack-conf.cjs --restore                  还原成 git 里的干净版本
 */
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");

const HERE = __dirname;
const CONF = path.join(HERE, "src-tauri", "tauri.conf.json");
const CARGO = path.join(HERE, "src-tauri", "Cargo.toml");
const PKG = path.join(HERE, "package.json");
const GIT_ROOT = path.resolve(HERE, "..");

// 入口 → [产品名, identifier, 额外资源(相对 src-tauri 目录)]
// ★ 4.0 起**只有两个安装包**：
//   student —— 学生端
//   teacher —— 教师端（**自带讲题**：讲题是教师端里的第二个原生窗口，
//              同一程序同一内核，不再需要单独的 xk-teach.exe 与独立安装包）
//   teach 这一项保留在代码里（3.x 兼容 / 备用），但**默认不打包**。
//
// ★★ 图标：学生端与教师端**必须用不同的图标**（3.x 就是两个：
//   data/assets/app_icon.ico 与 app_icon_teacher.ico）。
//   · exe 的图标   → build.rs 按 XK_ENTRY_BUILD 选（icons/icon[_teacher].ico）
//   · NSIS 的图标  → 这里按入口改 bundle.icon
//   两个端共用一个图标的话，老师在桌面上分不清哪个是教师端。
const ENTRY = {
  student: ["信考讲练学生端", "cn.xk.practice", [], "icon"],
  teacher: ["信考讲练教师端", "cn.xk.practice.teacher", [], "icon_teacher"],
  teach: ["信考讲练讲题端", "cn.xk.practice.teach", [], "icon_teacher"],
  // ★ 2026-11-13 离线版：独立版本线 1.0.0、独立 identifier（单实例互斥键）、
  //   与学生端共用图标。entry 名必须纯小写字母（下面的 xk-[a-z]+ 正则）。
  offline: ["信考练习离线版", "cn.xk.practice.offline", [], "icon"],
};

const argv = process.argv.slice(2);
const mode = argv[0];

/** 找 git：先问 PATH，再问几个常见安装位置。 */
function findGit() {
  const candidates = [
    "git",
    "C:\\Program Files\\Git\\cmd\\git.exe",
    "C:\\Program Files\\Git\\bin\\git.exe",
    "C:\\Program Files (x86)\\Git\\cmd\\git.exe",
    // Git Bash 自带的 git —— PowerShell 的 PATH 里通常**没有**这些，
    // 但打包脚本正是从 PowerShell 里调 node 的（实测踩过：git 找不到，
    // 还原静默失败 → 仓库永远脏）。
    "C:\\Program Files\\Git\\usr\\bin\\git.exe",
    // WorkBuddy 内置的 PortableGit（本机的 git 就在这儿）
    "D:\\Work Buddy\\WorkBuddy\\resources\\vendor\\PortableGit\\mingw64\\bin\\git.exe",
  ];
  for (const c of candidates) {
    try {
      execFileSync(c, ["--version"], {
        stdio: ["ignore", "ignore", "ignore"],
        timeout: 8000,
      });
      return c;
    } catch (e) {
      /* 试下一个 */
    }
  }
  return null;
}

let GIT_BIN = null;
function gitShow(relPath) {
  if (GIT_BIN === null) GIT_BIN = findGit();
  if (!GIT_BIN) return null;
  try {
    return execFileSync(GIT_BIN, ["show", `HEAD:${relPath}`], {
      cwd: GIT_ROOT,
      encoding: "utf8",
      maxBuffer: 64 * 1024 * 1024,
      stdio: ["ignore", "pipe", "ignore"],
    });
  } catch (e) {
    return null;
  }
}

// 找不到 git 时的兜底备份（放到系统临时目录，不污染仓库）
const FALLBACK_BAK = path.join(
  require("os").tmpdir(),
  "xk-pack-conf-fallback.json",
);

/** 还原成 git 里的干净版本。 */
function restore() {
  const confClean = gitShow("desktop/src-tauri/tauri.conf.json");
  if (confClean != null) {
    // ★ 2026-11-12：git HEAD 里的 version 可能是上一个发版号（升版本后还没
    //   提交时尤其明显），直接还原会把仓库里的版本号打回旧值。还原时让
    //   version 跟随 package.json（唯一真源），只替换顶部那一行、保留原格式。
    let text = confClean;
    try {
      const pkgVer = JSON.parse(fs.readFileSync(PKG, "utf8")).version;
      if (pkgVer) {
        text = confClean.replace(
          /^(\s*"version"\s*:\s*")[^"]+(")/m,
          (m, a, b) => a + pkgVer + b);
      }
    } catch (e) { /* 保持 git 原样 */ }
    fs.writeFileSync(CONF, text, "utf8");
    console.log("      tauri.conf.json ← git HEAD（version 跟随 package.json）");
  } else if (fs.existsSync(FALLBACK_BAK)) {
    // ★ 兜底：git 找不到（PowerShell 的 PATH 里通常没有 Git），
    //   用打包前存下的原始副本还原 —— 至少不会把仓库留在脏状态。
    fs.copyFileSync(FALLBACK_BAK, CONF);
    fs.unlinkSync(FALLBACK_BAK);
    console.log("      tauri.conf.json ← 兜底备份");
  } else {
    console.log("      （读不到 git 版本也没有兜底备份，tauri.conf.json 保持现状）");
  }
  // Cargo.toml 的 package.name 复位成 xk-desktop（git 里就是这个名）
  const raw = fs.readFileSync(CARGO, "utf8");
  const re = /^(\s*name\s*=\s*")xk-[a-z]+(")/m;
  if (re.test(raw)) {
    fs.writeFileSync(CARGO, raw.replace(re, `$1xk-desktop$2`), "utf8");
    console.log("      Cargo.toml name → xk-desktop");
  }
  // ★ 2026-11-13：Cargo.lock 里的包名条目也要复位。改 Cargo.toml 的 name 后
  //   cargo 会重写 lock（xk-student / xk-offline …），以前 restore 只管
  //   Cargo.toml，导致每打一次包 git 就多一处无意义改动。
  const LOCK = path.join(HERE, "src-tauri", "Cargo.lock");
  if (fs.existsSync(LOCK)) {
    const lockRaw = fs.readFileSync(LOCK, "utf8");
    const lockOut = lockRaw.replace(/^(name = ")xk-[a-z]+(")$/m, "$1xk-desktop$2");
    if (lockOut !== lockRaw) {
      fs.writeFileSync(LOCK, lockOut, "utf8");
      console.log("      Cargo.lock name → xk-desktop");
    }
  }
}

if (mode === "--restore") {
  restore();
  process.exit(0);
}

if (!ENTRY[mode]) {
  console.error("用法：node pack-conf.cjs <student|teacher|teach> | --restore");
  process.exit(2);
}

const [product, ident, extraResources, iconName] = ENTRY[mode];
// ★ 产品版本可被构建时注入（离线版 1.0.0 与双端 4.3.6 是两条版本线，
//   同一个工作树里不能改 package.json，否则会污染双端）。
//   XK_PRODUCT_VERSION 只影响安装包元数据/显示；内核 API 版本另走 XK_API_VERSION。
const version = process.env.XK_PRODUCT_VERSION
  || JSON.parse(fs.readFileSync(PKG, "utf8")).version
  || "0.0.0";

// ★ 基准：**优先用 git 里的干净版本**，保证每次打包的起点一致
//   （不受上一次打包失败留下的脏状态影响）。
//   读不到 git 时退回当前文件（并留一份兜底备份，好让 --restore 能还原）。
let confText = gitShow("desktop/src-tauri/tauri.conf.json");
if (confText == null) {
  console.log("      （读不到 git 版本，用当前文件当基准）");
  confText = fs.readFileSync(CONF, "utf8");
  fs.writeFileSync(FALLBACK_BAK, confText, "utf8");
}
const conf = JSON.parse(confText);

conf.productName = product;
conf.identifier = ident;
conf.version = version;

// ---- 资源：题库（教师 / 讲题 / 离线端要，学生端也带）----
// key = 源文件，value = 目标路径（**相对安装目录 $INSTDIR**）。
// ★ 为什么要**逐文件**列，不能用 glob：
//   Tauri 的模板是 `File /a "/oname=<value>" "<key>"` —— value 是**单个文件**的
//   目标路径，glob 展开后所有文件共用同一个 oname → **目录层级被压平**
//   （题库/2026保定信息技术全抽题库/question.mdb 会变成 题库/question.mdb，
//     内核就认不出这是个题库了 —— is_bank() 看的就是 question.mdb 在不在）。
//   题库有 100 多个文件，这里直接扫目录生成映射，结构原样保留。
// ★ 路径基准是 **src-tauri/**（tauri.conf.json 所在目录），
//   题库在项目根 → 要上两级：../../题库（写 ../题库 会去找 desktop/题库）。
// ★ 6.4.2：学生端**不再带题库**（"只留壳"）。
//   学生端开机后从教师机 19101 整包取题库与规则（5.10 内容同步 + 6.4.1 更新包），
//   身上带一份题库等于带一份永远过期的副本，还会掩盖"拉包失败"这种真故障 ——
//   老师看到有题可做，其实是随包那份旧的。
//   教师端 / 讲题端仍然带（教师机自己就是题库的家）。
const NEEDS_BANK = mode !== "student";
const BANK_SRC = path.join(HERE, "..", "题库");   // 项目根的「题库」
const BANK_REL = "题库";                            // 装到 $INSTDIR\题库（3.x 的位置）
const resources = {};
function addBankFiles(dir, rel) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const abs = path.join(dir, e.name);
    const r = rel ? `${rel}/${e.name}` : e.name;
    if (e.isDirectory()) addBankFiles(abs, r);
    else {
      // src 已经是「相对 src-tauri」的路径（题库在项目根 → ../../题库/…）
      const src = path.relative(path.join(HERE, "src-tauri"), abs).split(path.sep).join("/");
      resources[src] = `${BANK_REL}/${r}`;
    }
  }
}
if (NEEDS_BANK && fs.existsSync(BANK_SRC)) addBankFiles(BANK_SRC, "");
else if (!NEEDS_BANK) console.log("      学生端：不打包题库 / 题库转储（远程内容服务）");

// ---- 资源：随包题库转储（4.0 机房版必需）----
// ★ 为什么单独加：机房只装 32 位 Office 2010，没有 64 位 Access 驱动，
//   内核对 question.mdb 走 pyodbc 直读必然失败（"题库未加载、0 题"）。
//   内核优先读这份**预转好的 JSON**（按 mdb 的 sha256 校验），不需要任何驱动。
//   ★★ 必须加在这里：下面这行会把 conf.bundle.resources **整个覆盖**
//      （conf.bundle.resources = resources），所以直接改 tauri.conf.json
//      里那条映射是**没用的** —— 打完一次就被 pack-conf 还原掉了。
//   换题库后要重新生成：python tools/make_bank_cache.py
const CACHE_SRC = path.join(HERE, "..", "data", "bankcache");
if (NEEDS_BANK && fs.existsSync(CACHE_SRC)) {
  for (const e of fs.readdirSync(CACHE_SRC, { withFileTypes: true })) {
    if (!e.isFile()) continue;
    const abs = path.join(CACHE_SRC, e.name);
    const src = path
      .relative(path.join(HERE, "src-tauri"), abs)
      .split(path.sep)
      .join("/");
    resources[src] = `data/bankcache/${e.name}`;
  }
  console.log("      题库转储：data/bankcache（免 Access 驱动）");
} else if (NEEDS_BANK) {
  console.log("      ⚠ 缺少 data/bankcache/question.cache.json —— 机房机器会「题库未加载」");
}

for (const r of extraResources) resources[r] = r;   // 教师端的 resources/xk-teach.exe
conf.bundle = conf.bundle || {};
conf.bundle.resources = resources;

// ---- 图标：按入口换（学生端 / 教师端不一样）----
//   NSIS 安装程序与卸载器的图标都取自 bundle.icon；
//   exe 的图标由 build.rs 按编译期 entry 选（那边是硬编码的路径）。
// ★ 各尺寸的 PNG 是**预先生成好**放在 icons/ 下的（icon-32/128/256.png），
//   不在这里现抽 —— 打包脚本里调 Python 不可靠（PowerShell 的 PATH 里
//   python 是 Windows Store 占位符），而且现抽会把中间文件写进仓库。
const icons = [];
for (const s of [32, 128, 256]) {
  const rel = `icons/${iconName}-${s}.png`;
  if (fs.existsSync(path.join(HERE, "src-tauri", rel))) icons.push(rel);
}
const icoRel = `icons/${iconName}.ico`;
if (fs.existsSync(path.join(HERE, "src-tauri", icoRel))) icons.push(icoRel);
if (icons.length) {
  conf.bundle.icon = icons;
  // ★★ 安装向导与卸载器的图标也要设（3.x 的 nsi 里 `MUI_ICON` / `MUI_UNICON`
  //   用的是自己的 app_icon.ico）。不设的话 NSIS 用默认图标 ——
  //   装的时候标题栏是"电脑+盾牌"、完成页是"球+地球"，一眼不是我们的软件。
  conf.bundle.windows = conf.bundle.windows || {};
  conf.bundle.windows.nsis = conf.bundle.windows.nsis || {};
  conf.bundle.windows.nsis.installerIcon = icoRel;
  conf.bundle.windows.nsis.uninstallerIcon = icoRel;
  console.log(`      图标：${iconName}`);
}

// ---- 许可协议（3.x 有，缺了会被问"安装协议呢"）----
conf.bundle.licenseFile = "../license.txt";   // 相对 src-tauri 目录
conf.bundle.publisher = "信考讲练";
conf.bundle.copyright = "Copyright © 2026 信考讲练（教育公益 · 非商业）";

// ---- NSIS：简体中文界面 + 当前用户安装（不需要管理员）----
conf.bundle.windows = conf.bundle.windows || {};
conf.bundle.windows.nsis = conf.bundle.windows.nsis || {};
conf.bundle.windows.nsis.installMode = "currentUser";
conf.bundle.windows.nsis.languages = ["SimpChinese"];
conf.bundle.windows.nsis.displayLanguageSelector = true;
// ★ WebView2 运行时：Win10 上可能没装，缺了壳根本起不来。
//   minimumWebview2Version 从 Tauri 2.10 起已迁移到 bundle.windows 层
//   （nsis 层的同名字段被标记 deprecated），下面统一设在新位置。
conf.bundle.windows.nsis.startMenuFolder = mode === "offline" ? "信考练习离线版" : "信考讲练";
// ★ 2026-11-13 离线版：自带 WebView2 离线安装器（检测到系统缺少就静默安装，
//   全程不需要联网，成品约 +127MB）。字段在 bundle.windows 层，不是 nsis 层。
//   这里主动写入而不是只改 tauri.conf.json —— 本脚本以 git HEAD 为基准重建配置，
//   未提交的手改会在打包时被整体覆盖掉。
conf.bundle.windows.minimumWebview2Version = "1.0.0.0";
if (mode === "offline") {
  conf.bundle.windows.webviewInstallMode = { type: "offlineInstaller", silent: true };
} else {
  delete conf.bundle.windows.webviewInstallMode;
}
// ★ 清掉可能残留在配置里的 installerHooks（见下面的说明，这个字段不能用）
delete conf.bundle.windows.nsis.installerHooks;
// ★ 故意**不**用 installerHooks（NSIS 钩子）：
//   Tauri v2 的模板在 StrFunc 动态生成的宏（StrCase / StrLoc）之后
//   include 钩子文件，NSIS 3.13 会判定成"在宏里定义宏"而直接失败：
//     Error: can't define a macro inside a macro!
//   （把钩子简化成 4 个空宏、加 BOM、改纯 ASCII —— 都一样报错。）
//   3.x 的几条卸载要求，4.0 分别由别处覆盖：
//     · 清理残留练习盘映射 → 内核 vdrive 自己处理（复用上次残留 + atexit 卸载）
//     · 删题库            → 题库在安装目录的 resources 下，Tauri 默认删安装目录
//     · 练习数据要不要删 → Tauri 默认**保留**用户目录里的数据
//                          （比 3.x 的"弹窗问"更安全：成绩不会因卸载而丢）

fs.writeFileSync(CONF, JSON.stringify(conf, null, 2) + "\n", "utf8");
console.log(`      tauri.conf.json → ${product} / ${ident} / ${version}`);

// ★ Cargo.toml 的 package.name 也要改（NSIS 打包器按它找主 exe）。
//   三个入口三个名字，三个安装包才不会互相覆盖。
//   ★ 为什么在 Node 里改而不是 PowerShell 的 Get-Content/Set-Content：
//   PS 5.1 的 Set-Content -Encoding utf8 会**重写整个文件的编码与换行**
//   （CRLF → LF、可能加 BOM）→ git diff 凭空多出几百行，
//   而且还原也还原不回原样（还原的是"被改过的编码"）。
//   Node 的 fs 按字节读写，**只动那一行**。
// ★ 只替换**引号里的内容**，不碰行尾 —— 之前用 /^name = "xk-[a-z]+"\r?$/m
//   会把行尾的 CR 一起吃掉（替换文本里没有 CR）→ 那一行变成 LF，
//   文件里 CRLF/LF 混用，diff 和后续匹配都出问题。
//   还要匹配**任意** xk-* 开头：上一轮跑剩的名字可能是 xk-student /
//   xk-teacher…（上次构建被打断时没还原），写死 xk-desktop 会匹配不上。
{
  const raw = fs.readFileSync(CARGO, "utf8");
  const re = /^(\s*name\s*=\s*")xk-[a-z]+(")/m;
  // ⚠ 判断"找到没有"要看 **match**，不能看 out === raw：
  //   当前名字恰好就是目标名（连续跑同一个入口）时，替换后内容一样，
  //   out === raw 会**误报**"没找到"而中断打包（实测踩过）。
  if (!re.test(raw)) {
    console.error('  ★ Cargo.toml 里没找到 name = "xk-…"，无法改产物名');
    process.exit(3);
  }
  const out = raw.replace(re, `$1xk-${mode}$2`);
  fs.writeFileSync(CARGO, out, "utf8");
  console.log(`      Cargo.toml name → xk-${mode}`);
}

# 编译 Tauri 壳 —— 在「普通 PowerShell」里跑
#
# 用法：
#     cd <仓库根>\desktop     （路径不写死，换机直接进自己的 desktop 目录）
#     powershell -ExecutionPolicy Bypass -File .\build-shell.ps1                # 学生端
#     powershell -ExecutionPolicy Bypass -File .\build-shell.ps1 -Entry teacher  # 教师端
#
# ★ 两端各一个安装包：入口在**编译期**写进二进制（build.rs 的 XK_ENTRY_BUILD），
#   用户双击图标不用设任何环境变量，打开的就是对的端。
#
# 2026-11-11 新开发机已补齐：VS Build Tools 在 D:\VSBuildTools、
# Rust 在 %USERPROFILE%\.cargo（旧机器是 D:\dev\rust，下方仍保留兜底探测）；
# SDK 库路径由下方 vcvars + 兜底逻辑解析（第 2 步的 SDK 兜底保证 LIB 含 kernel32.lib）。
# 早先写「沙箱不能打包」是误判——实际工具链探测 + SDK 兜底已覆盖本机环境，照常出包即可。
# 个别机器若 reg.exe 被安全中心黑名单拦截，下方第 3 步的 SDK 兜底仍能保证链接通过。
#
# 本版修正（2026-11-02）：
#   · 去掉用 cl.exe 编译 .rs 的错误预检（cl 是 C/C++ 编译器，会报 D9024）；
#     改为**静态检查** link.exe + kernel32.lib，零副作用。
#   · cargo 调用改走 cmd /c：PowerShell 5.1 会把原生程序的 stderr 当成异常，
#     配合 $ErrorActionPreference=Stop 会在第一行编译输出时就中断。

param(
    # student = 学生端；teacher = 教师端（带托盘保活 + 教师模式内核）；
    # teach   = 讲题端（--mode teach：挂练习盘、不上报成绩、数据目录独立）
    [ValidateSet("student", "teacher", "teach", "offline")]
    [string]$Entry = "student",

    # 离线版独立版本线（1.0.0）：构建时注入，不改仓库里的 package.json
    [string]$Version = "",

    # -Bundle：额外产出 NSIS **可视化安装程序**（默认只出 exe）
    [switch]$Bundle,

    # -SkipFrontend：复用已有的 dist（改界面时省一次 npm build）
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"

# ★ 兜底还原：打包过程中会临时改两个文件（tauri.conf.json 的产品名/identifier、
#   Cargo.toml 的 package.name）。
#   脚本中途 throw 或被打断时，若不还原，仓库里就会留下
#   「Cargo.toml 叫 xk-teacher」+「tauri.conf.json 是教师端配置」这种脏状态，
#   下次构建出来的包名就错了 —— 很难一眼看出是哪来的。
#   ★ 还原走 pack-conf.cjs --restore：基准取自 **git 的干净版本**，
#   所以即使上一次打包就留下了脏状态，这次也能还原干净。
function Restore-PackFiles {
    $pack = Join-Path $PSScriptRoot "pack-conf.cjs"
    if (Test-Path $pack) {
        & node $pack --restore | Out-Null
    }
}
trap {
    Restore-PackFiles
    Write-Host "★ 构建中断：已还原打包用的临时改动" -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "===== 编译目标：$Entry =====" -ForegroundColor Yellow

# ★ 工具链位置不再写死（2026-11 机房构建机把 VS / Rust 都装到了 D 盘）：
#   按「环境变量 → 默认安装位置 → 常见自定义位置」依次探测，
#   找不到再报错（报错里写清试过哪些路径，省得来回猜）。
$vsCands = @(
    $env:VS_BUILDTOOLS,
    "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools",
    "${env:ProgramFiles}\Microsoft Visual Studio\2022\BuildTools",
    "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\Community",
    "${env:ProgramFiles}\Microsoft Visual Studio\2022\Community",
    "D:\VSBuildTools", "D:\BuildTools", "D:\VS\BuildTools"
) | Where-Object { $_ -and (Test-Path (Join-Path $_ "VC\Auxiliary\Build\vcvars64.bat")) }
$vsRoot = @($vsCands)[0]
if (-not $vsRoot) {
    throw @"
找不到 vcvars64.bat。请安装 VS Build Tools（勾选「使用 C++ 的桌面开发」），
或设环境变量 VS_BUILDTOOLS 指向 BuildTools 根目录（含 VC\Auxiliary\Build\vcvars64.bat）。
"@
}
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"

# 编译器自带的 Windows SDK 位置以环境变量为准，这里只做兜底探测
$sdkRoot = @(
    "${env:ProgramFiles(x86)}\Windows Kits\10",
    "${env:ProgramFiles}\Windows Kits\10",
    "C:\Program Files (x86)\Windows Kits\10"
) | Where-Object { $_ -and (Test-Path (Join-Path $_ "Lib")) } | Select-Object -First 1

# Rust：CARGO_HOME → 用户目录 → 常见的自定义安装位置
if (-not $env:CARGO_HOME -and (Test-Path "D:\dev\rust\.cargo\bin\cargo.exe")) {
    $env:CARGO_HOME = "D:\dev\rust\.cargo"
    $env:RUSTUP_HOME = "D:\dev\rust\.rustup"
}
$cargoCands = @()
if ($env:CARGO_HOME) { $cargoCands += (Join-Path $env:CARGO_HOME "bin\cargo.exe") }
$cargoCands += (Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe")
$cargoCands += "D:\dev\rust\.cargo\bin\cargo.exe"
$cargo = $cargoCands | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $cargo) {
    throw "找不到 cargo（试过 CARGO_HOME、%USERPROFILE%\.cargo、D:\dev\rust\.cargo）。Rust 没装好？"
}
# cargo 所在目录前插 PATH：npx tauri 是**另起进程**去调 cargo 的，
# 只把 $cargo 找出来没用，PATH 里没有它照样报「cargo not found」。
$env:PATH = "$(Split-Path $cargo -Parent);$env:PATH"

Write-Host "      VS   : $vsRoot"
Write-Host "      cargo: $cargo"

Write-Host "[1/4] 初始化 MSVC 环境…" -ForegroundColor Cyan
$envOut = cmd /c "call `"$vcvars`" & set"
foreach ($line in $envOut) {
    if ($line -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
    }
}
if (-not $env:VCToolsInstallDir) { throw "vcvars 没生效（VCToolsInstallDir 为空）" }

# 兜底：vcvars 有时认不出 SDK（注册表被清理 / 精简系统），LIB 里只有 VC 的 lib。
$sdkVer = $null
if ($sdkRoot -and (Test-Path "$sdkRoot\Lib")) {
    $sdkVer = (Get-ChildItem "$sdkRoot\Lib" -Directory |
               Sort-Object Name -Descending | Select-Object -First 1).Name
    $um = "$sdkRoot\Lib\$sdkVer\um\x64"
    if ((Test-Path $um) -and ($env:LIB -notlike "*Windows Kits*")) {
        $env:LIB = "$env:LIB;$um;$sdkRoot\Lib\$sdkVer\ucrt\x64"
        $env:INCLUDE = "$env:INCLUDE;$sdkRoot\Include\$sdkVer\um;$sdkRoot\Include\$sdkVer\ucrt;$sdkRoot\Include\$sdkVer\shared"
    }
}

Write-Host "[2/4] 预检：链接器与 SDK 库…" -ForegroundColor Cyan
$link = Join-Path $env:VCToolsInstallDir "bin\HostX64\x64\link.exe"
if (-not (Test-Path $link)) { throw "找不到 link.exe：$link" }
$hasSdk = ($env:LIB -like "*Windows Kits*") -or ($env:LIB -like "*\um\x64*")
if (-not $hasSdk) {
    throw @"
LIB 里没有 Windows SDK 的库路径（链接会报 LNK1181: 无法打开输入文件 kernel32.lib）。
请确认已安装「Windows 10/11 SDK」组件，或手动执行：
    & "$sdkRoot\Lib\$sdkVer\um\x64"  是否存在
"@
}
Write-Host "      ok：link.exe 就位，LIB 含 SDK" -ForegroundColor Green
Write-Host "      VC  : $env:VCToolsInstallDir"
Write-Host "      SDK : $sdkVer"

# sidecar 必须先打好包：Tauri 的 externalBin 在编译期就要把 xk-core 嵌进产物
$sidecar = Join-Path $PSScriptRoot "src-tauri\binaries\xk-core-x86_64-pc-windows-msvc.exe"
if (-not (Test-Path $sidecar)) {
    Write-Host "      缺少 sidecar，先打包内核：" -ForegroundColor Yellow
    Write-Host "        python -m PyInstaller core/core.spec --noconfirm --distpath dist --workpath build/core" -ForegroundColor Yellow
    Write-Host "        copy dist\xk-core.exe desktop\src-tauri\binaries\xk-core-x86_64-pc-windows-msvc.exe" -ForegroundColor Yellow
    throw "sidecar 不存在：$sidecar"
}
Write-Host ("      sidecar: {0:N1} MB" -f ((Get-Item $sidecar).Length / 1MB))

Write-Host "[2.5/4] 构建前端（壳内嵌 dist，改了界面必须先重建）…" -ForegroundColor Cyan

# ★ 这台机器的 Node 是 WorkBuddy 自带的，**没有加进系统 PATH**：
#     C:\Users\liyan\.workbuddy\binaries\node\versions\22.22.2-6\npm.cmd
#   直接 `cmd /c "npm run build"` 会报 "npm 不是内部或外部命令"。
#   这里按「PATH → 常见安装位置 → WorkBuddy 自带（取最高版本）」依次找，
#   找到后把它所在目录**前插**进 PATH —— npm.cmd 内部还要调 node。
function Find-Npm {
    $cmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $cands = @(
        (Join-Path $env:ProgramFiles "nodejs\npm.cmd"),
        (Join-Path ${env:ProgramFiles(x86)} "nodejs\npm.cmd"),
        (Join-Path $env:LOCALAPPDATA "Programs\nodejs\npm.cmd"),
        (Join-Path $env:APPDATA "npm\npm.cmd")
    )
    foreach ($c in $cands) { if ($c -and (Test-Path $c)) { return $c } }

    # WorkBuddy 自带 Node：按版本号倒序取最新的一个
    #   ★ 目录里还有 .locks 之类的非版本目录，直接 [version] 强转会抛异常
    $wb = Join-Path $env:USERPROFILE ".workbuddy\binaries\node\versions"
    if (Test-Path $wb) {
        $hit = Get-ChildItem $wb -Directory -ErrorAction SilentlyContinue |
               Where-Object { $_.Name -match '^\d+\.\d+' } |
               Sort-Object { [version](($_.Name -replace '-.*$', '')) } -Descending |
               ForEach-Object { Join-Path $_.FullName "npm.cmd" } |
               Where-Object { Test-Path $_ } |
               Select-Object -First 1
        if ($hit) { return $hit }
    }
    return $null
}

# ★ Git 也必须在 PATH 里：pack-conf.cjs --restore 会调 `git show` 取干净配置。
#   WorkBuddy 自带的 PortableGit 换机后常不在系统 PATH，这里按版本目录探测并前插。
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    $pgRoot = Join-Path $env:USERPROFILE ".workbuddy\binaries\PortableGit\versions"
    if (Test-Path $pgRoot) {
        $gitExe = Get-ChildItem $pgRoot -Directory -ErrorAction SilentlyContinue |
                  Sort-Object Name -Descending |
                  ForEach-Object { Join-Path $_.FullName "cmd\git.exe" } |
                  Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($gitExe) { $env:PATH = "$(Split-Path $gitExe -Parent);$env:PATH" }
    }
}

$npm = Find-Npm
$distIndex = Join-Path $PSScriptRoot "dist\index.html"

if ($npm) {
    $nodeDir = Split-Path $npm -Parent
    $env:PATH = "$nodeDir;$env:PATH"
    Write-Host "      npm: $npm"
    Push-Location $PSScriptRoot
    try {
        # 直接 & 调用（.cmd 由 PowerShell 转交），不走 cmd /c：
        #   npm 可能落在 "C:\Program Files\nodejs"，带空格的路径套 cmd /c 的引号规则很容易踩坑
        & $npm run build
        $npmCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($npmCode -ne 0) { throw "npm run build 失败（exit $npmCode）" }
    if (-not (Test-Path $distIndex)) { throw "前端构建产物缺失：$distIndex" }
    Write-Host "      ok：dist 已重建" -ForegroundColor Green
} elseif (Test-Path $distIndex) {
    # 找不到 npm 但已有 dist：沿用旧产物并把话说清楚，别让壳编出个空界面
    Write-Host "      未找到 npm，沿用现有 dist（可能不是最新界面）" -ForegroundColor Yellow
    Write-Host "      如需重建：确认 node 已安装，或手动在 desktop\ 里跑 npm run build" -ForegroundColor Yellow
} else {
    throw @"
既找不到 npm，也没有 dist\index.html —— 壳里会是一片空白。
请先安装 Node.js（或把 node 加入 PATH），再在 desktop\ 里跑一次 npm install && npm run build。
"@
}

Write-Host "[3/4] 编译 Tauri 壳（首次 8~15 分钟，请勿关窗口）…" -ForegroundColor Cyan

# ★ 入口编进二进制：build.rs 读这个环境变量，写成 XK_ENTRY_BUILD。
#   必须**在 cargo build 之前**设置 —— build.rs 只在编译时跑一次。
$env:XK_ENTRY = $Entry
Write-Host "      入口：$Entry（编译期写死）" -ForegroundColor Green

# ★ 每个入口一个专属 identifier（Windows 上单实例插件拿它当互斥键）。
#   共用 identifier 的话：教师端开着的时候，讲题端会被当成"第二个实例"顶掉，
#   老师点「讲题窗口」什么都不会发生。
$ident = switch ($Entry) {
    "teacher" { "cn.xk.practice.teacher" }
    "teach"   { "cn.xk.practice.teach" }
    "offline" { "cn.xk.practice.offline" }
    default   { "cn.xk.practice" }
}

# ★ 产品名 / 版本：NSIS 的安装包名与安装目录都用它。
#   三个入口必须各有一个名字，否则三个安装包同名，老师分不清装的是哪个。
$productName = switch ($Entry) {
    "teacher" { "信考讲练教师端" }
    "teach"   { "信考讲练讲题端" }
    "offline" { "信考练习离线版" }
    default   { "信考讲练学生端" }
}
# 版本：双端用 package.json；离线版由 -Version 注入独立版本线 1.0.0。
#   XK_PRODUCT_VERSION → pack-conf.cjs（安装包元数据）/ build.rs（XK_APP_VERSION）
#   VITE_PRODUCT_VERSION → vite.config.ts（前端 __APP_VERSION__）
#   内核 API 版本恒取 package.json，由 build.rs 的 XK_API_VERSION 单独传给内核。
if ($Version) {
  $env:XK_PRODUCT_VERSION = $Version
  $env:VITE_PRODUCT_VERSION = $Version
  $pkgVersion = $Version
} else {
  Remove-Item Env:XK_PRODUCT_VERSION -ErrorAction SilentlyContinue
  Remove-Item Env:VITE_PRODUCT_VERSION -ErrorAction SilentlyContinue
  $pkgVersion = (Get-Content -Raw (Join-Path $PSScriptRoot "package.json") | ConvertFrom-Json).version
}

$cfg = @{
    identifier  = $ident
    productName = $productName
    version     = $pkgVersion
}
# ★ 4.0 起教师端**不再需要**随包附带 xk-teach.exe：
#   讲题已合并成教师端里的第二个原生窗口（同一程序、同一内核），
#   侧栏「讲题窗口」按钮直接开新窗口，不需要找 exe。
#   （旧做法要拷 xk-teach.exe 到 resources\，还要求先编 -Entry teach，
#     忘了就报"没找到讲题程序" —— 现在这个坑没有了。）
$resDir = Join-Path $PSScriptRoot "src-tauri\resources"
if (Test-Path $resDir) {
    Remove-Item (Join-Path $resDir "xk-teach.exe") -Force -ErrorAction SilentlyContinue
}
$env:TAURI_CONFIG = $cfg | ConvertTo-Json -Depth 6 -Compress
Write-Host "      identifier：$ident" -ForegroundColor Green
Write-Host "      产品名：$productName  版本：$pkgVersion" -ForegroundColor Green

# ★ 打包前改写三个文件，打完用 `pack-conf.cjs --restore` 还原：
#   ① tauri.conf.json —— 打包器读它（TAURI_CONFIG 只在编译期生效，CLI 读不到）；
#   ② Cargo.toml      —— 主 exe 名 = package.name，三个入口三个名字。
#   ★ 为什么不用「复制成 .packbak 再移回来」：
#     那个做法的**基准会被污染** —— 上一次打包失败没还原时，仓库里留着
#     「教师端配置」，下一次打包把它当基准备份，打完还原回去还是
#     「教师端配置」→ 仓库永远是脏的，下一次的包名也会错。
#     现在 pack-conf.cjs 每次都从 **git 的干净版本**重新生成基准，
#     还原也是回到 git 的干净版本 —— 不受上一次打包的影响。
$confPath = Join-Path $PSScriptRoot "src-tauri\tauri.conf.json"

# ★ 改写用 Node 而不是 PowerShell：
#   · `python` 在这台机器的 PowerShell 里解析到的是 Windows Store 的**占位符**
#     （WindowsApps 目录下的 python.exe），执行它只返回 9009；
#   · PowerShell 的 Set-Content -Encoding utf8 会**重写整个文件的编码与换行**
#     （CRLF → LF、可能加 BOM）→ git diff 凭空多几百行，还原也还原不回原样；
#   · Node 的 fs 按字节读写，**只动该动的那一行**。
#   （用 .cjs：package.json 里有 "type":"module"，.js 会被当 ESM，require 不可用）
& node (Join-Path $PSScriptRoot "pack-conf.cjs") $Entry
if ($LASTEXITCODE -ne 0) { throw "改写打包配置失败" }


# ★ 编译前先清掉残留进程：仍在跑的 xk-core.exe 会锁住
#   target\release\xk-core.exe，而 tauri-build 在编译期要把它删掉重拷
#   （lib.rs:163 `fs::remove_file(&dest).unwrap()`），撞上占用就 panic：
#     error: failed to run custom build command ... os error 5 拒绝访问
#   实测过一次：上一轮启动测试留下的孤儿 sidecar 让整个构建在第 3 步失败。
$stale = Get-Process xk-core, xk-desktop, xk-student, xk-teacher, xk-teach, xk-offline -ErrorAction SilentlyContinue
if ($stale) {
    $ids = ($stale | ForEach-Object { $_.Id }) -join ", "
    Write-Host "      结束残留进程（会锁住 sidecar）：$ids" -ForegroundColor Yellow
    $stale | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 600
    $left = Get-Process xk-core, xk-desktop, xk-student, xk-teacher, xk-teach, xk-offline -ErrorAction SilentlyContinue
    if ($left) { throw "仍有进程未退出（$($left.Id -join ", ")），请手动在任务管理器结束后再构建" }
}

Push-Location $PSScriptRoot
try {
    # 必须走 cmd /c：PS 5.1 会把 cargo 写往 stderr 的进度当成异常
    #
    # ★ --features custom-protocol 不能少！
    #   tauri 的 build.rs 里是 `let dev = !custom_protocol;`：不带这个 feature，
    #   编出来的是"开发模式壳"，运行时去连 devUrl(http://127.0.0.1:5173)，
    #   没开 vite 就是「无法访问此页面 ERR_CONNECTION_REFUSED」（踩过一次）。
    #   带上它，前端资源才内嵌进 exe，窗口走 http://tauri.localhost，离线可用。
    if ($Bundle) {
        # ★ tauri CLI 的 build = cargo build --release --features custom-protocol
        #   + 打 NSIS 包。**它自己会带 custom-protocol** —— 不带就编出"开发模式壳"，
        #   运行时去连 devUrl(http://127.0.0.1:5173)，离线机器上直接白屏。
        #   走 npx 而不是全局 tauri：@tauri-apps/cli 已经在 devDependencies 里。
        Write-Host "      tauri build（编译 + NSIS 打包，首次会下载 NSIS 工具链）…" -ForegroundColor Cyan
        $cmdLine = "npx --no-install tauri build"
    } else {
        # ★ 不打包时也**必须走 tauri CLI**，不能用 cargo build --features custom-protocol：
        #   custom-protocol 是 **tauri crate 的 feature**，而我们的 crate 叫
        #   xk-desktop → `cargo build --features custom-protocol` 报
        #   "the package 'xk-desktop' does not contain this feature: custom-protocol"。
        #   （实测踩过：非打包路径编不出来。）
        #   tauri CLI 会自己带上正确的 feature 与参数。
        Write-Host "      tauri build --no-bundle（只编译，不打安装包）…" -ForegroundColor Cyan
        $cmdLine = "npx --no-install tauri build --no-bundle"
    }
    cmd /c $cmdLine
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($code -ne 0) {
    throw "编译失败（exit $code），把上面最后 20 行发我"
}

Write-Host ""
Write-Host "[4/4] 产物：" -ForegroundColor Green
# ★ 产物名 = Cargo.toml 的 package.name（上面已改成 xk-<entry>）
# CARGO_TARGET_DIR：允许把 Rust 产物放到工作区外的纯 ASCII 短路径。
# 换机后工作区路径含中文/括号时，MSVC link.exe 会挂起；同时工作区文件监控
# 会在 rustc 删 .rcgu.o 时抢句柄报 os error 32。两条都能靠它绕开。
$targetRoot = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $PSScriptRoot "src-tauri\target" }
$exe = Join-Path $targetRoot "release\xk-$Entry.exe"
if (-not (Test-Path $exe)) {
    throw "没找到产物：$exe，请检查上面的编译输出"
}

# ★ 三个入口各一个产物，避免互相覆盖：
#     学生端 xk-student.exe
#     教师端 xk-teacher.exe
#     讲题端 xk-teach.exe   （备用形态：4.0 的讲题已合并进教师端）
$outPath = $exe
"      $outPath"
"      {0:N1} MB" -f ((Get-Item $outPath).Length / 1MB)

# ★ NSIS 安装包（-Bundle 时才有）
$setup = $null
if ($Bundle) {
    $nsisDir = Join-Path $targetRoot "release\bundle\nsis"
    if (Test-Path $nsisDir) {
        $setup = Get-ChildItem $nsisDir -Filter "*setup.exe" |
                 Sort-Object LastWriteTime -Descending | Select-Object -First 1
    }
    if ($setup) {
        Write-Host ""
        Write-Host "      ★ 安装程序：" -ForegroundColor Green
        "        $($setup.FullName)"
        "        {0:N1} MB" -f ($setup.Length / 1MB)
    } else {
        Write-Host "      ★ 没找到 NSIS 安装包（查 src-tauri\target\release\bundle\nsis）" -ForegroundColor Yellow
    }
}
# ★ 还原构建时的临时改动（Cargo.toml 的 package.name、tauri.conf.json）
#   —— 别把打包噪音留在仓库里。
#   基准来自 git 的干净版本（pack-conf.cjs --restore），不会被上一次打包污染。
& node (Join-Path $PSScriptRoot "pack-conf.cjs") --restore

Write-Host ""
if ($Entry -eq "teacher") {
    Write-Host "教师端预期：" -ForegroundColor Yellow
    Write-Host "  · 标题栏「信考讲练教师端」，侧栏是 概览/学生/讲题/错题/学情/设置"
    Write-Host "  · 侧栏底部显示「监听中 · 端口」与本机 IP（老师照着让学生连）"
    Write-Host "  · 点关闭按钮 → 缩到托盘**继续收成绩**；托盘菜单「退出」才真退出"
    Write-Host "  · 二次启动不会新开进程，只会唤起已有窗口"
    Write-Host "  · 侧栏「讲题」→ 主界面内的一页（顶上还是教师端顶栏，下发状态随手可见）"
    Write-Host "  · 讲题页右上角「弹出独立窗口」→ 双屏投影时把讲题丢到扩展屏（同一内核、同一数据源）"
    Write-Host "  · 「上课」先选班级：整堂课只看本班、下发只发本班；「下课」按班级存扣分并重置全部状态"
} elseif ($Entry -eq "teach") {
    Write-Host "讲题端预期：" -ForegroundColor Yellow
    Write-Host "  · 标题栏「信考讲练 · 讲题」"
    Write-Host "  · 顶栏有「题库就绪 · N 题」；**不弹班级姓名登记**，也没有「求指教」"
    Write-Host "  · 不上报成绩、不进班级统计（内核 --mode teach，不挂 reporter）"
} elseif ($Entry -eq "offline") {
    Write-Host "离线版预期：" -ForegroundColor Yellow
    Write-Host "  · 标题栏「信考练习离线版」；无教师机连接/求指教/下发/竞赛入口"
    Write-Host "  · 内核 --offline：不启动教师机发现与呼叫轮询，不监听/连接 19100"
    Write-Host "  · 成绩库在 %LOCALAPPDATA%\XKPracticeOffline，与联网学生端互不干扰"
    Write-Host "  · 安装包内嵌 WebView2 离线安装器，断网也能自动装运行时"
} else {
    Write-Host "学生端预期：" -ForegroundColor Yellow
    Write-Host "  · 安装包自带 题库/ 与 data/bankcache；学生端本地判分"
    Write-Host "  · 若显示「演示数据」→ 看本窗口里的 [shell] 日志（内核就绪 / 启动失败）"
    Write-Host "  · 关窗后任务管理器里不应残留 xk-core.exe"
}

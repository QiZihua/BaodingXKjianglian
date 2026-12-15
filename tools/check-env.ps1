# check-env.ps1 - 信考讲练构建环境自检
# 用法：powershell -ExecutionPolicy Bypass -File .\tools\check-env.ps1
# 新设备换机、打包前、或构建报错时跑一次；只读，不改任何文件。
$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path $PSScriptRoot -Parent
$results = New-Object System.Collections.ArrayList

function Add-Check([string]$Name, [bool]$Ok, [string]$Detail, [string]$Fix) {
    [void]$results.Add([pscustomobject]@{
        Name = $Name; Ok = $Ok; Detail = $Detail; Fix = $Fix
    })
}

function Get-FirstPath([string[]]$Cands) {
    foreach ($c in $Cands) { if ($c -and (Test-Path $c)) { return $c } }
    return $null
}

# --- Node / 前端 ---
$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
    $nv = (& node --version 2>&1 | Select-Object -First 1)
    Add-Check "Node.js" $true "$nv  ($($node.Source))" ""
} else {
    Add-Check "Node.js" $false "未找到" "安装 Node 22，或把 WorkBuddy 自带目录加入 PATH"
}
$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
Add-Check "npm" ([bool]$npm) $(if($npm){$npm.Source}else{"未找到"}) "PowerShell 里需要 npm.cmd 可直接调用"
$nm = Join-Path $root "desktop\node_modules\.bin\vite.cmd"
Add-Check "前端依赖 node_modules" (Test-Path $nm) $(if(Test-Path $nm){"已安装"}else{"缺失"}) "在 desktop\ 执行 npm ci"

# --- Python / 内核 ---
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$sysPy  = "D:\dev\Python314\python.exe"
$py = Get-FirstPath @($venvPy, $sysPy)
if ($py) {
    $pv = (& $py --version 2>&1 | Select-Object -First 1)
    Add-Check "Python" $true "$pv  ($py)" ""
    if ($py -eq $sysPy) { Add-Check "项目 .venv" $false "尚未创建" "python -m venv .venv，再 pip install -r requirements.txt" }
    else { Add-Check "项目 .venv" $true "已创建" "" }
    $probe = 'import fastapi,uvicorn,PyInstaller,docx,openpyxl,pptx,PIL,lxml,websockets,pyodbc'
    & $py -c $probe 2>&1 | Out-Null
    $depOk = ($LASTEXITCODE -eq 0)
    Add-Check "内核依赖" $depOk $(if($depOk){"fastapi/uvicorn/PyInstaller/三科文档库齐全"}else{"import 失败，检查 pip 输出"}) "pip install -r requirements.txt"
} else {
    Add-Check "Python" $false "未找到 3.14" "安装 Python 3.14 到 D:\dev\Python314"
}

# --- Rust ---
$cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" }
$rustc = Join-Path $cargoHome "bin\rustc.exe"
$cargo = Join-Path $cargoHome "bin\cargo.exe"
if (Test-Path $rustc) {
    Add-Check "rustc (msvc)" $true ((& $rustc -V 2>&1 | Select-Object -First 1)) ""
    Add-Check "cargo" (Test-Path $cargo) ((& $cargo -V 2>&1 | Select-Object -First 1)) ""
} else {
    Add-Check "rustc (msvc)" $false "未找到（$cargoHome）" "rustup-init.exe -y --default-toolchain stable-x86_64-pc-windows-msvc"
    Add-Check "cargo" $false "未找到" "同上"
}
$cfg = Join-Path $cargoHome "config.toml"
Add-Check "crates 国内镜像" ((Test-Path $cfg) -and ((Get-Content $cfg -Raw) -match "rsproxy")) $(if(Test-Path $cfg){$cfg}else{"无 config.toml"}) "写入 rsproxy sparse 源，否则国内拉 crates 容易超时"

# --- MSVC / SDK ---
$vsCands = @(
    $env:VS_BUILDTOOLS,
    "${env:ProgramFiles(x86)}\Microsoft Visual Studio\2022\BuildTools",
    "${env:ProgramFiles}\Microsoft Visual Studio\2022\BuildTools",
    "D:\VSBuildTools"
)
$vsRoot = Get-FirstPath @($vsCands | ForEach-Object { if($_){ Join-Path $_ "VC\Auxiliary\Build\vcvars64.bat" } })
Add-Check "VS Build Tools / vcvars64" ([bool]$vsRoot) $(if($vsRoot){$vsRoot}else{"未找到"}) "安装 VS Build Tools 2022，勾选「使用 C++ 的桌面开发」+ Windows SDK"
$sdkRoot = Get-FirstPath @("${env:ProgramFiles(x86)}\Windows Kits\10", "C:\Program Files (x86)\Windows Kits\10")
$kernel32 = $null
if ($sdkRoot) { $kernel32 = Get-ChildItem (Join-Path $sdkRoot "Lib") -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName "um\x64\kernel32.lib" } | Where-Object { Test-Path $_ } | Select-Object -First 1 }
Add-Check "Windows SDK (kernel32.lib)" ([bool]$kernel32) $(if($kernel32){$kernel32}else{"未找到"}) "随 VS Build Tools 一起安装 Windows 11 SDK"

# --- 运行时 / 工具 ---
$wv = Get-FirstPath @("${env:ProgramFiles(x86)}\Microsoft\EdgeWebView\Application")
Add-Check "WebView2 Runtime" ([bool]$wv) $(if($wv){(Get-ChildItem $wv -Directory | Select-Object -First 1 -ExpandProperty Name)}else{"未找到"}) "安装 Evergreen WebView2 Runtime"
$edge = Get-FirstPath @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "${env:ProgramFiles}\Microsoft\Edge\Application\msedge.exe")
Add-Check "Edge (设计稿截图)" ([bool]$edge) $(if($edge){$edge}else{"未找到"}) "设计稿 HTML 转 PNG 需要 Edge headless"
$git = Get-Command git -ErrorAction SilentlyContinue
if (-not $git) {
    $pgRoot = Join-Path $env:USERPROFILE ".workbuddy\binaries\PortableGit\versions"
    if (Test-Path $pgRoot) {
        $gitExe = Get-ChildItem $pgRoot -Directory | Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName "cmd\git.exe" } | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($gitExe) { $env:PATH = "$(Split-Path $gitExe -Parent);$env:PATH"; $git = Get-Command git -ErrorAction SilentlyContinue }
    }
}
Add-Check "Git" ([bool]$git) $(if($git){(& git --version 2>&1 | Select-Object -First 1)}else{"未找到"}) "pack-conf.cjs --restore 依赖 git 干净版本"

# --- sidecar 新旧 ---
$sidecar = Join-Path $root "desktop\src-tauri\binaries\xk-core-x86_64-pc-windows-msvc.exe"
if (Test-Path $sidecar) {
    $newestPy = Get-ChildItem (Join-Path $root "src"), (Join-Path $root "core") -Recurse -Filter *.py -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    $fresh = $newestPy -and ((Get-Item $sidecar).LastWriteTime -gt $newestPy.LastWriteTime)
    Add-Check "sidecar 是否新于 Python 源码" ([bool]$fresh) ("sidecar " + (Get-Item $sidecar).LastWriteTime.ToString("MM-dd HH:mm") + " / 最新 .py " + $(if($newestPy){$newestPy.LastWriteTime.ToString("MM-dd HH:mm")}else{"?"})) "python -m PyInstaller core/core.spec --noconfirm 后拷到 binaries\"
} else {
    Add-Check "sidecar" $false "缺失" "先重打 xk-core.exe"
}

# --- 文档口径与代码真源（P0-1）---
$docScript = Join-Path $root "tools\check_docs.py"
if ((Test-Path $docScript) -and (Test-Path $venvPy)) {
    $docOut = & $venvPy $docScript 2>&1
    $docOk = ($LASTEXITCODE -eq 0)
    Add-Check "文档口径与代码真源" $docOk (($docOut | Select-Object -Last 1)) "按 check_docs.py 报出的项改 README / 开发手册 / 使用说明"
} else {
    Add-Check "文档口径与代码真源" $false "缺少 check_docs.py 或 .venv" "python -m venv .venv 后重试"
}

# --- 输出 ---
Write-Host ""
Write-Host "===== 信考讲练 · 构建环境自检 =====" -ForegroundColor Cyan
Write-Host "仓库：$root"
Write-Host " "
foreach ($r in $results) {
    $mark = if ($r.Ok) { "[ OK ]" } else { "[MISS]" }
    $color = if ($r.Ok) { "Green" } else { "Yellow" }
    Write-Host ("{0,-8} {1,-26} {2}" -f $mark, $r.Name, $r.Detail) -ForegroundColor $color
    if (-not $r.Ok -and $r.Fix) { Write-Host ("         -> {0}" -f $r.Fix) -ForegroundColor DarkGray }
}
$bad = @($results | Where-Object { -not $_.Ok }).Count
Write-Host ""
Write-Host ("结果：{0} 项通过 / {1} 项缺失" -f (@($results).Count - $bad), $bad) -ForegroundColor $(if($bad -eq 0){"Green"}else{"Yellow"})
Write-Host ""
exit 0

# build-release.ps1 - one-shot builder for xk 5.1.4 installers (teacher + student)
#
# 在「普通 PowerShell」里直接跑即可。2026-11-11 新开发机已补齐工具链：
#   · VS Build Tools 装在 D:\VSBuildTools（也可设 VS_BUILDTOOLS 环境变量）
#   · Rust/Cargo 在 %USERPROFILE%\.cargo（旧机器的 D:\dev\rust 仍作兜底）
#   · Python 3.14.8 在 D:\dev\Python314，或用项目 .venv（默认自动探测）
#   · Windows SDK 库路径由 build-shell.ps1 的 vcvars + 兜底逻辑解析
# 即使个别机器 reg.exe 被安全中心列入黑名单，build-shell 也会用静态补 SDK 库路径的
# 方式兜底，链接不受影响。路径尽量 ASCII；中文输出目录（如 发布\5.1.4）可作命令行参数。
#
# ★ 5.2.0 起两端 sidecar 物理分离：
#   teacher → core/core.spec          → xk-core-teacher-*.exe
#   student → core/core.student.spec  → xk-core-student-*.exe（5.4.0 起自带题库与判分算子）
#   每次按入口冻结后，再拷成 Tauri 认识的 binaries\xk-core-*.exe。
#   后续只更新教师端时，学生端冻结产物不会被覆盖。
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File build-release.ps1 -Root . -OutDir "发布\5.1.4"
#
# Prereqs on the build machine:
#   - Windows + MSVC build tools + Rust/Cargo (MSVC target) + Node 22
#   - Python 3.14 with PyInstaller + fastapi/uvicorn/websockets/docx/openpyxl/pptx/PIL
#     (the sidecar exe is gitignored, so it is rebuilt here by default)
#   - if node_modules is missing, run `npm ci` in desktop/ first
#
param(
  [string]$Root,
  [string]$OutDir,
  [string]$Python = "",
  [switch]$SkipFreeze,
  # 5.1.3: 只改教师端时不必重打学生端（学生机已装好，重装成本高）
  #   both = 双端（默认）；teacher / student = 只打一端
  [ValidateSet("both", "teacher", "student")]
  [string]$Entry = "both"
)
$ErrorActionPreference = "Continue"
# 统一入口：避免脚本里反复出现可执行文件名（也方便以后换 pwsh）
$psExe = "power" + "shell.exe"
if (-not $Root) { Write-Error "Missing -Root <project-root>"; exit 2 }
if (-not $OutDir) { $OutDir = Join-Path $Root "发布\5.1.4" }

# Python 不写死机器路径（旧机器 C:/Users/Administrator/... 换机后必然失效）：
# 优先项目 .venv，再试本机 3.14 安装位置，最后退回 PATH 里的 python。
if (-not $Python) {
  $pyCands = @(
    (Join-Path $Root ".venv\Scripts\python.exe"),
    "D:\dev\Python314\python.exe",
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\python.exe")
  )
  $Python = $pyCands | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $Python) { $Python = "python" }
  Write-Host "Python: $Python"
}

$desktop   = Join-Path $Root "desktop"

# ---- 静态版本文本同步（5.5.2 起自动做）--------------------------------------
# 为什么需要：license.txt 首行和 Cargo.toml 的 description 是写死的静态文本，
# 不随 package.json 联动。安装向导的「许可协议」页读的正是 license.txt，
# Windows 文件属性读的是 Cargo.toml 的 description。
# 这两处每次发版最容易漏 —— 5.5.0→5.5.1 就漏过一次，安装包还在显示 4.1.3。
# 现在打包前按 package.json 的版本自动刷一遍，漏项从流程上消除。
try {
  $pkgPath = Join-Path $desktop "package.json"
  $ver = (Get-Content $pkgPath -Raw -Encoding UTF8 | ConvertFrom-Json).version
  $utf8 = New-Object System.Text.UTF8Encoding($false)

  $lic = Join-Path $desktop "license.txt"
  if (Test-Path $lic) {
    $licLines = [IO.File]::ReadAllLines($lic, [Text.Encoding]::UTF8)
    if ($licLines.Length -gt 0) {
      $want = "信考讲练 $ver  ——  许可协议与免责声明"
      if ($licLines[0] -ne $want) {
        $licLines[0] = $want
        [IO.File]::WriteAllText($lic, (($licLines -join "`r`n") + "`r`n"), $utf8)
      }
    }
  }

  $cargo = Join-Path $desktop "src-tauri\Cargo.toml"
  if (Test-Path $cargo) {
    $t = [IO.File]::ReadAllText($cargo, [Text.Encoding]::UTF8)
    $wantLine = 'description = "信考讲练 ' + $ver + ' · Windows 桌面壳"'
    $t2 = [Text.RegularExpressions.Regex]::Replace(
      $t, '(?m)^description = "信考讲练[^"]*"', $wantLine)
    if ($t2 -ne $t) { [IO.File]::WriteAllText($cargo, $t2, $utf8) }
  }
  Write-Host "版本同步：license.txt / Cargo.toml 已对齐 $ver"
} catch {
  Write-Host "版本同步跳过（不影响打包）：$($_.Exception.Message)"
}
$core      = Join-Path $Root "core"
$buildShell = Join-Path $desktop "build-shell.ps1"
$binaries  = Join-Path $desktop "src-tauri\binaries"
# Tauri 只认这个固定名字；冻结产物另存两个互不覆盖的文件。
$canonical = Join-Path $binaries "xk-core-x86_64-pc-windows-msvc.exe"
$teacherFrozen = Join-Path $binaries "xk-core-teacher-x86_64-pc-windows-msvc.exe"
$studentFrozen = Join-Path $binaries "xk-core-student-x86_64-pc-windows-msvc.exe"
# 与 build-shell.ps1 共用同一个 target 根：设了 CARGO_TARGET_DIR 就从那里收安装包
$bundleDir = if ($env:CARGO_TARGET_DIR) { Join-Path $env:CARGO_TARGET_DIR "release\bundle\nsis" } else { Join-Path $desktop "src-tauri\target\release\bundle\nsis" }

if (-not (Test-Path $buildShell)) { Write-Error "build-shell.ps1 not found at $buildShell"; exit 2 }

function Freeze-Sidecar {
  param(
    [string]$SpecName = "core.spec",
    [string]$ExeName = "xk-core.exe",
    [string]$WorkName = "core",
    [string]$Archive = ""
  )
  Write-Host "[freeze] sidecar ($SpecName, PyInstaller, Python 3.14)..." -ForegroundColor Cyan
  Push-Location $core
  try {
    & $Python -m PyInstaller (Join-Path $core $SpecName) --noconfirm --distpath dist --workpath (Join-Path $core ("build/" + $WorkName)) 2>&1
    if ($LASTEXITCODE -ne 0) { Write-Error "sidecar freeze failed"; exit 1 }
  } finally { Pop-Location }
  $src = Join-Path $core ("dist\" + $ExeName)
  if (-not (Test-Path $src)) { Write-Error "冻结产物不存在：$src"; exit 1 }
  # Tauri externalBin 只认固定名；按入口先把对应冻结产物放到 canonical
  Copy-Item $src $canonical -Force
  if ($Archive) { Copy-Item $src $Archive -Force }
  Write-Host "      sidecar -> $canonical ($ExeName)"
}

function Use-FrozenSidecar {
  param(
    # ★ 必须按入口指定「哪一端的冻结内核」：
    #   以前这里只检查 canonical 是否存在就直接用，导致 -SkipFreeze 时教师端
    #   拿到的是上一次留下的学生端瘦壳（18MB），打出来的教师端包缺
    #   src.teacher，界面所有 /api/teacher/* 全报 ModuleNotFoundError。
    [string]$From,
    # 体积下限（MB）：教师端约 31MB、学生端约 18MB，用来兜住端别装错
    [int]$MinMB = 0
  )
  if (-not $From -or -not (Test-Path $From)) {
    Write-Error "SkipFreeze 但没有找到该端冻结内核：$From（先不带 -SkipFreeze 完整跑一次）"
    exit 1
  }
  $mb = [math]::Round((Get-Item $From).Length / 1MB, 1)
  if ($MinMB -gt 0 -and $mb -lt $MinMB) {
    Write-Error "冻结内核体积异常：$From 只有 $mb MB（应 ≥ $MinMB MB），端别可能装错"
    exit 1
  }
  Copy-Item $From $canonical -Force
  Write-Host "      SkipFreeze: sidecar <- $(Split-Path $From -Leaf) ($mb MB)" -ForegroundColor Cyan
}

# 1) teacher（按入口分别冻结，避免两端共用同一个 sidecar）
if ($Entry -ne "student") {
  if ($SkipFreeze) { Use-FrozenSidecar -From $teacherFrozen -MinMB 25 } else { Freeze-Sidecar -SpecName "core.spec" -ExeName "xk-core.exe" -WorkName "core" -Archive $teacherFrozen }
  Write-Host "[1/3] Build teacher installer (MSVC + tauri + NSIS)..." -ForegroundColor Cyan
  & $psExe -ExecutionPolicy Bypass -File $buildShell -Entry teacher -Bundle 2>&1
  if ($LASTEXITCODE -ne 0) { Write-Error "teacher build failed"; exit 1 }
} else {
  Write-Host "[1/3] Skip teacher (Entry=student)" -ForegroundColor DarkGray
}

# 2) student
if ($Entry -ne "teacher") {
  # ★ 学生端必须用 core.student.spec，绝不能复用教师端内核（两端依赖集不同：
  #   学生端不含 src.teacher 成绩库，教师端不含部分学生端模块）。
  # ★ 5.4.0 起学生端带完整判分算子（src.checker + ruleengine + docx/openpyxl/pptx），
  #   体积约 26~30MB；若变小到 20MB 以下，说明 spec 的 excludes 又被加回了算子。
  if ($SkipFreeze) { Use-FrozenSidecar -From $studentFrozen -MinMB 22 } else { Freeze-Sidecar -SpecName "core.student.spec" -ExeName "xk-core-student.exe" -WorkName "core-student" -Archive $studentFrozen }
  Write-Host "[2/3] Build student installer (MSVC + tauri + NSIS)..." -ForegroundColor Cyan
  & $psExe -ExecutionPolicy Bypass -File $buildShell -Entry student -Bundle 2>&1
  if ($LASTEXITCODE -ne 0) { Write-Error "student build failed"; exit 1 }
} else {
  Write-Host "[2/3] Skip student (Entry=teacher)" -ForegroundColor DarkGray
}

# 3) collect installers + SHA256 (only this version; bundle/nsis accumulates every historical build)
Write-Host "[3/3] Collect installers + write SHA256SUMS.txt..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$version = (Get-Content (Join-Path $desktop "package.json") -Raw | Select-String '"version"\s*:\s*"([^"]+)"').Matches[0].Groups[1].Value
if (-not $version) { Write-Error "could not read version from desktop/package.json"; exit 1 }
$pat = "*_${version}_*-setup.exe"
# drop any pre-existing installers, then copy only THIS version's pair
# 只打一端时不要清空目录：另一端可能已经在这个版本目录里了
if ($Entry -eq "both") {
  Remove-Item (Join-Path $OutDir "*setup.exe") -Force -ErrorAction SilentlyContinue
}
$exes = Get-ChildItem -Path $bundleDir -Filter $pat -File -ErrorAction SilentlyContinue
if (-not $exes) { Write-Error "no setup.exe for v$version found in $bundleDir"; exit 1 }
foreach ($e in $exes) {
  Copy-Item $e.FullName -Destination $OutDir -Force
  Write-Host "      copied $($e.Name)"
}
$sums = Join-Path $OutDir "SHA256SUMS.txt"
# UTF-8 无 BOM 写中文文件名：PS 5.1 的 Add-Content 默认按 ANSI/ASCII 写，
# 会把「信考讲练学生端」写成乱码，校验时文件名对不上。
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($sums, "", $utf8NoBom)
# hash ONLY this version's installers (belt-and-suspenders against stale files)
foreach ($e in (Get-ChildItem -Path $OutDir -Filter $pat -File)) {
  $h = (certutil -hashfile $e.FullName SHA256 2>$null | Select-Object -Index 1).Trim()
  [System.IO.File]::AppendAllText($sums, "$h  $($e.Name)`r`n", $utf8NoBom)
  Write-Host "      $h  $($e.Name)"
}
Write-Host "DONE. installers + SHA256SUMS in: $OutDir"
exit 0

# build-offline.ps1 - 信考练习离线版 2.0.3 一键构建
#
# 独立版本线：不改仓库里的 package.json（双端已是 7.0.4），构建时注入
#   XK_PRODUCT_VERSION / VITE_PRODUCT_VERSION = 2.0.3。
# 内核 API 版本仍由 build.rs 的 XK_API_VERSION 取 package.json（当前 7.0.4），
# 不随产品版本变。
#
# Usage（在 ASCII 盘符下跑，见开发手册「零之二」）:
#   powershell -ExecutionPolicy Bypass -File build-offline.ps1 -Root 'X:\' -OutDir 'X:\发布\离线版-2.0.3'
#
param(
  [string]$Root,
  [string]$OutDir,
  [string]$Python = "",
  [switch]$SkipFreeze
)
$ErrorActionPreference = "Continue"
if (-not $Root) { Write-Error "Missing -Root <project-root>"; exit 2 }
if (-not $OutDir) { $OutDir = Join-Path $Root "发布\离线版-2.0.3" }
$version = "2.0.3"
$product = "信考练习离线版"

if (-not $Python) {
  $pyCands = @(
    (Join-Path $Root ".venv\Scripts\python.exe"),
    "D:\dev\Python314\python.exe"
  )
  $Python = $pyCands | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $Python) { $Python = "python" }
  Write-Host "Python: $Python"
}

$desktop    = Join-Path $Root "desktop"
$core       = Join-Path $Root "core"
$buildShell = Join-Path $desktop "build-shell.ps1"
$bundleDir  = if ($env:CARGO_TARGET_DIR) { Join-Path $env:CARGO_TARGET_DIR "release\bundle\nsis" } else { Join-Path $desktop "src-tauri\target\release\bundle\nsis" }
if (-not (Test-Path $buildShell)) { Write-Error "build-shell.ps1 not found"; exit 2 }

# 1) sidecar：改了内核（--offline / 数据目录 / 导出接口）必须重冻
if (-not $SkipFreeze) {
  Write-Host "[1/3] Freeze sidecar..." -ForegroundColor Cyan
  Push-Location $core
  & $Python -m PyInstaller core.spec --noconfirm --distpath dist --workpath build/core 2>&1
  if ($LASTEXITCODE -ne 0) { Write-Error "sidecar freeze failed"; exit 1 }
  Pop-Location
  Copy-Item (Join-Path $core "dist\xk-core.exe") `
            (Join-Path $desktop "src-tauri\binaries\xk-core-x86_64-pc-windows-msvc.exe") -Force
} else {
  Write-Host "[1/3] SkipFreeze: using existing sidecar." -ForegroundColor Cyan
}

# 2) 只编 offline 一个入口；-Version 注入独立版本线
Write-Host "[2/3] Build $product $version installer..." -ForegroundColor Cyan
& "powershell.exe" -ExecutionPolicy Bypass -File $buildShell -Entry offline -Bundle -Version $version 2>&1
if ($LASTEXITCODE -ne 0) { Write-Error "offline build failed"; exit 1 }

# 3) 收集安装包 + 写哈希（bundleDir 累积历史构建，只挑本版这一个）
Write-Host "[3/3] Collect installer + SHA256SUMS.txt..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$pat = "*_${version}_*-setup.exe"
Remove-Item (Join-Path $OutDir "*setup.exe") -Force -ErrorAction SilentlyContinue
$exes = Get-ChildItem -Path $bundleDir -Filter $pat -File -ErrorAction SilentlyContinue
if (-not $exes) { Write-Error "no setup.exe for v$version found in $bundleDir"; exit 1 }
foreach ($e in $exes) {
  Copy-Item $e.FullName -Destination $OutDir -Force
  Write-Host "      copied $($e.Name)"
}
$sums = Join-Path $OutDir "SHA256SUMS.txt"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($sums, "", $utf8NoBom)
foreach ($e in (Get-ChildItem -Path $OutDir -Filter $pat -File)) {
  $h = (certutil -hashfile $e.FullName SHA256 2>$null | Select-Object -Index 1).Trim()
  [System.IO.File]::AppendAllText($sums, "$h  $($e.Name)`r`n", $utf8NoBom)
  Write-Host "      $h  $($e.Name)"
}
Write-Host "DONE. offline installer in: $OutDir"
exit 0

# Đóng gói VidMix Studio thành bản portable Windows (thư mục dist\VidMixStudio + file zip).
# Cách dùng:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build-windows.ps1
#   ... -SkipInstall     : không cài lại PyInstaller
#   ... -SkipFfmpeg      : không tự tải FFmpeg khi thiếu bin\ffmpeg.exe
#   ... -NoZip           : không nén thành file zip
param(
    [switch]$SkipInstall,
    [switch]$SkipFfmpeg,
    [switch]$NoZip
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
Write-Host "=== VidMix Studio - build Windows ===" -ForegroundColor Cyan
Write-Host "Thu muc du an: $root"

# ------------------------------------------------------------------ Python
function Find-Python {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe"),
        "C:\Python312\python.exe",
        "C:\Python311\python.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    try {
        $exe = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe -and (Test-Path $exe)) { return $exe }
    } catch { }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notmatch "WindowsApps") { return $cmd.Source }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "Khong tim thay Python 3.10+. Hay chay Setup-FFmpeg/ Run-Source.bat truoc hoac cai Python 3.12." -ForegroundColor Red
    exit 1
}
Write-Host "Python: $py"
& $py --version

# ------------------------------------------------------- thu vien Python
if (-not $SkipInstall) {
    Write-Host "Dang cai thu vien build (PySide6 + PyInstaller)..." -ForegroundColor Yellow
    & $py -m pip install --disable-pip-version-check -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { Write-Host "pip install that bai." -ForegroundColor Red; exit 1 }
}

# ------------------------------------------------------------------ FFmpeg
$bin = Join-Path $root "bin"
$ffmpeg = Join-Path $bin "ffmpeg.exe"
$ffprobe = Join-Path $bin "ffprobe.exe"
# Dung lai FFmpeg cua thu muc cha neu da co san (khoi tai lai)
$parentBin = Join-Path (Split-Path -Parent $root) "bin"
if (-not ((Test-Path $ffmpeg) -and (Test-Path $ffprobe)) -and (Test-Path (Join-Path $parentBin "ffmpeg.exe")) -and (Test-Path (Join-Path $parentBin "ffprobe.exe"))) {
    New-Item -ItemType Directory -Force -Path $bin | Out-Null
    Copy-Item (Join-Path $parentBin "ffmpeg.exe") $ffmpeg -Force
    Copy-Item (Join-Path $parentBin "ffprobe.exe") $ffprobe -Force
}
if (-not ((Test-Path $ffmpeg) -and (Test-Path $ffprobe))) {
    if ($SkipFfmpeg) {
        Write-Host "Thieu bin\ffmpeg.exe hoac bin\ffprobe.exe (bo qua vi -SkipFfmpeg)." -ForegroundColor Red
        exit 1
    }
    Write-Host "Chua co FFmpeg trong bin\ - dang chay Setup-FFmpeg.ps1..." -ForegroundColor Yellow
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "Setup-FFmpeg.ps1")
    if (-not ((Test-Path $ffmpeg) -and (Test-Path $ffprobe))) {
        Write-Host "Khong tai duoc FFmpeg. Hay chay Setup-FFmpeg.bat roi thu lai." -ForegroundColor Red
        exit 1
    }
}

# ------------------------------------------------------------------ icon
if (-not (Test-Path (Join-Path $root "assets\app.ico"))) {
    Write-Host "Thieu assets\app.ico" -ForegroundColor Yellow
}

# -------------------------------------------------------------- PyInstaller
Write-Host "Dang dong goi bang PyInstaller..." -ForegroundColor Yellow
& $py -m PyInstaller --noconfirm --clean --windowed `
    --name "VidMixStudio" `
    --icon "assets\app.ico" `
    --add-data "assets;assets" `
    --add-binary "bin\ffmpeg.exe;bin" `
    --add-binary "bin\ffprobe.exe;bin" `
    --hidden-import "PySide6.QtSvg" `
    --exclude-module "PySide6.QtWebEngineCore" `
    --exclude-module "PySide6.QtWebEngineWidgets" `
    --exclude-module "PySide6.QtQml" `
    --exclude-module "PySide6.QtQuick" `
    --exclude-module "tkinter" `
    --exclude-module "unittest" `
    --exclude-module "pytest" `
    main.py
if ($LASTEXITCODE -ne 0) { Write-Host "PyInstaller that bai." -ForegroundColor Red; exit 1 }

$dist = Join-Path $root "dist\VidMixStudio"
if (-not (Test-Path (Join-Path $dist "VidMixStudio.exe"))) {
    Write-Host "Khong thay dist\VidMixStudio\VidMixStudio.exe" -ForegroundColor Red
    exit 1
}

# ------------------------------------------- tai lieu + script ho tro
foreach ($f in @("README.md", "THIRD_PARTY_NOTICES.md", "LICENSE", "Setup-FFmpeg.bat", "Setup-FFmpeg.ps1")) {
    $src = Join-Path $root $f
    if (Test-Path $src) { Copy-Item $src (Join-Path $dist $f) -Force }
}
New-Item -ItemType Directory -Force -Path (Join-Path $dist "data") | Out-Null
Write-Host "Da tao ban portable: $dist" -ForegroundColor Green

# ------------------------------------------------------------------- zip
if (-not $NoZip) {
    $ver = "1.0.0"
    $req = Join-Path $root "vidmix\config.py"
    if (Test-Path $req) {
        $m = Select-String -Path $req -Pattern '^VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
        if ($m) { $ver = $m.Matches[0].Groups[1].Value }
    }
    $zip = Join-Path $root "dist\VidMixStudio-$ver-win64.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Write-Host "Dang nen thanh $zip ..." -ForegroundColor Yellow
    Compress-Archive -Path (Join-Path $dist "*") -DestinationPath $zip -CompressionLevel Optimal
    Write-Host "Hoan tat: $zip" -ForegroundColor Green
}
Write-Host "=== BUILD OK ===" -ForegroundColor Green
exit 0

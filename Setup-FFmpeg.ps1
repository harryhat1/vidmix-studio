# Tải FFmpeg + FFprobe bản portable vào thư mục bin/ cạnh ứng dụng.
# Không cần quyền admin. Dùng: powershell -ExecutionPolicy Bypass -File Setup-FFmpeg.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$bin = Join-Path $root "bin"
New-Item -ItemType Directory -Force -Path $bin | Out-Null

if ((Test-Path (Join-Path $bin "ffmpeg.exe")) -and (Test-Path (Join-Path $bin "ffprobe.exe"))) {
    Write-Host "FFmpeg da co trong $bin" -ForegroundColor Green
    exit 0
}

$urls = @(
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
)
$tmp = Join-Path $env:TEMP ("ffmpeg_dl_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$zip = Join-Path $tmp "ffmpeg.zip"
$ok = $false
foreach ($url in $urls) {
    try {
        Write-Host "Dang tai FFmpeg tu $url ..."
        & curl.exe -L --fail --retry 2 -o $zip $url
        if ($LASTEXITCODE -eq 0 -and (Test-Path $zip)) { $ok = $true; break }
    } catch { }
}
if (-not $ok) {
    Write-Host "Khong tai duoc FFmpeg. Hay tai thu cong tai https://ffmpeg.org/download.html roi chep ffmpeg.exe, ffprobe.exe vao $bin" -ForegroundColor Red
    exit 1
}

Write-Host "Dang giai nen..."
Expand-Archive -Path $zip -DestinationPath $tmp -Force
$ff = Get-ChildItem -Path $tmp -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
$fp = Get-ChildItem -Path $tmp -Recurse -Filter "ffprobe.exe" | Select-Object -First 1
if (-not $ff -or -not $fp) {
    Write-Host "Khong tim thay ffmpeg.exe/ffprobe.exe trong goi da tai." -ForegroundColor Red
    exit 1
}
Copy-Item $ff.FullName (Join-Path $bin "ffmpeg.exe") -Force
Copy-Item $fp.FullName (Join-Path $bin "ffprobe.exe") -Force
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "Da cai FFmpeg vao $bin" -ForegroundColor Green
& (Join-Path $bin "ffmpeg.exe") -version | Select-Object -First 1

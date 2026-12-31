@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
title VidMix Studio - Chay tu ma nguon

rem ============================================================
rem  Tim Python 3.10+ (uu tien ban cai user trong LOCALAPPDATA)
rem ============================================================
set "PY="
call :try_python "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY call :try_python "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY call :try_python "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY call :try_python "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not defined PY call :try_python "%ProgramFiles%\Python312\python.exe"
if not defined PY call :try_python "%ProgramFiles%\Python311\python.exe"
if not defined PY (
    for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do call :try_python "%%P"
)
if not defined PY (
    for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do call :try_python "%%P"
)
if not defined PY (
    for /f "delims=" %%P in ('where python 2^>nul') do call :try_python "%%P"
)

if not defined PY (
    echo Chua tim thay Python 3.10 tro len.
    where winget >nul 2>nul
    if not errorlevel 1 (
        echo Dang cai Python 3.12 bang winget ^(khong can quyen admin^)...
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        call :try_python "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    )
)
if not defined PY (
    echo.
    echo KHONG TIM THAY PYTHON.
    echo Hay cai Python 3.12 tai: https://www.python.org/downloads/windows/
    echo Nho tich chon "Add python.exe to PATH" khi cai, sau do chay lai Run-Source.bat.
    echo Hoac chay lenh:  winget install -e --id Python.Python.3.12 --scope user
    pause
    exit /b 1
)
echo Dung Python: "%PY%"
"%PY%" --version

rem ============================================================
rem  Cai thu vien Python neu con thieu (PySide6)
rem ============================================================
"%PY%" -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo Dang cai PySide6 ^(lan dau can Internet^)...
    "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Khong cai duoc PySide6. Hay thu chay lenh sau roi mo lai:
        echo   "%PY%" -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

rem ============================================================
rem  Kiem tra FFmpeg trong bin\ (tu dong cai neu thieu)
rem ============================================================
if not exist "bin\ffmpeg.exe" if exist "..\bin\ffmpeg.exe" (
    if not exist "bin" mkdir "bin"
    copy /y "..\bin\ffmpeg.exe" "bin\" >nul
    copy /y "..\bin\ffprobe.exe" "bin\" >nul
)
if not exist "bin\ffmpeg.exe" (
    echo Chua co FFmpeg trong thu muc bin\.
    set /p "ANS=Cai FFmpeg tu dong bay gio? [Y/n] "
    if /i not "!ANS!"=="n" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup-FFmpeg.ps1"
)
if not exist "bin\ffmpeg.exe" (
    echo.
    echo CANH BAO: chua co bin\ffmpeg.exe - ung dung van mo duoc nhung khong the xuat video.
    echo Chay Setup-FFmpeg.bat de cai FFmpeg, hoac chep ffmpeg.exe + ffprobe.exe vao bin\.
    pause
)

rem ============================================================
rem  Chay ung dung
rem ============================================================
echo Dang mo VidMix Studio...
"%PY%" main.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
    echo.
    echo Ung dung thoat voi ma loi %RC%.
    pause
)
exit /b %RC%

:try_python
if defined PY goto :eof
if "%~1"=="" goto :eof
if not exist "%~1" goto :eof
"%~1" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto :eof
set "PY=%~1"
goto :eof

@echo off
chcp 65001 >nul
cd /d "%~dp0"
title VidMix Studio - Dong goi ban Windows
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build-windows.ps1" %*
echo.
pause

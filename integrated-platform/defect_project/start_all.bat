@echo off
rem One-click startup for Vision + Agent system
rem This file is ASCII-only on purpose (cmd encoding safety)
title Vision + Agent One-Click Start

echo ========================================
echo  Vision + Agent One-Click Start
echo ========================================
echo.
echo Starting services, please wait 1-3 minutes...
echo (Python deps check -^> Bridge -^> Console -^> WSL Agent -^> open browser)
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_all.ps1"

echo.
echo Done. If the console page did not open, visit: http://127.0.0.1:8080
echo You can close this window now (services keep running in background).
pause

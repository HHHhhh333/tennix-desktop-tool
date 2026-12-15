@echo off
chcp 65001 >nul
title TENNIX AutoTest - Stop
cd /d "%~dp0"

echo  Stopping TENNIX AutoTest service on port 8768 ...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8768" ^| findstr "LISTENING"') do (
  taskkill /PID %%a /F >nul 2>&1 && echo  [OK] Stopped PID %%a
)
echo  Done.
timeout /t 3 /nobreak >nul
exit /b 0

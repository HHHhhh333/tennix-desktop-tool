@echo off
chcp 65001 >nul
title TENNIX AutoTest - Launcher
cd /d "%~dp0"

echo.
echo  ============================================================
echo    TENNIX Automation Platform  /  Launcher
echo  ============================================================
echo.

REM ---------- 1. Locate a Python interpreter that has cv2 + numpy ----------
set "PY="
if exist "C:\Users\Enhanced\AppData\Local\Programs\Python\Python312\python.exe" (
  "C:\Users\Enhanced\AppData\Local\Programs\Python\Python312\python.exe" -c "import cv2,numpy" >nul 2>&1 && set "PY=C:\Users\Enhanced\AppData\Local\Programs\Python\Python312\python.exe"
)
if not defined PY (
  python -c "import cv2,numpy" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo  [ERROR] No Python with OpenCV found.
  echo  Install Python 3.10+ then:  pip install opencv-python-headless numpy
  echo.
  pause
  exit /b 1
)
echo  [OK] Python : %PY%

REM ---------- 2. Make sure adb is reachable ----------
where adb >nul 2>&1
if errorlevel 1 (
  if exist "C:\Users\Enhanced\platform-tools\adb.exe" (
    set "PATH=C:\Users\Enhanced\platform-tools;%PATH%"
    echo  [OK] adb   : path added
  ) else (
    echo  [WARN] adb not found. USB automation needs adb on PATH.
  )
) else (
  echo  [OK] adb   : found
)

REM ---------- 3. Check port 8768 ----------
netstat -ano | findstr ":8768" | findstr "LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo  [INFO] Service already running on port 8768.
  echo  [INFO] Opening browser...
  start "" "http://127.0.0.1:8768/"
  timeout /t 3 /nobreak >nul
  exit /b 0
)

REM ---------- 4. Start the service in a minimized window ----------
echo  [OK] Starting service on port 8768 ...
start "TENNIX AutoTest Service" /min %PY% -u server.py

REM ---------- 5. Wait then open browser ----------
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:8768/"
echo  [OK] Browser opened: http://127.0.0.1:8768/
echo.
echo  ------------------------------------------------------------
echo   To STOP: run the "stop tool" .bat in this folder,
echo   or close the "TENNIX AutoTest Service" taskbar window.
echo  ------------------------------------------------------------
timeout /t 6 /nobreak >nul
exit /b 0

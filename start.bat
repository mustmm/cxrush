@echo off
chcp 65001 >nul
title cxrush 控制台
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else if exist "runtime\python.exe" (
    set "PY=runtime\python.exe"
) else (
    echo   还没安装，先双击 install.bat 跑一次。
    pause
    exit /b 1
)

set "PYTHONPATH=%~dp0"
if not defined CXRUSH_HOME set "CXRUSH_HOME=%~dp0.state"

echo   正在启动，浏览器会自动打开 http://127.0.0.1:8899
echo   关闭这个黑窗口 = 结束程序
echo.
"%PY%" -m cxrush.cli gui --port 8899
pause

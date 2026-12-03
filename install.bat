@echo off
chcp 65001 >nul
title cxrush 安装
echo.
echo   cxrush 一键安装
echo   这一步会准备好 Python 环境和依赖，只需要跑一次。
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
echo.
echo   安装结束。以后双击 start.bat 就能用。
pause

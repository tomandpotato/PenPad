@echo off
chcp 65001 >nul
echo.
echo   重启 PenPad（只关旧的 PenPad，不动别的程序）
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restart_penpad.ps1"
echo.
echo   服务已退出。按任意键关闭窗口。
pause >nul

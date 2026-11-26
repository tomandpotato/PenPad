@echo off
chcp 65001 >nul
set BASE=%~dp0

echo [1/3] 停掉当前 PenPad（窗口 + 服务 + ffmpeg）...
taskkill /IM PenPad.exe /F >nul 2>&1
taskkill /IM ffmpeg.exe /F >nul 2>&1
timeout /t 3 /nobreak >nul

echo [2/3] 启动出货包：%BASE%dist\PenPad\PenPad.exe
start "" "%BASE%dist\PenPad\PenPad.exe"
timeout /t 3 /nobreak >nul

echo [3/3] 完成。
echo.
echo ==========================================================
echo  出货包只有一个：dist\PenPad\PenPad.exe
echo  日志：%BASE%dist\PenPad\penpad-server.log
echo  里面应有 -tune ull / -surfaces 1 / -flush_packets 1 / -avioflags direct
echo ==========================================================
pause

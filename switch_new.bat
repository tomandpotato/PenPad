@echo off
chcp 65001 >nul
set BASE=H:\编程区\tablet-pad

echo [1/3] 停掉旧的 PenPad（窗口 + 服务 + ffmpeg）...
taskkill /IM PenPad.exe /F >nul 2>&1
taskkill /IM ffmpeg.exe /F >nul 2>&1
timeout /t 3 /nobreak >nul

echo [2/3] 启动修复版：%BASE%\dist_new\PenPad\PenPad.exe
start "" "%BASE%\dist_new\PenPad\PenPad.exe"
timeout /t 3 /nobreak >nul

echo [3/3] 完成。
echo.
echo ==========================================================
echo  在新窗口里点「开始串流」。
echo  然后看日志里有没有这一行：
echo.
echo      %BASE%\dist_new\PenPad\penpad-server.log
echo.
echo      [cfg] 队列上限 3 帧 · 读帧 read1 · 编码器 ffmpeg.exe
echo.
echo  有这一行 = 新版生效；没有 = 还在跑旧的。
echo ==========================================================
pause

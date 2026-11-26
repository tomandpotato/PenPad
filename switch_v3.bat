@echo off
chcp 65001 >nul
set BASE=H:\编程区\tablet-pad

echo [1/3] 停掉当前 PenPad（窗口 + 服务 + ffmpeg）...
taskkill /IM PenPad.exe /F >nul 2>&1
taskkill /IM ffmpeg.exe /F >nul 2>&1
timeout /t 3 /nobreak >nul

echo [2/3] 启动新包：%BASE%\dist_v3\PenPad\PenPad.exe
start "" "%BASE%\dist_v3\PenPad\PenPad.exe"
timeout /t 3 /nobreak >nul

echo [3/3] 完成。
echo.
echo ==========================================================
echo  在新窗口里点「开始串流」。
echo  然后确认日志 %BASE%\dist_v3\PenPad\penpad-server.log 里：
echo.
echo    [ffmpeg] ... -rc cbr_ld_hq ... -flush_packets 1 -avioflags direct ...
echo.
echo  有这两个参数 = 新版生效。
echo ==========================================================
pause

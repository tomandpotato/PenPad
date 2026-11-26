@echo off
chcp 65001 >nul
title PenPad flags 穷举测试

net session >nul 2>&1
if %errorLevel% neq 0 (
    echo 需要管理员权限，正在提权...
    powershell -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"

set PY="C:\Users\wo tm call110\AppData\Local\Programs\Python\Python311\python.exe"
if not exist %PY% set PY=python

echo ============================================
echo   正在跑 flags 穷举，输出会同时存进 flagtest.log
echo ============================================
echo.

%PY% flagtest.py > flagtest.log 2>&1
set RC=%ERRORLEVEL%

type flagtest.log

echo.
echo ============================================
echo   退出码: %RC%
echo   如果上面是空的，说明 python 起不来
echo ============================================
pause

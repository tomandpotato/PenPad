@echo off
rem Secondary-screen mode. Same path as the logon autostart:
rem   start_silent.vbs -> run_penpad_hidden.ps1 -> pythonw penpad_h264.py
rem No administrator rights and no UAC prompt (verified 2026-11-17 22:00).
rem
rem NOTE: keep this file pure ASCII. cmd.exe reads .bat bytes with the
rem console code page; UTF-8 Chinese in a .bat turns into garbage commands.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_penpad_hidden.ps1"
echo.
echo   PenPad (secondary screen) restarted.  Log: %~dp0penpad.log
echo.
timeout /t 4 >nul

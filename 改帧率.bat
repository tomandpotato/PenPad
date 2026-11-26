@echo off
chcp 65001 >nul
rem ============================================================
rem  Change PenPad frame rate: edit penpad.ini, then restart.
rem
rem  Keep this file PURE ASCII. cmd.exe decodes .bat bytes with
rem  the console code page, so Chinese comments here turn into
rem  garbage commands.
rem ============================================================
echo.
echo   Edit the "fps" value in the window that just opened.
echo   Save (Ctrl+S) and close Notepad when done.
echo.
start /wait notepad "%~dp0penpad.ini"
echo.
echo   Press any key to restart PenPad with the new settings...
pause >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_penpad_hidden.ps1"
echo.
timeout /t 3 >nul

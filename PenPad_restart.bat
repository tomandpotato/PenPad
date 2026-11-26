@echo off
rem Restart PenPad: kill the old instance, then start a fresh one
rem through the exact same path the logon autostart uses.
rem No administrator rights, no UAC prompt.
rem
rem NOTE: keep this file pure ASCII. cmd.exe decodes .bat bytes with the
rem console code page, so UTF-8 Chinese comments turn into garbage commands.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_penpad_hidden.ps1"
echo.
echo   PenPad restarted.  Log: %~dp0penpad.log
echo.
timeout /t 4 >nul

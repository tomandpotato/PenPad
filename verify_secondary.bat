@echo off
rem 副屏验收：双击就跑。控制台会停在结果上，别急着关。
cd /d "%~dp0"
set PY=%~dp0.build-venv\Scripts\python.exe
if not exist "%PY%" set PY=python
echo === 画面：平板上是副桌面还是主屏的复制？ ===
"%PY%" verify_secondary.py --picture
echo.
echo === 笔：9 个点落在哪、误差多少？ ===
echo    （会顶掉平板的连接，测完 App 里重新连一次）
"%PY%" verify_secondary.py
echo.
pause

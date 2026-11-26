# PenPad launcher.
# Restarts ONLY the PenPad python process -- never kills other python.exe
# (the DSH memory service runs on python too, and a blanket taskkill
#  /im python.exe would take it down).
$ErrorActionPreference = 'SilentlyContinue'
$here = $PSScriptRoot

Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*penpad_h264.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

Start-Sleep -Milliseconds 700

Set-Location $here
python penpad_h264.py 2>&1 | Tee-Object -FilePath (Join-Path $here 'run.log')

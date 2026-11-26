# PenPad 一键启动
# 用法：右键「使用 PowerShell 运行」，或在终端里 pwsh -File .\start.ps1
# 前提：平板已开 USB 调试并插好数据线（adb devices 能看到）

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

# --- 找 adb ---
$adb = $null
foreach ($c in @('G:\adb\adb.exe', (Join-Path $here 'adb.exe'))) {
    if (Test-Path $c) { $adb = $c; break }
}
if (-not $adb) {
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) { $adb = $cmd.Source }
}
if (-not $adb) {
    Write-Host '找不到 adb。装个 platform-tools，或把 adb.exe 放到本目录。' -ForegroundColor Red
    exit 1
}

Write-Host "[1/5] adb: $adb" -ForegroundColor Cyan
& $adb start-server 2>$null | Out-Null

$dev = (& $adb devices) -split "`r?`n" | Where-Object { $_ -match '\s+device\s*$' }
if (-not $dev) {
    Write-Host '没看到已授权的设备。检查：USB 调试开了没 / 平板上点了允许没 / 线是不是数据线。' -ForegroundColor Red
    exit 1
}
Write-Host "     设备: $($dev.Trim())" -ForegroundColor DarkGray

Write-Host '[2/5] 唤醒平板' -ForegroundColor Cyan
& $adb shell input keyevent KEYCODE_WAKEUP 2>$null | Out-Null
& $adb shell wm dismiss-keyguard 2>$null | Out-Null

Write-Host '[3/5] 建立 USB 反向隧道 8765 / 8766' -ForegroundColor Cyan
& $adb reverse tcp:8765 tcp:8765 | Out-Null
& $adb reverse tcp:8766 tcp:8766 | Out-Null

Write-Host '[4/5] 启动 PenPad 服务（新窗口，关掉它就停）' -ForegroundColor Cyan
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { Write-Host '找不到 python。' -ForegroundColor Red; exit 1 }
Start-Process -FilePath $py -ArgumentList 'server.py' -WorkingDirectory $here

Write-Host '     等它把虚拟笔设备建起来…' -ForegroundColor DarkGray
Start-Sleep -Seconds 3

Write-Host '[5/5] 在平板上打开页面' -ForegroundColor Cyan
$u = 'http://localhost:8765/?t=' + [int](Get-Date -UFormat %s)
& $adb shell am start -a android.intent.action.VIEW -d $u | Out-Null

Write-Host ''
Write-Host '完成。平板上的画面就是你的 PC 桌面，用笔直接画。' -ForegroundColor Green
Write-Host '注意：' -ForegroundColor Yellow
Write-Host '  - 目标软件必须在前台，笔是注入到当前前台窗口的'
Write-Host '  - 画图（mspaint）不认压感，要试粗细请用 Krita / CSP / PS 这类'
Write-Host '  - 关掉那个黑色服务窗口 = 停用；虚拟笔设备会一起销毁'

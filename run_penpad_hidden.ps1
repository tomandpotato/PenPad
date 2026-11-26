# PenPad 后台启动器：没有窗口，日志由程序自己写进 penpad.log。
#
# 谁调它：
#   - start_silent.vbs（开机自启，注册在 HKCU\...\Run 里）
#   - 手动跑一下也能用
#
# 为什么不用管理员：2026-11-17 21:57 实测，普通 Medium 完整性级别下
# CreateSyntheticPointerDevice 和 ChangeDisplaySettingsEx 都正常。
# 之前那句「必须管理员，否则 err=5」是 DSH 受限沙箱的锅，不是这台机器。
#
# 为什么不用 .build-venv 里的 python：同一份脚本、同一个外壳里实测，
# venv 的 python.exe / pythonw.exe 建合成笔和改显示设置都返回 5
# （Access Denied），换成系统装的 Python311 就全 OK——venvlauncher 那层
# 把桌面权限丢了。所以这里显式用系统的 pythonw。
$ErrorActionPreference = 'SilentlyContinue'
$here = $PSScriptRoot

# 清掉上一次没退干净的实例：两个实例抢 8767 谁接连接就是掷骰子
& (Join-Path $here 'kill_penpad.ps1') | Out-Null

$py = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\pythonw.exe'
if (-not (Test-Path $py)) {
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmd) { $py = $cmd.Source } else { $py = 'pythonw' }
}

Set-Location $here
Start-Process -FilePath $py -WorkingDirectory $here -WindowStyle Hidden -ArgumentList @(
    'penpad_h264.py',
    '--display', 'virtual',
    '--set-mode', '1920x1200@100',
    '--arrange', 'right'
)

Write-Host ""
Write-Host "  PenPad 已启动（无窗口，后台常驻）"
Write-Host "  日志：$here\penpad.log"
Write-Host "  开机自启已注册：HKCU\...\Run\PenPad"
Write-Host ""

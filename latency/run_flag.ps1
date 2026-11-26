# 全屏打开延迟闪带页（主机侧）
# 用法：右键 → 用 PowerShell 运行；或者 .\run_flag.ps1
$page = Join-Path $PSScriptRoot 'flag_page.html'
if (-not (Test-Path $page)) { Write-Error "找不到 $page"; exit 1 }
$uri = 'file:///' + ($page -replace '\\', '/')

$candidates = @(
    "$env:ProgramFiles(x86)\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "$env:ProgramFiles(x86)\Google\Chrome\Application\chrome.exe"
)
$browser = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($browser) {
    Start-Process $browser "--start-fullscreen", "--new-window", $uri
    Write-Host "已用 $browser 全屏打开。点一下页面 / 按空格 → 顶部闪一条色带。"
} else {
    Start-Process $uri
    Write-Host "没找到 Edge/Chrome，用默认浏览器打开了，请手动按 F11 全屏。"
}

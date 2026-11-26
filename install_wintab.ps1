# 给画图软件装「Wintab 专用通道」
#
# 做的事：把 wintab32.dll + psm.json 放到画图软件的 exe 旁边。
# 软件下次启动就会加载它，以为插了一块数位板 —— 压力就通了。
#
#   .\install_wintab.ps1 -App "画图软件目录"
#   .\install_wintab.ps1 -App "画图软件目录" -Uninstall
#
# 这不是驱动：不装内核、不要签名、不重启。删掉文件就干净了。

param(
    [Parameter(Mandatory = $true)][string]$App,
    [switch]$Uninstall,
    [int]$Width = 0,
    [int]$Height = 0
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$src = Join-Path $root "wintab"
$dll = Join-Path $src "wintab32.dll"
$json = Join-Path $src "psm.json"

if (Test-Path $App -PathType Leaf) {
    $App = (Get-Item $App).Directory.FullName
}
if (-not (Test-Path $App)) {
    Write-Host "目录不存在：$App" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $dll)) {
    Write-Host "缺少 $dll" -ForegroundColor Red
    exit 1
}

Write-Host "目标目录：$App"

$dstDll = Join-Path $App "wintab32.dll"
$dstJson = Join-Path $App "psm.json"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$running = Get-Process -ErrorAction SilentlyContinue |
           Where-Object { $_.Path -and $_.Path.StartsWith($App) }

if ($Uninstall) {
    if ($running) {
        Write-Host "画图软件还开着，先关掉再卸载。" -ForegroundColor Yellow
        exit 1
    }
    foreach ($f in @($dstDll, $dstJson)) {
        if (Test-Path $f) { Remove-Item $f -Force; Write-Host "删除 $f" }
    }
    $bak = Get-ChildItem $App -Filter "wintab32.dll.bak-*" -ErrorAction SilentlyContinue |
           Sort-Object Name -Descending | Select-Object -First 1
    if ($bak) {
        Copy-Item $bak.FullName $dstDll -Force
        Write-Host "已还原原来的 wintab32.dll（$($bak.Name)）"
    }
    exit 0
}

if ($running) {
    Write-Host "画图软件现在开着 —— 装完要完全退出再重开，它不会热加载。" -ForegroundColor Yellow
}

if ((Test-Path $dstDll) -and -not (Get-ChildItem $App -Filter "wintab32.dll.bak-*" -ErrorAction SilentlyContinue)) {
    Copy-Item $dstDll "$dstDll.bak-$stamp"
    Write-Host "备份原 wintab32.dll -> wintab32.dll.bak-$stamp"
}

# 按这台机器的屏幕生成 psm.json：
# 设备坐标 = 屏幕像素 × 1000，sys_ext 是真实像素。
# 两边（这个文件和画图软件目录里的那份）必须是同一个范围，
# psm_bridge.py 也读这份。
if ($Width -le 0 -or $Height -le 0) {
    Add-Type -AssemblyName System.Windows.Forms
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $Width = $b.Width
    $Height = $b.Height
}
$cfg = Get-Content $json -Raw -Encoding UTF8 | ConvertFrom-Json
$dx = $Width * 1000
$dy = $Height * 1000
$cfg.preset.in_ext_x = $dx
$cfg.preset.in_ext_y = $dy
$cfg.preset.out_ext_x = $dx
$cfg.preset.out_ext_y = $dy
$cfg.preset.sys_ext_x = $Width
$cfg.preset.sys_ext_y = $Height
$cfg.preset.device_x.max = $dx
$cfg.preset.device_y.max = $dy
$text = $cfg | ConvertTo-Json -Depth 10
[System.IO.File]::WriteAllText($json, $text, (New-Object System.Text.UTF8Encoding $false))

try {
    Copy-Item $dll $dstDll -Force
    Copy-Item $json $dstJson -Force
} catch {
    Write-Host "写文件失败：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "目录在 Program Files 下面的话，用「管理员身份」开 PowerShell 再跑一次。" -ForegroundColor Yellow
    exit 1
}
# 打包版（PenPad.exe）的通道读的是 _internal\wintab\psm.json，一起更新
$internalCfg = Join-Path $App "_internal\wintab\psm.json"
if (Test-Path $internalCfg) {
    [System.IO.File]::WriteAllText($internalCfg, $text, (New-Object System.Text.UTF8Encoding $false))
}
Write-Host "已安装："
Write-Host "  $dstDll"
Write-Host ("  " + $dstJson + "  " + $Width + "x" + $Height)
Write-Host ""
Write-Host "下一步：" -ForegroundColor Cyan
Write-Host "  1. 完全退出画图软件，重开"
Write-Host "  2. 跑 python server.py，平板上画"
Write-Host "  3. 画图软件的 数位板设置 选 Wintab（不是 Windows Ink）"
Write-Host "  4. 想先验证通道：python wintab_probe.py"

<#
  PenPad 副屏：一次性安装「虚拟显示器驱动」

  为什么要装：
    Windows 桌面要「扩展」到平板上，系统里就必须先有一块显示器。
    平板本身不是显示器（它跑的是我们的 App），所以得先插一块「虚拟屏」——
    IddCx（Indirect Display Driver）就是微软为这个场景造的东西。

  为什么用它：
    Virtual Display Driver（VirtualDrivers/Virtual-Display-Driver）是
    IddCx 的开源实现，驱动签名由 SignPath Foundation 免费提供，
    装它**不需要开测试模式、不需要关 Secure Boot、不用自己买 EV 证书**。
    （只有自己从头做驱动，才会卡在那张 $300~500/年 的证书上。）

  用法：
    右键「使用 PowerShell 运行」，或者：
      pwsh -ExecutionPolicy Bypass -File .\install_vdd.ps1
#>

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Write-Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Write-Ok($t)   { Write-Host "  $t" -ForegroundColor Green }
function Write-Warn($t) { Write-Host "  $t" -ForegroundColor Yellow }
function Write-Dim($t)  { Write-Host "  $t" -ForegroundColor DarkGray }

# ---------- 提权 ----------
$admin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Warn '装驱动要管理员权限，正在弹 UAC…'
    Start-Process -FilePath 'pwsh' -Verb RunAs -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath)
    exit
}

# ---------- 1. 已经装过了吗 ----------
Write-Step '检查现有显示器'
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
$hasVirtual = $false
if ($py) {
    try {
        $out = (& $py (Join-Path $here 'displays.py') 2>&1 | Out-String)
        Write-Dim ($out.Trim())
        if ($out -match '虚拟屏') { $hasVirtual = $true }
    } catch {
        Write-Warn "displays.py 跑不起来：$_"
    }
} else {
    Write-Warn '没找到 python，跳过显示器检查（不影响安装）'
}
if ($hasVirtual) {
    Write-Ok '已经有虚拟屏了，不用再装。'
    Write-Dim '回到 PenPad 主界面，点「副屏：关」变成「副屏：开」就行。'
    Read-Host '按回车退出'
    exit 0
}

# ---------- 2. 装 ----------
Write-Step '安装 Virtual Display Driver'
$winget = (Get-Command winget -ErrorAction SilentlyContinue).Source
$installed = $false
if ($winget) {
    Write-Dim 'winget install --id=VirtualDrivers.Virtual-Display-Driver -e'
    & $winget install --id=VirtualDrivers.Virtual-Display-Driver -e --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -eq 0) {
        Write-Ok 'winget 装完了。'
        $installed = $true
    } else {
        Write-Warn "winget 返回 $LASTEXITCODE，走手动下载。"
    }
}

if (-not $installed) {
    $dst = Join-Path $here 'vdd-setup'
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    $zip = Join-Path $dst 'VDD.Control.zip'
    $api = 'https://api.github.com/repos/VirtualDrivers/Virtual-Display-Driver/releases/latest'
    Write-Dim "查最新版本：$api"
    $rel = Invoke-RestMethod -Uri $api -Headers @{ 'User-Agent' = 'PenPad' }
    $asset = $rel.assets | Where-Object { $_.name -like 'VDD.Control*.zip' } | Select-Object -First 1
    if (-not $asset) { throw 'release 里没找到 VDD.Control 包' }
    Write-Dim ("下载 " + $asset.name + "（" + [math]::Round($asset.size/1MB) + " MB）…")
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip
    Write-Dim '解压…'
    Expand-Archive -Path $zip -DestinationPath $dst -Force
    Remove-Item $zip -Force
    $exe = Get-ChildItem $dst -Recurse -Include '*.exe' -File | Where-Object { $_.Name -match 'VDD|Virtual|Control' } | Select-Object -First 1
    if ($exe) {
        Write-Ok ("下载好了：" + $exe.FullName)
        Write-Warn '在它的界面里点「Install」，装完重启一次。'
        Start-Process $exe.FullName
    } else {
        Write-Warn ("包已解压到 " + $dst + "，里面没找到明显的安装程序，手动点一下。")
    }
}

# ---------- 3. 收尾 ----------
Write-Step '接下来'
Write-Host @'
  1. 重启一次 Windows（驱动第一次加载要重启）
  2. 打开 PenPad，状态栏「显示」应该多出「虚拟屏 2560x1600」之类
  3. 点「副屏：关」变成「副屏：开」，再点「启动」
  4. 平板上把要画的窗口拖到「屏幕 2」，笔就落在那上面

  建议虚拟屏尺寸：1920x1200@100（最稳）
                  2560x1600@60 （更清晰，解码压力大）
  改法：VDD Control 里改，或者 Windows 设置 → 系统 → 显示 → 高级显示。
'@ -ForegroundColor Gray
Read-Host '按回车退出'

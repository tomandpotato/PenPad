# PenPad 首次设置引导
#
# 装完之后跑一次，把「能不能用」一次性判清楚：
#   1. 平板 App 在不在（安装目录 \android\PenPad.apk）
#   2. 虚拟显示器驱动（副屏模式才需要）
#   3. 防火墙规则（WiFi 连接才需要）
#   4. adb（有的话可以一键把 APK 装到平板）
#   5. 显卡硬解
#
# 这份脚本只读不写，除了「按 a 装 APK」那一步会调 adb install。
# 没有管理员权限也能跑。
#
# 用法：
#   .\first-run.ps1            跑完停在「按回车退出」
#   .\first-run.ps1 -NoPause   跑完直接退出（自动化 / 安装包静默用）

param([switch]$NoPause)

$ErrorActionPreference = 'SilentlyContinue'
$here = $PSScriptRoot
$ok = 0; $warnN = 0; $bad = 0

function Head($t) {
    Write-Host ''
    Write-Host "== $t" -ForegroundColor Cyan
}
function Ok($t)   { Write-Host "  [OK]   $t" -ForegroundColor Green;  $script:ok++ }
function Warn($t) { Write-Host "  [注意] $t" -ForegroundColor Yellow; $script:warnN++ }
function Bad($t)  { Write-Host "  [缺失] $t" -ForegroundColor Red;    $script:bad++ }
function Dim($t)  { Write-Host "         $t" -ForegroundColor DarkGray }

Write-Host ''
Write-Host '  PenPad 首次设置引导' -ForegroundColor White
Write-Host '  ----------------------' -ForegroundColor DarkGray

# ---------- 1. 平板 App ----------
Head '平板 App'
$apk = Join-Path $here 'android\PenPad.apk'
if (Test-Path $apk) {
    Ok ("APK 在：" + $apk)
    Dim '平板要装的就是这个文件（不是电脑上这个 .exe）。'
} else {
    Bad '安装目录里没有 android\PenPad.apk，重新装一次安装包。'
}

# ---------- 2. 虚拟显示器（副屏） ----------
Head '副屏（可选）'
$vdd = Get-CimInstance Win32_VideoController |
       Where-Object { $_.Name -match 'Virtual Display|IddSample|VDD|Virtual Monitor' }
if ($vdd) {
    Ok ("找到虚拟显示器：" + ($vdd | Select-Object -First 1).Name)
} else {
    Warn '没找到虚拟显示器驱动 —— 主屏串流不受影响，副屏模式用不了。'
    Dim '装法：winget install --id=VirtualDrivers.Virtual-Display-Driver -e'
    Dim '或者用安装目录里的 install_vdd.ps1（如果带了的话）。'
}

# ---------- 3. 防火墙 ----------
Head '防火墙'
$rule = & netsh advfirewall firewall show rule name="PenPad Stream TCP 8767" 2>&1 | Out-String
if ($rule -match '8767') {
    Ok '8767 / 8768 / 8769 已放行'
} else {
    Warn '还没放行。WiFi 连接时 Windows 会自己弹一次询问，点「允许」也行。'
    Dim ('手动放行：powershell -ExecutionPolicy Bypass -File "' + (Join-Path $here 'penpad-firewall.ps1') + '"')
}

# ---------- 4. adb ----------
Head 'adb（可选）'
$adb = (Get-Command adb.exe -ErrorAction SilentlyContinue).Source
if (-not $adb) { $adb = (Get-Command adb -ErrorAction SilentlyContinue).Source }
if ($adb) {
    Ok ("找到 adb：" + $adb)
    $devs = (& $adb devices 2>&1 | Select-String '\sdevice$' | Measure-Object).Count
    if ($devs -gt 0) {
        Dim ("检测到 $devs 台设备。按 a 可以把 APK 直接装到平板。")
    } else {
        Dim '平板上打开「USB 调试」并点允许后，再按 a 安装。'
    }
} else {
    Warn '没有 adb —— 用数据线把 android\PenPad.apk 拷到平板，点开装就行。'
}

# ---------- 5. 显卡硬解 ----------
Head '显卡编码'
$gpus = Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name
$hard = $gpus | Where-Object { $_ -match 'NVIDIA|AMD|Radeon|Intel\(R\)? (UHD|Iris|Arc)' }
if ($hard) {
    Ok ("检测到：" + ($hard -join ' / '))
    Dim 'PenPad 默认走硬件编码（NVENC / AMF / QSV）。'
} else {
    Warn '没识别出常见显卡，编码可能会退回软编（CPU 占用高、延迟大）。'
}

# ---------- 下一步 ----------
Head '下一步'
Write-Host '  1. 平板装 App：' -ForegroundColor White
Dim '有 adb、且平板已连 USB：按 a（本窗口里输入）'
Dim '没有 adb：把 android\PenPad.apk 传到平板（微信/QQ/U盘都行），点开安装'
Write-Host '  2. 电脑上点「开始串流」' -ForegroundColor White
Write-Host '  3. 平板打开 PenPad：' -ForegroundColor White
Dim 'USB 共享网络：平板设置 → 连接与共享 → USB 共享网络'
Dim 'WiFi：电脑上点「扫码绑定」，用平板相机扫二维码'
Write-Host ''
Write-Host ("  小结：" + $ok + " 项就绪，" + $warnN + " 项要注意，" + $bad + " 项缺失") -ForegroundColor White
Write-Host ''

if ($NoPause) {
    # 自动化 / 静默安装：不等人，直接退出
    exit 0
}

if ($adb -and $devs -gt 0) {
    $ans = Read-Host '  按 a 安装平板 App，其他键退出'
    if ($ans -eq 'a') {
        Write-Host '  正在安装…' -ForegroundColor Cyan
        & $adb install -r $apk
        if ($LASTEXITCODE -eq 0) {
            Write-Host '  装好了。平板上打开 PenPad 就行。' -ForegroundColor Green
        } else {
            Write-Host '  装失败：如果平板里已经有旧版（debug 签名），先卸载再装。' -ForegroundColor Red
        }
        Read-Host '按回车退出'
    }
} else {
    Read-Host '  按回车退出'
}

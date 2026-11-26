# PenPad 安装包构建
#
# 用法（项目根目录）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\build-installer.ps1
#
# 可选参数：
#   -SkipExe    不重新跑 PyInstaller（已有 dist\PenPad 就直接用）
#   -SkipApk    不检查 APK（默认只检查存在，不自动重编）
#   -BuildApk   重新编译平板 APK（会 +1 versionCode，正常情况下不用）
#   -Iscc       手动指定 ISCC.exe
#
# 产物：dist-installer\PenPad-Setup-<版本>.exe

param(
    [switch]$SkipExe,
    [switch]$SkipApk,
    [switch]$BuildApk,
    [string]$Iscc = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# ---------- 1. 版本号：唯一来源是 version.py ----------
$verText = Get-Content (Join-Path $root 'version.py') -Raw -Encoding UTF8
$m = [regex]::Match($verText, 'VERSION\s*=\s*"([^"]+)"')
if (-not $m.Success) { throw 'version.py 里找不到 VERSION = "..."' }
$ver = $m.Groups[1].Value
Write-Host ("[1/4] 版本 " + $ver) -ForegroundColor Cyan

# 顺带核对 APK 的 versionName，别让安装包和 APK 标不同的版本
$mfPath = Join-Path $root 'android\AndroidManifest.xml'
if (Test-Path $mfPath) {
    $mf = Get-Content $mfPath -Raw -Encoding UTF8
    $vn = [regex]::Match($mf, 'android:versionName="([^"]+)"')
    $vc = [regex]::Match($mf, 'android:versionCode="(\d+)"')
    if ($vn.Success -and $vc.Success) {
        $androidVer = $vn.Groups[1].Value
        Write-Host ("      APK versionCode=" + $vc.Groups[1].Value + " versionName=" + $androidVer) -ForegroundColor DarkGray
        if ($androidVer -ne $ver) {
            Write-Host ("      提示：APK 版本 " + $androidVer + " 与 PC 版本 " + $ver + " 不同。两边独立升级是允许的，" +
                        "但发版时最好一起改。") -ForegroundColor Yellow
        }
    }
}

# ---------- 2. 主程序 ----------
$exe = Join-Path $root 'dist\PenPad\PenPad.exe'
if ($SkipExe) {
    if (-not (Test-Path $exe)) { throw 'dist\PenPad\PenPad.exe 不存在，去掉 -SkipExe 重新打包' }
    Write-Host '[2/4] 跳过 PyInstaller（-SkipExe）' -ForegroundColor Cyan
} else {
    Write-Host '[2/4] PyInstaller 打包主程序…' -ForegroundColor Cyan
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'pack.ps1')
    if ($LASTEXITCODE -ne 0) { throw "pack.ps1 失败（退出码 $LASTEXITCODE）" }
}

# ---------- 3. 平板 APK ----------
$apk = Join-Path $root 'android\PenPad.apk'
if ($BuildApk) {
    Write-Host '[3/4] 重新编译 APK…' -ForegroundColor Cyan
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'android\build.ps1')
    if ($LASTEXITCODE -ne 0) { throw "android\build.ps1 失败（退出码 $LASTEXITCODE）" }
} elseif (-not $SkipApk) {
    if (-not (Test-Path $apk)) {
        throw ('缺少 ' + $apk + ' —— 先跑 android\build.ps1，或者加 -BuildApk')
    }
    Write-Host ('[3/4] APK 就绪（' + [math]::Round((Get-Item $apk).Length / 1KB, 1) + ' KB）') -ForegroundColor Cyan
}

# ---------- 4. ISCC ----------
if (-not $Iscc) {
    # 优先用项目内自带的（tools 不进 git，第一次用时按 README 放进来）
    $candidate = Join-Path $root 'tools\InnoSetup7\ISCC.exe'
    if (Test-Path $candidate) {
        $Iscc = $candidate
    } else {
        $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
        if ($cmd) { $Iscc = $cmd.Source }
    }
}
if (-not $Iscc -or -not (Test-Path $Iscc)) {
    throw '没找到 ISCC.exe。装 Inno Setup 后放到 tools\InnoSetup7\，或用 -Iscc 指定路径。'
}

Write-Host ('[4/4] 编译安装包（' + $Iscc + '）…') -ForegroundColor Cyan
$outDir = Join-Path $root 'dist-installer'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
& $Iscc "/DMyAppVersion=$ver" (Join-Path $PSScriptRoot 'PenPad.iss')
if ($LASTEXITCODE -ne 0) { throw "ISCC 失败（退出码 $LASTEXITCODE）" }

$setup = Join-Path $outDir ("PenPad-Setup-" + $ver + ".exe")
if (-not (Test-Path $setup)) { throw ("没生成 " + $setup) }
$size = [math]::Round((Get-Item $setup).Length / 1MB, 1)
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash

Write-Host ''
Write-Host ('完成：' + $setup) -ForegroundColor Green
Write-Host ('      大小 ' + $size + ' MB') -ForegroundColor Green
Write-Host ('      SHA256 ' + $hash) -ForegroundColor DarkGray
Write-Host ''
Write-Host '注意：没有代码签名证书，用户第一次运行会看到 SmartScreen 的「未知发布者」。' -ForegroundColor Yellow

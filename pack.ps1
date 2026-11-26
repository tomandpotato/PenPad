# PenPad 打包脚本
#
# 干两件事：
#   1. PyInstaller 按 PenPad.spec 打出目录版 dist\PenPad
#   2. 删掉 _internal 根目录里那套重复的 ffmpeg DLL
#
# 为什么会有重复：PyInstaller 在收集依赖时把 ffmpeg.exe 依赖的 7 个 DLL
# 放到了 _internal 根目录，同时我们又用 datas 把它们复制到了
# _internal\vendor\ffmpeg-lgpl。两份一模一样，白占 150MB。
# ffmpeg.exe 在 vendor 子目录里，Windows 加载 DLL 时优先找 exe 同目录，
# 所以根目录那套是多余的。
#
# 用法：powershell -ExecutionPolicy Bypass -File pack.ps1

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$py = Join-Path $root '.build-venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    throw "找不到打包环境 .build-venv\Scripts\python.exe"
}

Write-Host '[1/4] PyInstaller 打包…' -ForegroundColor Cyan
& $py -m PyInstaller PenPad.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 失败（退出码 $LASTEXITCODE）"
}

Write-Host '[2/4] 清理重复的 ffmpeg DLL…' -ForegroundColor Cyan
$internal = Join-Path $root 'dist\PenPad\_internal'
$dupes = @(
    'avcodec-63.dll', 'avfilter-12.dll', 'avformat-63.dll',
    'avdevice-63.dll', 'avutil-61.dll', 'swscale-10.dll', 'swresample-7.dll'
)
$freed = 0
foreach ($name in $dupes) {
    $p = Join-Path $internal $name
    if ([System.IO.File]::Exists($p)) {
        $freed += (Get-Item $p).Length
        [System.IO.File]::Delete($p)
    }
}
Write-Host ("      释放 " + [math]::Round($freed / 1MB, 1) + " MB")

# 第三方组件总表放**包根**：PyInstaller 的 datas 只能落到 _internal 里，
# 而用户打开 dist\PenPad 第一眼看到的是 PenPad.exe，NOTICES 得在那旁边。
$distRoot = Join-Path $root 'dist\PenPad'
if (Test-Path $distRoot) {
    Copy-Item (Join-Path $root 'THIRD-PARTY-NOTICES.md') (Join-Path $distRoot 'THIRD-PARTY-NOTICES.md') -Force
}

Write-Host '[3/4] 检查产物…' -ForegroundColor Cyan
$dist = Join-Path $root 'dist\PenPad'
$sum = (Get-ChildItem $dist -Recurse -File | Measure-Object Length -Sum)
Write-Host ("      总大小 " + [math]::Round($sum.Sum / 1MB, 1) + " MB，" + $sum.Count + " 个文件")

$checks = @(
    @{ path = 'dist\PenPad\PenPad.exe'; desc = '主程序' },
    @{ path = 'dist\PenPad\_internal\vendor\ffmpeg-slim\ffmpeg.exe'; desc = '最小 LGPL ffmpeg' },
    @{ path = 'dist\PenPad\_internal\vendor\ffmpeg-slim\LICENSE.txt'; desc = 'LGPL 许可证' },
    @{ path = 'dist\PenPad\_internal\vendor\ffmpeg-slim\BUILD.txt'; desc = '构建说明/源码出处' },
    @{ path = 'dist\PenPad\_internal\wintab\wintab32.dll'; desc = '虚拟数位板' },
    # MIT 要求保留版权声明：许可证文本必须和 DLL 一起进包。
    @{ path = 'dist\PenPad\_internal\wintab\LICENSE-pain-studio-mask.txt'; desc = 'wintab MIT 许可证' },
    @{ path = 'dist\PenPad\_internal\wintab\SOURCE.txt'; desc = 'wintab 来源说明' },
    @{ path = 'dist\PenPad\THIRD-PARTY-NOTICES.md'; desc = '第三方组件总表' },
    # 许可证汇总目录：任何一个缺了都算分发不合规。
    @{ path = 'dist\PenPad\_internal\licenses\ffmpeg-LGPL-2.1.txt'; desc = 'ffmpeg LGPL 全文' },
    @{ path = 'dist\PenPad\_internal\licenses\cryptography-LICENSE.APACHE'; desc = 'cryptography Apache-2.0' },
    @{ path = 'dist\PenPad\_internal\licenses\cryptography-LICENSE.BSD'; desc = 'cryptography BSD-3' },
    @{ path = 'dist\PenPad\_internal\licenses\cffi-LICENSE'; desc = 'cffi MIT' },
    @{ path = 'dist\PenPad\_internal\licenses\segno-LICENSE'; desc = 'segno BSD' },
    @{ path = 'dist\PenPad\_internal\licenses\PyInstaller-COPYING.txt'; desc = 'PyInstaller bootloader 例外条款' },
    @{ path = 'dist\PenPad\_internal\licenses\Python-PSF-LICENSE.txt'; desc = 'CPython 许可证' },
    @{ path = 'dist\PenPad\_internal\licenses\setuptools-LICENSE'; desc = 'setuptools MIT' },
    @{ path = 'dist\PenPad\_internal\docs\manual.html'; desc = '内置说明书' }
)
$bad = 0
foreach ($c in $checks) {
    if (Test-Path (Join-Path $root $c.path)) {
        Write-Host ("      OK  " + $c.desc) -ForegroundColor Green
    } else {
        Write-Host ("      缺失 " + $c.desc + " -> " + $c.path) -ForegroundColor Red
        $bad++
    }
}

# GPL 检查：包里不能有 x264/x265，也不能有 PyAV 那套带 GPL 的 DLL
$gpl = Get-ChildItem $dist -Recurse -File | Where-Object { $_.Name -match 'x264|x265' }
if ($gpl) {
    Write-Host '      警告：包里出现了 x264/x265（GPL）' -ForegroundColor Red
    $gpl | ForEach-Object { Write-Host ("        " + $_.FullName) }
    $bad++
} else {
    Write-Host '      OK  没有 GPL 组件' -ForegroundColor Green
}

Write-Host '[4/4] 核对 ffmpeg 配置与 BUILD.txt…' -ForegroundColor Cyan
& $py tools\ffbuild\check_ffmpeg_config.py
if ($LASTEXITCODE -ne 0) {
    Write-Host '      BUILD.txt 的 configure 参数和二进制对不上，重新构建会让「源码可复现」变成假话' -ForegroundColor Red
    $bad++
}

Write-Host ''
if ($bad -gt 0) {
    Write-Host "打包完成，但有 $bad 个问题，先别发。" -ForegroundColor Yellow
    exit 1
}
Write-Host '打包完成，产物可用：dist\PenPad\' -ForegroundColor Green

# PenPad APK 构建（不依赖 Gradle）
# 依赖：JDK 17 + Android SDK(build-tools 35.0.0, platforms/android-35)
# 用法：pwsh -File build.ps1          每次构建自动 versionCode +1
#      pwsh -File build.ps1 -NoBump     保持当前 versionCode（调参时用）
#      pwsh -File build.ps1 -Debug      强制 debug 签名（自用；有 keystore.properties 时默认 release）

param([switch]$NoBump, [switch]$Debug)

$ErrorActionPreference = 'Stop'

$SDK        = 'D:\android-build\sdk'
$JDK        = 'D:\android-build\jdk\jdk-17.0.2'
$BT         = Join-Path $SDK 'build-tools\35.0.0'
$ANDROID_JAR= Join-Path $SDK 'platforms\android-35\android.jar'

foreach ($p in @($JDK, $BT, $ANDROID_JAR)) {
    if (-not (Test-Path $p)) { throw "missing: $p" }
}

$env:JAVA_HOME = $JDK
$env:PATH = "$JDK\bin;$BT;$env:PATH"

$here = $PSScriptRoot
Set-Location $here

Write-Host '[1/7] 清理' -ForegroundColor Cyan
foreach ($d in @('build', 'gen', 'classes', 'dexout')) {
    if (Test-Path $d) { Remove-Item $d -Recurse -Force }
}
New-Item -ItemType Directory -Force -Path 'build' | Out-Null
foreach ($f in @('compiled.zip','base.apk','unsigned.apk','aligned.apk')) {
    if (Test-Path $f) { Remove-Item $f -Force }
}

Write-Host '[2/7] aapt2 compile 资源' -ForegroundColor Cyan
& "$BT\aapt2.exe" compile --dir res -o build\compiled.zip
if ($LASTEXITCODE -ne 0) { throw 'aapt2 compile failed' }

Write-Host '[2.5/7] versionCode +1' -ForegroundColor Cyan
if (-not $NoBump) {
    $manifestPath = Join-Path $here 'AndroidManifest.xml'
    $mf = [System.IO.File]::ReadAllText($manifestPath)
    $m = [regex]::Match($mf, 'android:versionCode="(\d+)"')
    if (-not $m.Success) { throw 'AndroidManifest.xml 缺少 android:versionCode' }
    $oldCode = [int]$m.Groups[1].Value
    $newCode = $oldCode + 1
    $mf2 = $mf.Replace($m.Value, ('android:versionCode="' + $newCode + '"'))
    [System.IO.File]::WriteAllText($manifestPath, $mf2, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host ("      versionCode " + $oldCode + " -> " + $newCode + "（连同 AndroidManifest.xml 一起提交）")

    # 同步 version.py 里的「配套 APK 版本」——PC 端和安装包都靠它知道
    # 现在该配哪一版 App。两个文件一起提交。
    $verPy = Join-Path (Split-Path -Parent $here) 'version.py'
    if (Test-Path $verPy) {
        $vt = [System.IO.File]::ReadAllText($verPy)
        $vn = [regex]::Match($mf2, 'android:versionName="([^"]+)"')
        $vt2 = [regex]::Replace($vt, 'ANDROID_VERSION_CODE\s*=\s*\d+', ('ANDROID_VERSION_CODE = ' + $newCode))
        if ($vn.Success) {
            $vt2 = [regex]::Replace($vt2, 'ANDROID_VERSION_NAME\s*=\s*"[^"]*"', ('ANDROID_VERSION_NAME = "' + $vn.Groups[1].Value + '"'))
        }
        [System.IO.File]::WriteAllText($verPy, $vt2, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "      已同步 version.py 的 APK 版本号"
    }
} else {
    Write-Host '      -NoBump：保持现有 versionCode'
}

Write-Host '[3/7] aapt2 link' -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path 'gen' | Out-Null
& "$BT\aapt2.exe" link `
    -o build\base.apk `
    -I $ANDROID_JAR `
    --manifest AndroidManifest.xml `
    --java gen `
    --min-sdk-version 24 `
    --target-sdk-version 35 `
    build\compiled.zip
if ($LASTEXITCODE -ne 0) { throw 'aapt2 link failed' }

Write-Host '[4/7] javac' -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path 'classes' | Out-Null
$javas = @()
$javas += Get-ChildItem 'gen' -Recurse -Filter '*.java' | ForEach-Object { $_.FullName }
$javas += Get-ChildItem 'src' -Recurse -Filter '*.java' | ForEach-Object { $_.FullName }
& "$JDK\bin\javac.exe" -source 8 -target 8 -encoding UTF-8 `
    -classpath $ANDROID_JAR -d classes @javas
if ($LASTEXITCODE -ne 0) { throw 'javac failed' }

Write-Host '[5/7] d8 -> classes.dex' -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path 'dexout' | Out-Null
$classFiles = Get-ChildItem 'classes' -Recurse -Filter '*.class' | ForEach-Object { $_.FullName }
& "$BT\d8.bat" --lib $ANDROID_JAR --min-api 24 --output dexout @classFiles
if ($LASTEXITCODE -ne 0) { throw 'd8 failed' }

Write-Host '[5.5/7] NDK 编译 native' -ForegroundColor Cyan
$NDK = 'D:\android-build\android-ndk-r27c'
$CLANG = Join-Path $NDK 'toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe'
$SYSROOT = Join-Path $NDK 'toolchains\llvm\prebuilt\windows-x86_64\sysroot'
if (-not (Test-Path $CLANG)) { throw "missing clang: $CLANG (NDK 装好了吗？)" }
New-Item -ItemType Directory -Force -Path 'build\lib\arm64-v8a' | Out-Null
& $CLANG --target=aarch64-linux-android24 --sysroot=$SYSROOT -shared -fPIC -O2 `
    -o 'build\lib\arm64-v8a\libpenpad.so' 'jni\penpad.c' -llog
if ($LASTEXITCODE -ne 0) { throw 'NDK compile failed' }
$soSize = [math]::Round((Get-Item 'build\lib\arm64-v8a\libpenpad.so').Length / 1KB, 1)
Write-Host "  libpenpad.so  $soSize KB" -ForegroundColor DarkGray

Write-Host '[6/7] 塞 dex + so + zipalign' -ForegroundColor Cyan
Copy-Item 'build\base.apk' 'build\unsigned.apk' -Force
python -c @"
import shutil, zipfile
shutil.copy('build/base.apk', 'build/unsigned.apk')
with zipfile.ZipFile('build/unsigned.apk', 'a', zipfile.ZIP_DEFLATED) as z:
    z.write('dexout/classes.dex', 'classes.dex')
    z.write('build/lib/arm64-v8a/libpenpad.so', 'lib/arm64-v8a/libpenpad.so')
print('dex + so added')
"@
& "$BT\zipalign.exe" -f -p 4 build\unsigned.apk build\aligned.apk
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }

Write-Host '[7/7] 签名' -ForegroundColor Cyan
# 出货必须用 release.keystore（口令在同目录的 keystore.properties，已 gitignore）。
# 没有 keystore.properties 才退回 debug 签名——debug 签的包不能发给用户：
#   · 换 release 后无法覆盖升级，只能卸载重装
#   · debug 密钥口令公开，任何人都能签一个「PenPad 更新」装上去
$propsPath = Join-Path $here 'keystore.properties'
$useRelease = (-not $Debug) -and (Test-Path $propsPath)
$ksFile = 'debug.keystore'
$ksPass = 'penpad123'
$keyPass = 'penpad123'
$keyAlias = 'penpad'

if ($useRelease) {
    $props = @{}
    foreach ($line in Get-Content $propsPath -Encoding UTF8) {
        if ($line -match '^\s*([^#=][^=]*?)\s*=\s*(.*?)\s*$') { $props[$matches[1]] = $matches[2] }
    }
    $ksFile = Join-Path $here $props['storeFile']
    $ksPass = $props['storePassword']
    $keyPass = $props['keyPassword']
    if ($props['keyAlias']) { $keyAlias = $props['keyAlias'] }
    if (-not (Test-Path $ksFile)) { throw "keystore.properties 指向的 keystore 不存在: $ksFile" }
    if (-not $ksPass) { throw 'keystore.properties 缺少 storePassword' }
    if (-not $keyPass) { $keyPass = $ksPass }
    Write-Host "      release 签名：$ksFile (alias $keyAlias)" -ForegroundColor Green
} else {
    if ($Debug) {
        Write-Host '      -Debug：强制 debug 签名' -ForegroundColor Yellow
    } else {
        Write-Host '      没有 keystore.properties → 退回 debug 签名（只能自用，不能出货）' -ForegroundColor Yellow
    }
    if (-not (Test-Path $ksFile)) {
        & "$JDK\bin\keytool.exe" -genkeypair -v `
            -keystore $ksFile -alias $keyAlias -storepass $ksPass -keypass $keyPass `
            -keyalg RSA -keysize 2048 -validity 10000 `
            -dname "CN=PenPad, OU=Dev, O=PenPad, L=NA, ST=NA, C=CN" 2>&1 | Out-Null
    }
}

& "$BT\apksigner.bat" sign `
    --ks $ksFile --ks-pass "pass:$ksPass" --key-pass "pass:$keyPass" `
    --out PenPad.apk build\aligned.apk
if ($LASTEXITCODE -ne 0) { throw 'apksigner failed' }

& "$BT\apksigner.bat" verify --print-certs PenPad.apk | Select-Object -First 4
& "$BT\aapt2.exe" dump badging PenPad.apk | Select-String 'versionCode' | Select-Object -First 1

if (-not $useRelease) {
    Write-Host '注意：这是 debug 签名的包，不能当出货版发布。' -ForegroundColor Yellow
}

$size = [math]::Round((Get-Item 'PenPad.apk').Length / 1KB, 1)
Write-Host ""
Write-Host "完成：$here\PenPad.apk  ($size KB)" -ForegroundColor Green

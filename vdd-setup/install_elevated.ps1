# PenPad: install Virtual Display Driver (VDD) silently.
# Run ELEVATED. Mirrors the vendor's official Community Scripts\silent-install.ps1,
# but uses the already-downloaded driver package and writes our own vdd_settings.xml.
$ErrorActionPreference = 'Continue'
$log = 'H:\编程区\tablet-pad\vdd-install.log'
Start-Transcript -Path $log -Force | Out-Null

function Step($m) { Write-Output ("== " + $m) }

$root = 'H:\编程区\tablet-pad\vdd-setup'
$drv  = Join-Path $root 'x86\VirtualDisplayDriver'
$inf  = Join-Path $drv 'MttVDD.inf'
$cat  = Join-Path $drv 'mttvdd.cat'
$nefexe = Join-Path $root 'nefcon\x64\nefconw.exe'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Step ("elevated=" + $isAdmin)
if (-not $isAdmin) { Step "NOT ELEVATED - abort"; Stop-Transcript | Out-Null; exit 2 }

Step ("inf exists=" + (Test-Path $inf))
Step ("nefcon exists=" + (Test-Path $nefexe))

# 1) our configuration: 1 monitor, 1920x1200 / 2560x1600 available
try {
    $dst = 'C:\VirtualDisplayDriver'
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    Copy-Item (Join-Path $root 'vdd_settings.penpad.xml') (Join-Path $dst 'vdd_settings.xml') -Force
    Step ("settings written: " + $dst + "\vdd_settings.xml")
} catch { Step ("settings failed: " + $_.Exception.Message) }

# 2) trust the driver's publisher (same as the vendor script does)
try {
    $certificates = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2Collection
    $certificates.Import([System.IO.File]::ReadAllBytes($cat))
    $tmpCerts = Join-Path $env:TEMP 'vdd-certs'
    New-Item -ItemType Directory -Force -Path $tmpCerts | Out-Null
    foreach ($c in $certificates) {
        $p = Join-Path $tmpCerts ($c.Thumbprint + '.cer')
        [System.IO.File]::WriteAllBytes($p, $c.Export('Cert'))
        try {
            Import-Certificate -FilePath $p -CertStoreLocation 'Cert:\LocalMachine\TrustedPublisher' | Out-Null
            Step ("cert trusted: " + $c.Subject + " / " + $c.Thumbprint)
        } catch { Step ("cert import failed: " + $_.Exception.Message) }
    }
} catch { Step ("cert extraction failed: " + $_.Exception.Message) }

# 3) create the root device node + install driver
try {
    Push-Location $drv
    & $nefexe install $inf 'Root\MttVDD' 2>&1 | ForEach-Object { Write-Output $_ }
    Step ("nefcon exit=" + $LASTEXITCODE)
    Pop-Location
} catch { Step ("nefcon failed: " + $_.Exception.Message); try { Pop-Location } catch {} }

Start-Sleep -Seconds 10

# 4) status
Step 'display devices:'
try { Get-PnpDevice -Class Display -ErrorAction SilentlyContinue | Select-Object Status,FriendlyName,InstanceId | Format-Table -AutoSize | Out-String | Write-Output } catch {}
Step 'screens:'
try {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.Screen]::AllScreens | ForEach-Object { Write-Output ($_.DeviceName + "  " + $_.Bounds.ToString() + "  primary=" + $_.Primary) }
} catch { Step ("screens failed: " + $_.Exception.Message) }

Step 'driver store:'
try { & pnputil.exe /enum-drivers 2>&1 | Select-String -Pattern 'Mtt|VirtualDisplay' -Context 0,2 | Out-String | Write-Output } catch {}

Step 'FINISHED'
try { Stop-Transcript | Out-Null } catch {}

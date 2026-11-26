Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$out = Join-Path $env:TEMP "_pc_clock.png"
$t0 = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$bmp = New-Object System.Drawing.Bitmap 520, 240
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen(40, 1100, 0, 0, (New-Object System.Drawing.Size 520, 240))
$t1 = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
Write-Output ("pc_t0=$t0 pc_t1=$t1")

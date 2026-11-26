Add-Type -AssemblyName System.Drawing
foreach ($i in 1,2,3) {
  $src = [System.Drawing.Image]::FromFile((Join-Path $env:TEMP ("_tab_" + $i + ".png")))
  $rect = New-Object System.Drawing.Rectangle 0, 0, 900, 240
  $crop = New-Object System.Drawing.Bitmap 900, 240
  $g = [System.Drawing.Graphics]::FromImage($crop)
  $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0,0,900,240), $rect, [System.Drawing.GraphicsUnit]::Pixel)
  $crop.Save((Join-Path $env:TEMP ("_tab_c" + $i + ".png")), [System.Drawing.Imaging.ImageFormat]::Png)
  $g.Dispose(); $crop.Dispose(); $src.Dispose()
}
Write-Output "ok"

Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Shot2 {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
[void][Shot2]::SetProcessDPIAware()
$wd = $args[1]
$out = $args[2]
$pyw = $args[0]
$p = Start-Process -FilePath $pyw -ArgumentList 'PenPad.pyw' -WorkingDirectory $wd -PassThru
Start-Sleep -Seconds 5
$proc = Get-Process -Id $p.Id -ErrorAction SilentlyContinue
if (-not $proc) { Write-Output "DIED_BEFORE_SHOT"; exit 1 }
$h = $proc.MainWindowHandle
Write-Output ("PID=" + $p.Id + " HWND=" + $h)
if ($h -eq 0) { exit 2 }
[void][Shot2]::SetForegroundWindow($h)
Start-Sleep -Milliseconds 700
$r = New-Object Shot2+RECT
[void][Shot2]::GetWindowRect($h, [ref]$r)
$w = $r.R - $r.L
$ht = $r.B - $r.T
Write-Output ("RECT " + $w + "x" + $ht)
$bmp = New-Object System.Drawing.Bitmap $w, $ht
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
[void][Shot2]::PrintWindow($h, $hdc, 2)
$g.ReleaseHdc($hdc)
$g.Dispose()
$bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
Write-Output ("SAVED " + $out)

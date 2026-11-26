Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Shot3 {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
[void][Shot3]::SetProcessDPIAware()
$pyw = $args[0]
$wd  = $args[1]
$script = $args[2]
$out = $args[3]
$p = Start-Process -FilePath $pyw -ArgumentList $script -WorkingDirectory $wd -PassThru
Start-Sleep -Seconds 4
$proc = Get-Process -Id $p.Id -ErrorAction SilentlyContinue
if (-not $proc) { Write-Output "DIED"; exit 1 }
$h = $proc.MainWindowHandle
Write-Output ("PID=" + $p.Id + " HWND=" + $h)
if ($h -eq 0) { exit 2 }
[void][Shot3]::SetForegroundWindow($h)
Start-Sleep -Milliseconds 600
$r = New-Object Shot3+RECT
[void][Shot3]::GetWindowRect($h, [ref]$r)
$w = $r.R - $r.L
$ht = $r.B - $r.T
$bmp = New-Object System.Drawing.Bitmap $w, $ht
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
[void][Shot3]::PrintWindow($h, $hdc, 2)
$g.ReleaseHdc($hdc)
$g.Dispose()
$bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
Write-Output ("SAVED " + $out + " " + $w + "x" + $ht)

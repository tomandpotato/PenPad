Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$f = New-Object System.Windows.Forms.Form
$f.FormBorderStyle = 'None'
$f.StartPosition = 'Manual'
$f.Bounds = New-Object System.Drawing.Rectangle(1920, 0, 1920, 1200)
$f.TopMost = $true
$f.BackColor = [System.Drawing.Color]::Black
$script:i = 0
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 4
$timer.add_Tick({
    $script:i++
    $r = [int](127 * [Math]::Sin($script:i * 0.9) + 128)
    $g = [int](127 * [Math]::Sin($script:i * 1.7 + 1) + 128)
    $b = [int](127 * [Math]::Sin($script:i * 2.3 + 2) + 128)
    $f.BackColor = [System.Drawing.Color]::FromArgb($r, $g, $b)
})
$timer.Start()
$t2 = New-Object System.Windows.Forms.Timer
$t2.Interval = 20000
$t2.add_Tick({ $t2.Stop(); $f.Close() })
$t2.Start()
[System.Windows.Forms.Application]::Run($f)
Write-Host ('ticks=' + $script:i)

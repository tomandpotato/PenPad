Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$base = "H:\编程区\tablet-pad"

function Get-Snapshot {
    $result = @{ listening = $false; established = $false; fps = -1.0; lat = $null; clients = 0; logPath = "" }

    $conn = (& netstat -ano | Select-String ":8767" | ForEach-Object { $_.Line }) -join "|"
    if ($conn -match "LISTENING") { $result.listening = $true }
    if ($conn -match "ESTABLISHED") { $result.established = $true }

    $logs = Get-ChildItem -LiteralPath $base -Recurse -Filter penpad.log -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending
    $log = $logs | Select-Object -First 1
    if ($log) {
        $result.logPath = $log.FullName
        $tail = Get-Content -LiteralPath $log.FullName -Encoding UTF8 -Tail 60 -ErrorAction SilentlyContinue
        $fps = 0.0
        foreach ($line in $tail) {
            if ($line -match "^\[enc\]\s+([\d.]+) fps") { $fps = [double]$Matches[1] }
            if ($line -match "^\[lat\].*?([\d.]+)ms") { $result.lat = $Matches[1] }
        }
        $result.fps = $fps
    }
    return $result
}

$form = New-Object System.Windows.Forms.Form
$form.Text = "PenPad 连接状态"
$form.ClientSize = New-Object System.Drawing.Size(400, 196)
$form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedToolWindow
$form.MaximizeBox = $false
$form.BackColor = [System.Drawing.Color]::FromArgb(16, 18, 24)
$form.StartPosition = [System.Windows.Forms.FormStartPosition]::Manual
$wa = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$form.Location = New-Object System.Drawing.Point(($wa.Right - 430), ($wa.Top + 80))
$form.TopMost = $true

$dot = New-Object System.Windows.Forms.Panel
$dot.Size = New-Object System.Drawing.Size(20, 20)
$dot.Location = New-Object System.Drawing.Point(26, 30)

$title = New-Object System.Windows.Forms.Label
$title.AutoSize = $false
$title.Size = New-Object System.Drawing.Size(320, 30)
$title.Location = New-Object System.Drawing.Point(58, 22)
$title.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 15, [System.Drawing.FontStyle]::Bold)
$title.ForeColor = [System.Drawing.Color]::White
$title.Text = "检查中..."

$sub = New-Object System.Windows.Forms.Label
$sub.AutoSize = $false
$sub.Size = New-Object System.Drawing.Size(340, 44)
$sub.Location = New-Object System.Drawing.Point(26, 60)
$sub.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10)
$sub.ForeColor = [System.Drawing.Color]::FromArgb(150, 155, 170)
$sub.Text = ""

$detail = New-Object System.Windows.Forms.Label
$detail.AutoSize = $false
$detail.Size = New-Object System.Drawing.Size(350, 26)
$detail.Location = New-Object System.Drawing.Point(26, 112)
$detail.Font = New-Object System.Drawing.Font("Consolas", 11)
$detail.ForeColor = [System.Drawing.Color]::FromArgb(200, 205, 215)
$detail.Text = ""

$tip = New-Object System.Windows.Forms.Label
$tip.AutoSize = $false
$tip.Size = New-Object System.Drawing.Size(350, 34)
$tip.Location = New-Object System.Drawing.Point(26, 148)
$tip.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 8.5)
$tip.ForeColor = [System.Drawing.Color]::FromArgb(95, 100, 115)
$tip.Text = "绿=正常推流  黄=等待平板  橙=连上了但没画面  灰=服务没跑"

$form.Controls.AddRange(@($dot, $title, $sub, $detail, $tip))

$script:lastAdb = 0
$script:adbText = ""

$refresh = {
    $s = Get-Snapshot

    if (-not $s.listening) {
        $dot.BackColor = [System.Drawing.Color]::FromArgb(110, 115, 128)
        $title.Text = "服务没启动"
        $title.ForeColor = [System.Drawing.Color]::FromArgb(190, 195, 205)
        $sub.Text = "8767 端口没有监听。双击 PenPad.exe 或跑 run_penpad_hidden.ps1"
    }
    elseif (-not $s.established) {
        $dot.BackColor = [System.Drawing.Color]::FromArgb(250, 190, 40)
        $title.Text = "等待平板连接"
        $title.ForeColor = [System.Drawing.Color]::FromArgb(250, 190, 40)
        $sub.Text = "服务在跑，但还没有设备连上来。平板上打开 PenPad"
    }
    elseif ($s.fps -lt 1) {
        $dot.BackColor = [System.Drawing.Color]::FromArgb(250, 150, 60)
        $title.Text = "已连接，但没有画面"
        $title.ForeColor = [System.Drawing.Color]::FromArgb(250, 150, 60)
        $sub.Text = "TCP 通着，编码出帧是 0 —— 平板息屏 / 桌面完全静止 / 抓屏源没内容"
    }
    else {
        $dot.BackColor = [System.Drawing.Color]::FromArgb(80, 220, 130)
        $title.Text = "已连接 · 正在推流"
        $title.ForeColor = [System.Drawing.Color]::FromArgb(80, 220, 130)
        $sub.Text = "平板那块屏这时候是活的，动鼠标它就会跟"
    }

    $latText = if ($s.lat) { "$($s.lat) ms" } else { "—" }
    $fpsText = if ($s.fps -ge 0) { "$([math]::Round($s.fps, 1)) fps" } else { "—" }
    $detail.Text = "$fpsText    延迟 $latText"
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 1500
$timer.Add_Tick($refresh)

$form.Add_Shown({
    & $refresh
    $timer.Start()
})

[System.Windows.Forms.Application]::Run($form)

# PenPad 防火墙规则
#
# 放行三个入站端口：
#   TCP 8767  视频流 + 笔事件
#   UDP 8768  平板自动发现（广播）
#   TCP 8769  扫码绑定的网页
#
# 为什么是 any profile：USB 共享网络（RNDIS）常被 Windows 判成「公用网络」，
# 只开「专用」的话插上线反而连不上。程序本身有配对码，局域网里也不是谁都能连。
#
# 用户级安装没有管理员权限，所以这里自己再提权一次（会弹 UAC，只弹一次）。
# 用法：
#   .\penpad-firewall.ps1            加规则（没权限就弹 UAC）
#   .\penpad-firewall.ps1 -Quiet     静默（安装包用）
#   .\penpad-firewall.ps1 -Remove    删规则（卸载用）

param(
    [switch]$Remove,
    [switch]$Quiet
)

$ErrorActionPreference = 'SilentlyContinue'

$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    if ($Quiet) {
        # 安装包调用：弹一次 UAC，用户拒绝就算了，不要让安装失败
        try {
            Start-Process -FilePath 'powershell.exe' -Verb RunAs -WindowStyle Hidden -ArgumentList @(
                '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath,
                '-Quiet'
            ) -ErrorAction Stop | Out-Null
        } catch {
            # 被拒绝 / 没有可用的提权通道
        }
    } else {
        try {
            Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @(
                '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath,
                '-Remove'
            ) | Out-Null
        } catch {}
    }
    exit 0
}

$rules = @(
    @{ Name = 'PenPad Stream TCP 8767'; Proto = 'TCP'; Port = '8767' },
    @{ Name = 'PenPad Discovery UDP 8768'; Proto = 'UDP'; Port = '8768' },
    @{ Name = 'PenPad Pairing TCP 8769'; Proto = 'TCP'; Port = '8769' }
)

if (-not $Quiet) { Write-Host '' ; Write-Host '== PenPad 防火墙' -ForegroundColor Cyan }

foreach ($r in $rules) {
    & netsh advfirewall firewall delete rule name="$($r.Name)" 2>&1 | Out-Null
}
if ($Remove) {
    if (-not $Quiet) { Write-Host '  已删除 PenPad 的防火墙规则' -ForegroundColor Green }
    exit 0
}
foreach ($r in $rules) {
    & netsh advfirewall firewall add rule name="$($r.Name)" dir=in action=allow protocol=$($r.Proto) localport=$($r.Port) profile=any enable=yes 2>&1 | Out-Null
}
if (-not $Quiet) {
    Write-Host '  已放行 TCP 8767 / UDP 8768 / TCP 8769（仅入站）' -ForegroundColor Green
} else {
    Write-Host 'PenPad firewall rules added.' -ForegroundColor DarkGray
}
exit 0

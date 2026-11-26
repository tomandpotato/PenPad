# 只关掉旧的 PenPad（命令行里带 penpad_h264.py 的 python / pythonw）。
#
# 为什么不能 taskkill /im python.exe：这台机器上还有别的 python 在跑
# （DSH 的记忆服务就是 python），一把全杀会把它一起带走。
# 为什么连 pythonw 一起关：pythonw 起的时候没有控制台窗口，
# 但占的端口一样是 8767。
$ErrorActionPreference = 'SilentlyContinue'

$killed = 0
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*penpad_h264.py*' } |
    ForEach-Object {
        Write-Host ("  [PenPad] 关掉旧实例 pid={0} ({1})" -f $_.ProcessId, $_.Name)
        Stop-Process -Id $_.ProcessId -Force
        $killed++
    }

# 兜底：CIM 查询被权限挡住的时候（受限沙箱、或者旧实例是别的用户起的），
# 上面那个管道什么都查不到，结果"没有旧实例"却还占着 8767。按端口找一次。
if ($killed -eq 0) {
    $own = (Get-NetTCPConnection -LocalPort 8767 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1).OwningProcess
    if ($own) {
        Write-Host ("  [PenPad] 按端口 8767 找到 pid={0}，关掉" -f $own)
        Stop-Process -Id $own -Force
        $killed++
    }
}

if ($killed -eq 0) {
    Write-Host "  [PenPad] 没有旧实例在跑"
} else {
    Start-Sleep -Milliseconds 900
}

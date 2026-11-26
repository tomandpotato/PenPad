$since = (Get-Date).AddMinutes(-20)
Write-Output "=== Application (recent 20m) ==="
try {
  Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=$since} -ErrorAction Stop |
    Select-Object -First 15 |
    ForEach-Object { "{0} [{1}] {2}" -f $_.TimeCreated, $_.Id, $_.ProviderName }
} catch { Write-Output "none/err: $($_.Exception.Message)" }

Write-Output ""
Write-Output "=== System errors (recent 20m) ==="
try {
  Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2; StartTime=$since} -ErrorAction Stop |
    Select-Object -First 15 |
    ForEach-Object { "{0} [{1}] {2} :: {3}" -f $_.TimeCreated, $_.Id, $_.ProviderName, ($_.Message -split "`n")[0] }
} catch { Write-Output "none/err: $($_.Exception.Message)" }

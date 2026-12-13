$log = "E:\workspace\dawn\brain\sql\_mysql_stop.log"
"$(Get-Date -Format o) stopping MySQL80" | Out-File $log -Encoding utf8
try {
  Stop-Service MySQL80 -Force -ErrorAction Stop
  "stopped via Stop-Service" | Add-Content $log
} catch {
  "Stop-Service failed: $($_.Exception.Message)" | Add-Content $log
  & net stop MySQL80 | Add-Content $log
}
Start-Sleep 2
$s = Get-Service MySQL80
"status=$($s.Status)" | Add-Content $log

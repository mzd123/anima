Stop-Service MySQL80 -ErrorAction SilentlyContinue
Start-Service MySQL80
(Get-Service MySQL80).Status | Out-File (Join-Path $PSScriptRoot '_mysql_start.log') -Encoding utf8

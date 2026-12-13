$ErrorActionPreference = "Continue"
$logFile = "E:\workspace\dawn\brain\sql\_win_bootstrap.log"
$initFile = "E:\workspace\dawn\brain\sql\_win_bootstrap.sql"
$schema = "E:\workspace\dawn\brain\sql\schema.sql"
$migrateKb = "E:\workspace\dawn\brain\sql\migrate_kb_meta.sql"
$migrateUserid = "E:\workspace\dawn\brain\sql\migrate_user_userid.sql"
$migrateIdentity = "E:\workspace\dawn\brain\sql\migrate_userid_as_identity.sql"
$mysql = "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
$mysqld = "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe"
$datadir = "C:\ProgramData\MySQL\MySQL Server 8.0\Data"

function Log($m) {
  Add-Content -Path $logFile -Value ("[{0}] {1}" -f (Get-Date -Format o), $m)
}
Set-Content -Path $logFile -Value ""
Log "begin v2"

# Ensure init SQL exists
@"
ALTER USER 'root'@'localhost' IDENTIFIED BY 'root';
CREATE DATABASE IF NOT EXISTS dawn
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;
CREATE USER IF NOT EXISTS 'dawn'@'%' IDENTIFIED BY 'dawn123';
CREATE USER IF NOT EXISTS 'dawn'@'localhost' IDENTIFIED BY 'dawn123';
ALTER USER 'dawn'@'%' IDENTIFIED BY 'dawn123';
ALTER USER 'dawn'@'localhost' IDENTIFIED BY 'dawn123';
GRANT ALL PRIVILEGES ON dawn.* TO 'dawn'@'%';
GRANT ALL PRIVILEGES ON dawn.* TO 'dawn'@'localhost';
FLUSH PRIVILEGES;
"@ | Set-Content -Path $initFile -Encoding ASCII

# Force stop anything using the datadir
Log "stopping service / mysqld"
Stop-Service MySQL80 -Force -ErrorAction SilentlyContinue
Get-Process mysqld -ErrorAction SilentlyContinue | ForEach-Object {
  Log ("taskkill mysqld " + $_.Id)
  & taskkill.exe /F /PID $_.Id 2>&1 | Out-String | ForEach-Object { Log $_.Trim() }
}
Start-Sleep -Seconds 3

# Run one-shot init via mysqld --init-file
Log "starting mysqld with init-file"
$p = Start-Process -FilePath $mysqld -ArgumentList @(
  "--datadir=`"$datadir`"",
  "--init-file=`"$initFile`"",
  "--console"
) -PassThru -WindowStyle Hidden -RedirectStandardError "E:\workspace\dawn\brain\sql\_mysqld_err.log" -RedirectStandardOutput "E:\workspace\dawn\brain\sql\_mysqld_out.log"
Log ("mysqld pid=" + $p.Id)

# Wait until init file is consumed (mysqld renames/empties) or timeout
$deadline = (Get-Date).AddSeconds(25)
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Seconds 2
  if ($p.HasExited) { Log "mysqld exited early code=$($p.ExitCode)"; break }
  # Try connecting with skip? Not available. Just wait a bit for init.
}
Start-Sleep -Seconds 5

# Kill the temporary mysqld
if (-not $p.HasExited) {
  & taskkill.exe /F /PID $p.Id 2>&1 | Out-String | ForEach-Object { Log $_.Trim() }
  Start-Sleep -Seconds 2
}
Get-Process mysqld -ErrorAction SilentlyContinue | ForEach-Object {
  & taskkill.exe /F /PID $_.Id 2>&1 | Out-Null
}
Start-Sleep -Seconds 2

Log "starting MySQL80 service"
Start-Service MySQL80
$svcDeadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $svcDeadline) {
  $st = (Get-Service MySQL80).Status
  Log ("service status=" + $st)
  if ($st -eq "Running") { break }
  Start-Sleep -Seconds 2
}
if ((Get-Service MySQL80).Status -ne "Running") {
  Log "ERROR: service still not running"
  if (Test-Path "E:\workspace\dawn\brain\sql\_mysqld_err.log") {
    Get-Content "E:\workspace\dawn\brain\sql\_mysqld_err.log" -Tail 40 | ForEach-Object { Log $_ }
  }
  exit 1
}

Start-Sleep -Seconds 3
Log "verify root"
$probe = & $mysql -h 127.0.0.1 -uroot -proot --protocol=tcp -e "SELECT 'ROOT_OK' AS s;" 2>&1 | Out-String
Log $probe
if ($probe -notmatch "ROOT_OK") {
  Log "ERROR: root login failed after reset"
  exit 1
}

Log "apply schema"
& $mysql -h 127.0.0.1 -udawn -pdawn123 --protocol=tcp dawn -e "SELECT 1" 2>&1 | Out-String | ForEach-Object { Log $_ }
Get-Content $schema -Raw | & $mysql -h 127.0.0.1 -udawn -pdawn123 --protocol=tcp 2>&1 | Out-String | ForEach-Object { Log $_ }
if (Test-Path $migrateKb) { Get-Content $migrateKb -Raw | & $mysql -h 127.0.0.1 -udawn -pdawn123 --protocol=tcp 2>&1 | Out-Null }
if (Test-Path $migrateUserid) { Get-Content $migrateUserid -Raw | & $mysql -h 127.0.0.1 -udawn -pdawn123 --protocol=tcp 2>&1 | Out-Null }
if (Test-Path $migrateIdentity) { Get-Content $migrateIdentity -Raw | & $mysql -h 127.0.0.1 -udawn -pdawn123 --protocol=tcp 2>&1 | Out-Null }

$tables = & $mysql -h 127.0.0.1 -udawn -pdawn123 --protocol=tcp -e "SHOW TABLES FROM dawn;" 2>&1 | Out-String
Log $tables
Log "DONE"
exit 0

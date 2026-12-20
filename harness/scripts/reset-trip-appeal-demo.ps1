# 演示前重置行程申诉数据。Windows 可直接执行：
#   powershell -ExecutionPolicy Bypass -File harness/scripts/reset-trip-appeal-demo.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$Sql = Join-Path $Root "reality\sql\reset_trip_appeal_demo.sql"
if (-not (Test-Path $Sql)) { throw "missing $Sql" }

$candidates = @(
  "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe",
  "C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe"
)
$mysql = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $mysql) {
  $cmd = Get-Command mysql -ErrorAction SilentlyContinue
  if ($cmd) { $mysql = $cmd.Source }
}
if (-not $mysql) { throw "mysql client not found" }

Write-Host "[demo] reset trip appeal data via $mysql"
# PowerShell 管道会按系统代码页转码，中文会变成 ??。用 cmd 重定向按文件原始 UTF-8 字节喂给 mysql。
$mysqlCmd = "`"$mysql`" -h 127.0.0.1 -uanima -panima123 --protocol=tcp --default-character-set=utf8mb4 < `"$Sql`""
cmd.exe /c $mysqlCmd
if ($LASTEXITCODE -ne 0) { throw "mysql reset failed, exit=$LASTEXITCODE" }
Write-Host "[demo] ready. 对 senses 说：刚才那单被扣了违约金，帮我申诉"

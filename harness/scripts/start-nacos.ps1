$ErrorActionPreference = "Stop"
$nacosHome = [Environment]::GetEnvironmentVariable("NACOS_HOME", "User")
if (-not $nacosHome) { $nacosHome = "C:\Tools\nacos\extract\nacos" }
$startup = Join-Path $nacosHome "bin\startup.cmd"
if (-not (Test-Path $startup)) { throw "Nacos not found at $startup. Download from https://download.nacos.io/nacos-server/" }
function PortUp($p) {
  try { $c=New-Object Net.Sockets.TcpClient; $iar=$c.BeginConnect("127.0.0.1",$p,$null,$null); $ok=$iar.AsyncWaitHandle.WaitOne(400); $r=$ok -and $c.Connected; $c.Close(); return $r } catch { return $false }
}
if (PortUp 8848) { Write-Host "[nacos] already up on :8848"; exit 0 }
$env:JAVA_HOME = if ($env:JAVA_HOME) { $env:JAVA_HOME } else { "C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot" }
Start-Process -FilePath "cmd.exe" -ArgumentList "/c","startup.cmd -m standalone" -WorkingDirectory (Join-Path $nacosHome "bin") -WindowStyle Hidden
Write-Host "[nacos] starting..."
for ($i=1; $i -le 40; $i++) {
  if (PortUp 8848) { Write-Host "[nacos] ready http://127.0.0.1:8848/nacos (nacos/nacos)"; exit 0 }
  Start-Sleep 3
}
throw "[nacos] timeout waiting for :8848"
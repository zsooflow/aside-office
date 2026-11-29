# Start Aside Office on 127.0.0.1:8686 (relay의 windows\start.ps1 과 같은 방식)
param([switch]$Foreground)
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
Remove-Item env:PIP_PREFIX, env:PYTHONHOME, env:VIRTUAL_ENV, env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = "1"
$pf = Join-Path $root "windows\python-path.txt"
if (-not (Test-Path $pf)) { throw "Run windows\setup.ps1 first." }
$py = (Get-Content $pf -Raw).Trim()
$busy = Get-NetTCPConnection -State Listen -LocalPort 8686 -ErrorAction SilentlyContinue
if ($busy) { Write-Host "Aside Office already running (port 8686)."; exit 0 }
if ($Foreground) { & $py -X utf8 server.py; exit }
$log = Join-Path $env:USERPROFILE ".aside-office\server.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
if ((Test-Path $log) -and (Get-Item $log).Length -gt 20MB) { Move-Item $log "$log.old" -Force }
while ($true) {
    & $py -X utf8 server.py *>> $log
    "$(Get-Date -Format s) office exited (code $LASTEXITCODE), restarting in 5s" | Out-File $log -Append -Encoding utf8
    Start-Sleep -Seconds 5
}

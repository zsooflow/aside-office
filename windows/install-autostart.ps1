# Register (or -Remove) Aside Office to start hidden at Windows login (Startup folder shortcut, relay와 같은 방식).
param([switch]$Remove)
$root = Split-Path -Parent $PSScriptRoot
$ErrorActionPreference = "Stop"
$startup = [Environment]::GetFolderPath("Startup")
if (-not $startup) { $startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup" }
New-Item -ItemType Directory -Force $startup | Out-Null
$lnk = Join-Path $startup "aside-office.lnk"
if ($Remove) { Remove-Item $lnk -ErrorAction SilentlyContinue; Write-Host "Autostart removed."; exit 0 }
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$root\windows\start.ps1`""
$s.WorkingDirectory = $root
$s.WindowStyle = 7
$s.Save()
Write-Host "Autostart registered: $lnk"

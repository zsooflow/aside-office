# Aside Office Windows setup (relay의 windows\setup.ps1 과 같은 흐름, pip 설치 없음)
# Usage: powershell -ExecutionPolicy Bypass -File windows\setup.ps1 [-Python <python.exe>]
param([string]$Python = "")
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
Remove-Item env:PIP_PREFIX, env:PYTHONHOME, env:VIRTUAL_ENV, env:PYTHONPATH -ErrorAction SilentlyContinue
if (-not $Python) {
    $cands = @()
    $cands += (Get-Command python -ErrorAction SilentlyContinue).Source
    $cands += "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
    $cands += "$env:USERPROFILE\.aside\runtime\python\runtime\python.exe"   # Aside에 들어 있는 Python
    $cands += "C:\aside-relay\.venv\Scripts\python.exe"                      # relay 깔 때 만든 Python
    $Python = $cands | Where-Object { $_ -and (Test-Path $_) -and ($_ -notlike "*WindowsApps*") } | Select-Object -First 1
}
if (-not $Python) { throw "Python 3.9+ not found." }
Write-Host "Python: $Python"
Set-Content -Path (Join-Path $root "windows\python-path.txt") -Value $Python -Encoding utf8
$env:PYTHONUTF8 = "1"
& $Python -X utf8 scripts\setup.py
Write-Host "Setup done."

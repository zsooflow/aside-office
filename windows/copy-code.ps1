# Copy the Aside Office access code to the clipboard without printing it.
$f = Join-Path $env:USERPROFILE ".aside-office\token"
if (-not (Test-Path $f)) { throw "Code not found. Run windows\setup.ps1 first." }
(Get-Content $f -Raw).Trim() | Set-Clipboard
Write-Host "Access code copied. Paste it on the phone. Do not save it in chats."

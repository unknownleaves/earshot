# One-line installer:
#   powershell -c "irm https://raw.githubusercontent.com/unknownleaves/earshot/main/get.ps1 | iex"
$ErrorActionPreference = 'Stop'
$dest = Join-Path $env:LOCALAPPDATA 'Earshot'
$tmp = Join-Path $env:TEMP 'earshot_get'
Write-Host "Downloading Earshot to $dest ..."
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory $tmp | Out-Null
Invoke-WebRequest 'https://github.com/unknownleaves/earshot/archive/refs/heads/main.zip' -OutFile "$tmp\e.zip" -UseBasicParsing
Expand-Archive "$tmp\e.zip" $tmp -Force
New-Item -ItemType Directory $dest -Force | Out-Null
Copy-Item "$tmp\earshot-main\*" $dest -Recurse -Force
Start-Process -FilePath (Join-Path $dest 'Install.bat') -WorkingDirectory $dest -Wait

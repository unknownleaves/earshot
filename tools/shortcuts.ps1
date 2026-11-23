param([string]$AppDir)
$AppDir = (Resolve-Path $AppDir).Path
$ws = New-Object -ComObject WScript.Shell
$targets = @(
  [Environment]::GetFolderPath('Desktop'),
  [Environment]::GetFolderPath('Programs')
)
foreach ($dir in $targets) {
  # remove the old "Scribe" shortcut from earlier versions
  $old = Join-Path $dir 'Scribe.lnk'
  if (Test-Path $old) { Remove-Item $old -Force }
  $s = $ws.CreateShortcut((Join-Path $dir 'Earshot.lnk'))
  $s.TargetPath = Join-Path $AppDir 'Earshot.bat'
  $s.WorkingDirectory = $AppDir
  $s.WindowStyle = 7
  $s.IconLocation = (Join-Path $AppDir 'earshot.ico') + ',0'
  $s.Description = 'Earshot - private AI transcription'
  $s.Save()
}
Write-Host 'Shortcuts created.'

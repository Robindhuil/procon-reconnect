# Called by install.bat and uninstall.bat. Needs no administrator rights itself.
param([switch]$Uninstall)
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$pythonw = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'procon-reconnect.lnk'

function Stop-Guard {
  Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*-m procon_reconnect*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Uninstall) {
  Stop-Guard
  if (Test-Path -LiteralPath $python) { & $python -m procon_reconnect unhide }
  if (Test-Path -LiteralPath $shortcut) { Remove-Item -LiteralPath $shortcut }
  Write-Host 'Stopped. It will not start with Windows any more.'
  Write-Host 'You can now delete this folder and %LOCALAPPDATA%\procon-reconnect.'
  Write-Host 'ViGEmBus and HidHide stay installed. Remove them in Windows Settings if nothing else uses them.'
  exit 0
}

if (-not (Test-Path -LiteralPath $python)) {
  Write-Host 'Creating a private Python environment...'
  if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv .venv }
  elseif (Get-Command python -ErrorAction SilentlyContinue) { python -m venv .venv }
  if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Python 3.11 or newer was not found. Get it from https://www.python.org/downloads/'
    exit 1
  }
}
Write-Host 'Installing packages. Windows may ask to install the ViGEmBus driver...'
& $python -m pip install --disable-pip-version-check -q -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host 'Installing the packages failed, see above.'; exit 1 }

Stop-Guard
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$link.TargetPath = $pythonw
$link.Arguments = '-m procon_reconnect'
$link.WorkingDirectory = $PSScriptRoot
$link.Description = 'Reconnects a Switch Pro style controller'
$link.Save()
Start-Process -FilePath $pythonw -ArgumentList $link.Arguments -WorkingDirectory $PSScriptRoot
Write-Host 'Running, and it will start with Windows.'
Write-Host 'Hold Home on the controller until its lights blink fast.'

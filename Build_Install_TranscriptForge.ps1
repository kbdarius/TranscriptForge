param([switch]$InstallOnly)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$install = Join-Path $env:LOCALAPPDATA 'Programs\TranscriptForge'
$menu = [Environment]::GetFolderPath('Programs')
$versionLine = Get-Content -LiteralPath 'transcriptforge\version.py' -Raw
if ($versionLine -notmatch '(?m)^__version__\s*=\s*"(\d+\.\d+\.\d+)"') { throw 'Cannot read app version.' }
$current = [version]$Matches[1]
$name = "TranscriptForge v$current"
$exe = Join-Path $install "$name.exe"
$built = Join-Path $PSScriptRoot "dist\$name.exe"

function Assert-TranscriptForgeClosed {
    if (Get-Process -Name 'TranscriptForge','TranscriptForge v*' -ErrorAction SilentlyContinue) {
        throw 'Close TranscriptForge and run the updater again. No running app was stopped.'
    }
}

Assert-TranscriptForgeClosed
if (!$InstallOnly) {
    Write-Host "Building $name..."
    $python = Join-Path $PSScriptRoot '.build-venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python)) {
        if (Get-Command py.exe -ErrorAction SilentlyContinue) {
            & py.exe -3.11 -m venv .build-venv
            if ($LASTEXITCODE -ne 0) { & py.exe -3 -m venv .build-venv }
        } elseif (Get-Command python.exe -ErrorAction SilentlyContinue) {
            & python.exe -m venv .build-venv
        } else {
            throw 'Run Setup_TranscriptForge.bat to install Python, then retry.'
        }
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python build environment.' }
    }
    & $python -c "import sys, tkinter; sys.exit(0 if sys.version_info >= (3,11) and sys.prefix != sys.base_prefix else 1)"
    if ($LASTEXITCODE -ne 0) { throw 'The build environment needs Python 3.11 or newer with Tkinter.' }
    & $python -c "from transcriptforge.setup_wizard import prepare_build_environment; prepare_build_environment()"
    if ($LASTEXITCODE -ne 0) { throw 'Runtime check failed. Installed app unchanged.' }
    & $python -m PyInstaller --noconfirm TranscriptForge.spec
    if ($LASTEXITCODE -ne 0) { throw 'Build failed. Installation unchanged.' }
}
if (!(Test-Path -LiteralPath $built -PathType Leaf)) { throw "Missing build: $built" }
Assert-TranscriptForgeClosed
[void][IO.Directory]::CreateDirectory($install)
Copy-Item -LiteralPath $built -Destination $exe -Force
Copy-Item -LiteralPath 'assets\TranscriptForge.ico' -Destination $install -Force
Write-Host "Starting $name. Waiting for its window before removing older versions..."
$launcher = Start-Process -FilePath $exe -WorkingDirectory $install -PassThru
$deadline = (Get-Date).AddMinutes(5)
do {
    Start-Sleep -Seconds 2
    $window = Get-Process -Name $name -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $exe -and $_.MainWindowTitle -eq $name -and $_.Responding }
    if ($window) { break }
    if ($launcher.HasExited) { throw 'Startup failed. Older versions retained.' }
} while ((Get-Date) -lt $deadline)
if (!$window) { throw 'Could not confirm the new window. Older versions retained.' }

$shell = New-Object -ComObject WScript.Shell
$shortcut = Join-Path $menu 'TranscriptForge.lnk'
$link = $shell.CreateShortcut($shortcut)
$link.TargetPath = $exe
$link.Arguments = ''
$link.WorkingDirectory = $install
$link.IconLocation = (Join-Path $install 'TranscriptForge.ico') + ',0'
$link.Save()
if ($shell.CreateShortcut($shortcut).TargetPath -ne $exe) { throw 'Shortcut update failed.' }

Add-Type -AssemblyName Microsoft.VisualBasic
function Move-OldReleaseToRecycleBin($item) {
    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($item.FullName, 'OnlyErrorDialogs', 'SendToRecycleBin')
    Write-Host "Recycled $($item.Name)"
}
foreach ($item in Get-ChildItem -LiteralPath $menu -File -Filter 'TranscriptForge v*.lnk') {
    if ($item.BaseName -match '^TranscriptForge v(\d+\.\d+\.\d+)$' -and [version]$Matches[1] -lt $current) {
        $target = Join-Path $install ($item.BaseName + '.exe')
        if ($shell.CreateShortcut($item.FullName).TargetPath -eq $target) { Move-OldReleaseToRecycleBin $item }
    }
}
foreach ($item in Get-ChildItem -LiteralPath $install -File -Filter 'TranscriptForge v*.exe') {
    if ($item.BaseName -match '^TranscriptForge v(\d+\.\d+\.\d+)$' -and [version]$Matches[1] -lt $current) {
        Move-OldReleaseToRecycleBin $item
    }
}
Write-Host "$name is installed and open."

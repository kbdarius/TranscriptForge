@echo off
setlocal EnableExtensions
cd /d "%~dp0" || exit /b 1
set "INSTALL_MODE="
if /i "%~1"=="-InstallOnly" set "INSTALL_MODE=-InstallOnly"
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Build_Install_TranscriptForge.ps1" %INSTALL_MODE%
if errorlevel 1 (
    echo Update failed. See the message above.
    pause
    exit /b 1
)
exit /b 0

@echo off
setlocal EnableExtensions
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Build_Install_TranscriptForge.ps1"
if errorlevel 1 (
    echo Update failed. See the message above.
    pause
    exit /b 1
)
exit /b 0

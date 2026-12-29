@echo off
setlocal
cd /d "%~dp0"
title Sales Analysis - Installer

if not exist "installer\install-windows.ps1" (
    echo.
    echo  The installer files were not found next to this file.
    echo.
    echo  If you opened this from inside the ZIP file, please close this window,
    echo  right-click the ZIP file, choose "Extract All..." and then run
    echo  Install-Windows.bat from the new folder.
    echo.
    pause
    exit /b 1
)

REM Files that come from a downloaded ZIP can be "blocked" by Windows - unblock them first.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -Recurse -File | Unblock-File" >nul 2>&1

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install-windows.ps1" %*
exit /b %errorlevel%

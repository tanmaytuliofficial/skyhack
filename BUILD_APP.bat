@echo off
setlocal
title BUDDY by HackLab - Build Desktop App
cd /d "%~dp0"
set "ROOT=%CD%"

echo Creating Desktop and Start Menu app shortcuts for BUDDY...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ico='%ROOT%\pc\static\buddy_logo.ico'; $w=New-Object -ComObject WScript.Shell; foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { $lnk=Join-Path $dir 'BUDDY.lnk'; $s=$w.CreateShortcut($lnk); $s.TargetPath='powershell.exe'; $s.Arguments='-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"%ROOT%\LAUNCH_BUDDY.ps1\"'; $s.WorkingDirectory='%ROOT%'; if (Test-Path $ico) { $s.IconLocation=$ico }; $s.Description='Launch BUDDY by HackLab'; $s.Save(); Write-Host ('Created: ' + $lnk) }"

echo.
echo Done! Double-click "BUDDY" on your Desktop or search "BUDDY" in Start Menu.
if /i not "%~1"=="--no-pause" pause
endlocal

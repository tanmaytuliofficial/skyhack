@echo off
title BUDDY by HackLab - Reset Name & API Keys
cd /d "%~dp0"
if exist ".env" (
    del /q ".env"
    echo Cleared old .env settings.
)
call "%~dp0INSTALL_BUDDY.bat"

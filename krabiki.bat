@echo off
rem krabiki launcher for Windows (double-click): runs krabiki.ps1 via PowerShell.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0krabiki.ps1" %*
if errorlevel 1 pause

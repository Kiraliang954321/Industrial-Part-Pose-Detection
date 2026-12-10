@echo off
pwsh.exe -NoProfile -STA -File "%~dp0arm_hold_console.ps1"
if errorlevel 1 pause

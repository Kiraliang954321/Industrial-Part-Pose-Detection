@echo off
pwsh.exe -NoProfile -STA -File "%~dp0arm_console_v3.ps1"
if errorlevel 1 pause

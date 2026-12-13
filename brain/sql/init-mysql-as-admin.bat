@echo off
:: Right-click this file -> Run as administrator
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_win_elevated.ps1"
echo.
echo Exit code: %ERRORLEVEL%
echo Log: %~dp0_win_bootstrap.log
type "%~dp0_win_bootstrap.log"
pause

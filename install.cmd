@echo off
rem Double-click to install JARVIS. Runs install.ps1 (see that file for details).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause

@echo off
rem Run without Docker: double-click, or run.cmd [-Check ^| -Install ^| -Uninstall]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*

@echo off
rem Starts Ajan Ofisi and opens the status panel (double-click).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0baslat.ps1" %*
if errorlevel 1 pause

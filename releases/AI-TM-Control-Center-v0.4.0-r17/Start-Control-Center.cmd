@echo off
cd /d "%~dp0"
py -B control_center.py %*
if errorlevel 1 pause

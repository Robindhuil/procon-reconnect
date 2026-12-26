@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m procon_reconnect add
pause

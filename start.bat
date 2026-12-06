@echo off
rem Starts Deskhand without a console window. Logs: logs\deskhand.log
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m app.main

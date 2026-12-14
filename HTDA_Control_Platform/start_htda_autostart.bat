@echo off
REM Unattended start: dashboard + pump, no browser popup.
REM Use this from Task Scheduler (At log on), or the Windows Startup folder.
cd /d "%~dp0"
set HTDA_UI_OPEN_BROWSER=0
python run_htda.py

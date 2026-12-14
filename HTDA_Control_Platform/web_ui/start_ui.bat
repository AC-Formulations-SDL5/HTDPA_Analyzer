@echo off
REM HTDA flow dashboard (PC-hosted UI + ESP API proxy)
cd /d "%~dp0.."
python web_ui\server.py
pause

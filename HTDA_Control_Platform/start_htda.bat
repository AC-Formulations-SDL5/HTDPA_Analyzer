@echo off
REM Start dashboard (localhost:8765) and syringe-pump controller together.
REM For unattended login (no browser), use start_htda_autostart.bat instead.
cd /d "%~dp0"
python run_htda.py
echo.
pause

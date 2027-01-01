@echo off
cd /d "%~dp0"
if not exist final_demo_bot_group_v9_final_railway.py (
  echo STOP: Copy the CURRENT Main Bot Python file from GitHub to this folder first.
  pause
  exit /b 1
)
py install_button_export.py final_demo_bot_group_v9_final_railway.py
pause

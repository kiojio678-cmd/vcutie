@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py install_permanent_video_post.py
) else (
  python install_permanent_video_post.py
)
if errorlevel 1 echo STOP: No safe installation. Review message above.
pause

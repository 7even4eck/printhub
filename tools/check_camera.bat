@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
echo Preparing (first run may take a few minutes)...
python -m pip install --quiet --disable-pip-version-check aiortc pillow
python check_camera.py
echo.
pause

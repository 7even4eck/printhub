@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
echo Preparing...
python -m pip install --quiet --disable-pip-version-check websockets
python check_network.py
echo.
pause

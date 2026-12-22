@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
python -m pip install --quiet --disable-pip-version-check paho-mqtt cryptography
python check_anycubic.py
echo.
pause

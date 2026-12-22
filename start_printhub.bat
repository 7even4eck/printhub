@echo off
chcp 65001 >nul
cd /d "%~dp0app"
echo PrintHub: проверяю компоненты (первый запуск может занять пару минут)...
python -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Не удалось установить компоненты. Проверьте, что установлен Python и есть интернет.
  pause
  exit /b 1
)
start "" pythonw -m printhub
if errorlevel 1 python -m printhub

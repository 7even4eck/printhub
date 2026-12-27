@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo PrintHub: скачиваю последнюю версию с GitHub...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $t=Join-Path $env:TEMP 'printhub_update'; if(Test-Path $t){Remove-Item $t -Recurse -Force}; New-Item -ItemType Directory $t | Out-Null; Invoke-WebRequest 'https://github.com/7even4eck/printhub/archive/refs/heads/main.zip' -OutFile (Join-Path $t 'main.zip'); Expand-Archive (Join-Path $t 'main.zip') $t; $src=Join-Path $t 'printhub-main'; foreach($d in 'app\printhub','app\assets'){ if((Test-Path (Join-Path $src $d)) -and (Test-Path $d)){Remove-Item $d -Recurse -Force} }; Copy-Item (Join-Path $src '*') '.' -Recurse -Force; Remove-Item $t -Recurse -Force"
if errorlevel 1 (echo Не получилось обновить. Проверьте интернет.) else (echo Готово! Запускайте start_printhub.bat)
pause

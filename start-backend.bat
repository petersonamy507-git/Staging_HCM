
@echo off
title FlowHCM Backend

set "ROOT=C:\Users\Administrator\Desktop\flowhcm"

if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"

cd /d "%ROOT%\backend"

:restart
echo [%date% %time%] Starting Backend >> "%ROOT%\logs\backend.log"

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 >> "%ROOT%\logs\backend.log" 2>&1

echo [%date% %time%] Backend stopped. Restarting in 10 seconds... >> "%ROOT%\logs\backend.log"

powershell.exe -NoProfile -Command "Start-Sleep -Seconds 10"
goto restart

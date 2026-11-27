@echo off
title FlowHCM Frontend

set "ROOT=C:\Users\Administrator\Desktop\flowhcm"

if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"

cd /d "%ROOT%"

:restart
echo [%date% %time%] Starting Frontend >> "%ROOT%\logs\frontend.log"

call npm.cmd run dev >> "%ROOT%\logs\frontend.log" 2>&1

echo [%date% %time%] Frontend stopped. Restarting in 10 seconds... >> "%ROOT%\logs\frontend.log"

powershell.exe -NoProfile -Command "Start-Sleep -Seconds 10"
goto restart
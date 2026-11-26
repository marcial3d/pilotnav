@echo off
rem Starts the PilotNav bridge: reads the Pilot Pro (USB or Bluetooth) and feeds Blender.
rem Leave this window open while you work; close it to stop.
title PilotNav bridge
set "PY=%USERPROFILE%\.pilotnav\venv\Scripts\python.exe"
if not exist "%PY%" (
    echo The PilotNav Python environment is missing: %PY%
    echo Create it once with Blender's Python, for example:
    echo   "C:\Program Files\Blender Foundation\Blender 5.2\5.2\python\bin\python.exe" -m venv "%USERPROFILE%\.pilotnav\venv"
    echo   "%PY%" -m pip install hidapi bleak
    pause
    exit /b 1
)
"%PY%" "%~dp0bridge\pilot_bridge.py" %*
pause

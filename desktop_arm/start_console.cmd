@echo off
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src"
set "OMP_NUM_THREADS=2"
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -m yolo_conveyor.arm_station.web --port 8787 --data "runs/arm-station/unified" --open %*
set "STATION_RESULT=%ERRORLEVEL%"
if not "%STATION_RESULT%"=="0" if "%~1"=="" pause
exit /b %STATION_RESULT%

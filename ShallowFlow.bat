@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run Start.bat first and load at least three BTCUSDT archive days.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m shallowflow %*
if errorlevel 1 (
    echo Simulation failed. See the error above.
    pause
    exit /b 1
)
echo Open ShallowFlow.html in the results folder printed above.
pause

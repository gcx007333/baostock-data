@echo off
setlocal enabledelayedexpansion

set FLAG_DIR=D:\projects\Baostock-data\shared\flags
set MAX_WAIT=7200
set WAITED=0

:wait_loop
if exist %FLAG_DIR%\daily_compute_done.flag (
    echo [OK] Daily indicators completed
    exit /b 0
)
if exist %FLAG_DIR%\weekly_compute_done.flag (
    echo [OK] Weekly indicators completed
    exit /b 0
)
if %WAITED% geq %MAX_WAIT% (
    echo [WARNING] Timeout waiting for indicators
    exit /b 1
)
timeout /t 10 /nobreak >nul
set /a WAITED+=10
goto wait_loop
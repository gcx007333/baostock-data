@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

REM ========== 激活trading conda环境 ==========
call C:\ProgramData\anaconda3\Scripts\activate.bat trading
if %errorlevel% neq 0 (
    echo ❌ 无法激活trading环境，请检查conda路径
    pause
    exit /b 1
)
echo ✅ 已激活trading环境

set PROJECT_DIR=D:\projects\Baostock-data
set SHARED_DIR=%PROJECT_DIR%\shared
set FLAG_DIR=%SHARED_DIR%\flags
set LOG_DIR=%SHARED_DIR%\logs

if not exist %LOG_DIR% mkdir %LOG_DIR%
if not exist %FLAG_DIR% mkdir %FLAG_DIR%

REM 设置控制台编码为 UTF-8
chcp 65001 >nul

REM 获取今天的日期
for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
set LOG_FILE=%LOG_DIR%\windows_%TODAY%.log

REM 计算各频率回溯日期
for /f %%i in ('powershell -Command "(Get-Date).AddDays(-84).ToString('yyyy-MM-dd')"') do set DAILY_START=%%i
for /f %%i in ('powershell -Command "(Get-Date).AddDays(-420).ToString('yyyy-MM-dd')"') do set WEEKLY_START=%%i
for /f %%i in ('powershell -Command "(Get-Date).AddDays(-1820).ToString('yyyy-MM-dd')"') do set MONTHLY_START=%%i

echo ========================================
echo   Baostock Data Download ^& Compute Script
echo ========================================
echo Start Time: %date% %time%
echo Log File: %LOG_FILE%
echo Daily Start: %DAILY_START%
echo Weekly Start: %WEEKLY_START%
echo Monthly Start: %MONTHLY_START%
echo ========================================
echo.

REM 清理旧的标记文件
del /q %FLAG_DIR%\*.flag 2>nul

cd /d %PROJECT_DIR%

REM ========== 第零步：更新股票基本信息表 ==========
call :log "========================================"
call :log "[0/7] Updating stock basic info..."
call :log "[0/7] Start stock basic update at %date% %time%"

python scripts\update_stock_basic.py
if %errorlevel% equ 0 (
    call :log "[OK] Stock basic update completed"
) else (
    call :log "[WARNING] Stock basic update failed, continuing..."
)
echo.

REM ========== 第一步：下载日K线 ==========
call :log "========================================"
call :log "[1/7] Downloading daily K-line data..."
call :log "[1/7] Start daily download at %date% %time%"

python scripts\download_kline_parallel.py --all-stocks --frequency d --mode incremental --groups 6
if %errorlevel% equ 0 (
    echo Daily download completed > %FLAG_DIR%\daily_done.flag
    call :log "[OK] Daily download completed"
) else (
    echo Daily download failed > %FLAG_DIR%\daily_failed.flag
    call :log "[ERROR] Daily download failed"
    goto error
)

REM ---- 启动日线指标计算（后台并行运行）----
call :log "========================================"
call :log "[Compute-d] Starting daily indicators calculation in background..."
call :log "[Compute-d] Start date: %DAILY_START%"

set DAILY_BAT=%TEMP%\compute_daily.bat
(
    echo @echo off
    echo chcp 65001 ^>nul
    echo call C:\ProgramData\anaconda3\Scripts\activate.bat trading
    echo cd /d %PROJECT_DIR%
    echo echo [MA-d] Computing daily MA... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency d --indicator ma --start-date %DAILY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [MACD-d] Computing daily MACD... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency d --indicator macd --start-date %DAILY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [RSI-d] Computing daily RSI... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency d --indicator rsi --start-date %DAILY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [OK] Daily indicators completed >> %LOG_FILE% 2^>^&1
    echo echo Daily compute done ^> %FLAG_DIR%\daily_compute_done.flag
) > %DAILY_BAT%

start "Daily_Indicators" /MIN cmd /c %DAILY_BAT%
call :log "[Compute-d] Daily indicators started in background (PID tracking via flag file)"
echo.

REM ========== 第二步：下载周K线（与日线计算并行）==========
call :log "========================================"
call :log "[2/7] Downloading weekly K-line data..."
call :log "[2/7] Start weekly download at %date% %time%"

python scripts\download_kline_parallel.py --all-stocks --frequency w --mode incremental --groups 6
if %errorlevel% equ 0 (
    echo Weekly download completed > %FLAG_DIR%\weekly_done.flag
    call :log "[OK] Weekly download completed"
) else (
    echo Weekly download failed > %FLAG_DIR%\weekly_failed.flag
    call :log "[ERROR] Weekly download failed"
    goto error
)

REM ---- 启动周线指标计算（后台并行运行）----
call :log "========================================"
call :log "[Compute-w] Starting weekly indicators calculation in background..."
call :log "[Compute-w] Start date: %WEEKLY_START%"

set WEEKLY_BAT=%TEMP%\compute_weekly.bat
(
    echo @echo off
    echo chcp 65001 ^>nul
    echo call C:\ProgramData\anaconda3\Scripts\activate.bat trading
    echo cd /d %PROJECT_DIR%
    echo echo [MA-w] Computing weekly MA... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency w --indicator ma --start-date %WEEKLY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [MACD-w] Computing weekly MACD... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency w --indicator macd --start-date %WEEKLY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [RSI-w] Computing weekly RSI... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency w --indicator rsi --start-date %WEEKLY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [OK] Weekly indicators completed >> %LOG_FILE% 2^>^&1
    echo echo Weekly compute done ^> %FLAG_DIR%\weekly_compute_done.flag
) > %WEEKLY_BAT%

start "Weekly_Indicators" /MIN cmd /c %WEEKLY_BAT%
call :log "[Compute-w] Weekly indicators started in background"
echo.

REM ========== 第三步：下载月K线（与周线计算并行）==========
call :log "========================================"
call :log "[3/7] Downloading monthly K-line data..."
call :log "[3/7] Start monthly download at %date% %time%"

python scripts\download_kline_parallel.py --all-stocks --frequency m --mode incremental --groups 6
if %errorlevel% equ 0 (
    echo Monthly download completed > %FLAG_DIR%\monthly_done.flag
    call :log "[OK] Monthly download completed"
) else (
    echo Monthly download failed > %FLAG_DIR%\monthly_failed.flag
    call :log "[ERROR] Monthly download failed"
    goto error
)

REM ---- 启动月线指标计算（后台并行运行）----
call :log "========================================"
call :log "[Compute-m] Starting monthly indicators calculation in background..."
call :log "[Compute-m] Start date: %MONTHLY_START%"

set MONTHLY_BAT=%TEMP%\compute_monthly.bat
(
    echo @echo off
    echo chcp 65001 ^>nul
    echo call C:\ProgramData\anaconda3\Scripts\activate.bat trading
    echo cd /d %PROJECT_DIR%
    echo echo [MA-m] Computing monthly MA... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency m --indicator ma --start-date %MONTHLY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [MACD-m] Computing monthly MACD... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency m --indicator macd --start-date %MONTHLY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [RSI-m] Computing monthly RSI... >> %LOG_FILE% 2^>^&1
    echo python scripts\update_indicators.py --frequency m --indicator rsi --start-date %MONTHLY_START% --workers 4 >> %LOG_FILE% 2^>^&1
    echo echo [OK] Monthly indicators completed >> %LOG_FILE% 2^>^&1
    echo echo Monthly compute done ^> %FLAG_DIR%\monthly_compute_done.flag
) > %MONTHLY_BAT%

start "Monthly_Indicators" /MIN cmd /c %MONTHLY_BAT%
call :log "[Compute-m] Monthly indicators started in background"
echo.

REM ========== 第四步：下载资金流向数据 ==========
call :log "========================================"
call :log "[4/7] Downloading money flow data..."
python scripts\download_money_flow.py
if %errorlevel% equ 0 (
    call :log "[OK] Money flow download completed"
) else (
    call :log "[WARNING] Money flow download failed, continuing..."
)
echo.

REM ========== 第五步：更新20日收益率 ==========
call :log "========================================"
call :log "[5/7] Updating 20-day return..."
python scripts\update_ret_20d.py --start %TODAY% --end %TODAY%
if %errorlevel% equ 0 (
    call :log "[OK] 20-day return update completed"
) else (
    call :log "[WARNING] 20-day return update failed, continuing..."
)
echo.

REM ========== 第六步：更新每日市场快照 ==========
call :log "========================================"
call :log "[6/7] Updating daily market snapshot..."
python scripts\update_daily_spot.py
if %errorlevel% equ 0 (
    call :log "[OK] Market snapshot update completed"
) else (
    call :log "[WARNING] Market snapshot update failed, continuing..."
)
echo.

REM ========== 第七步：更新分红数据 ==========
call :log "========================================"
call :log "[7/7] Updating dividend data..."
python scripts\update_dividend_fhps.py
if %errorlevel% equ 0 (
    call :log "[OK] Dividend data update completed"
) else (
    call :log "[WARNING] Dividend data update failed, continuing..."
)
echo.

REM ========== 第8步：生成策略信号 ==========
call :log "========================================"
call :log "[8/8] Generating trading signals..."
call :log "[8/8] Start signal generation at %date% %time%"

REM 先等待日线指标计算完成（信号生成依赖日线MA）
call :log "[Signal] Waiting for daily indicators to finish..."
call %SHARED_DIR%\scripts\wait_for_indicator.bat

REM 调用信号生成脚本（新窗口，自动等待其完成后再继续）
set SIGNAL_BAT=%TEMP%\generate_signals.bat
(
    echo @echo off
    echo chcp 65001 ^>nul
    echo call %SHARED_DIR%\scripts\generate_all_signals.bat >> %LOG_FILE% 2^>^&1
    echo echo Signals done ^> %FLAG_DIR%\signals_done.flag
) > %SIGNAL_BAT%

start "Generate_Signals" /MIN cmd /c %SIGNAL_BAT%
call :log "[Signal] Signal generation started in background"
echo.

REM ========== 等待所有后台计算完成 ==========
call :log "========================================"
call :log "Waiting for background indicator calculations to finish..."

call :wait_for_flag %FLAG_DIR%\daily_compute_done.flag "Daily indicators"
call :wait_for_flag %FLAG_DIR%\weekly_compute_done.flag "Weekly indicators"
call :wait_for_flag %FLAG_DIR%\monthly_compute_done.flag "Monthly indicators"
call :wait_for_flag %FLAG_DIR%\signals_done.flag "Signal generation"

REM 清理临时批处理文件
del %DAILY_BAT% %WEEKLY_BAT% %MONTHLY_BAT% %SIGNAL_BAT% 2>nul

echo.
echo ========================================
echo [OK] All tasks completed!
echo End Time: %date% %time%
echo Log File: %LOG_FILE%
echo ========================================
echo.
pause
exit /b 0

REM ========== 错误处理 ==========
:error
echo.
echo ========================================
echo [ERROR] K-line download failed!
echo The script will continue with remaining tasks...
echo ========================================
echo.

REM 下载失败也继续执行其他更新
echo Continuing with money flow download...
python scripts\download_money_flow.py

echo Continuing with 20-day return update...
python scripts\update_ret_20d.py --start %TODAY% --end %TODAY%

echo Continuing with market snapshot update...
python scripts\update_daily_spot.py

echo Continuing with dividend data update...
python scripts\update_dividend_fhps.py

REM 尝试生成信号（如果日线指标已完成）
echo Attempting signal generation...
call %SHARED_DIR%\scripts\wait_for_indicator.bat
if exist %SHARED_DIR%\scripts\generate_all_signals.bat (
    set SIGNAL_BAT=%TEMP%\generate_signals.bat
    (
        echo @echo off
        echo chcp 65001 ^>nul
        echo call %SHARED_DIR%\scripts\generate_all_signals.bat >> %LOG_FILE% 2^>^&1
        echo echo Signals done ^> %FLAG_DIR%\signals_done.flag
    ) > %SIGNAL_BAT%
    start "Generate_Signals" /MIN cmd /c %SIGNAL_BAT%
)

REM 等待已启动的计算任务完成
if exist %DAILY_BAT% call :wait_for_flag %FLAG_DIR%\daily_compute_done.flag "Daily indicators"
if exist %WEEKLY_BAT% call :wait_for_flag %FLAG_DIR%\weekly_compute_done.flag "Weekly indicators"
if exist %MONTHLY_BAT% call :wait_for_flag %FLAG_DIR%\monthly_compute_done.flag "Monthly indicators"
if exist %SIGNAL_BAT% call :wait_for_flag %FLAG_DIR%\signals_done.flag "Signal generation"

del %DAILY_BAT% %WEEKLY_BAT% %MONTHLY_BAT% %SIGNAL_BAT% 2>nul

echo.
echo ========================================
echo [WARNING] Process completed with errors
echo End Time: %date% %time%
echo Log File: %LOG_FILE%
echo ========================================
echo.
pause
exit /b 1

REM ========== 日志函数 ==========
:log
echo %~1
echo %~1 >> %LOG_FILE% 2>&1
goto :eof

REM ========== 等待标志文件 ==========
:wait_for_flag
set FLAG_FILE=%~1
set TASK_NAME=%~2
set MAX_WAIT=7200
set WAITED=0

:wait_loop
if exist %FLAG_FILE% (
    call :log "[OK] %TASK_NAME% completed"
    del %FLAG_FILE%
    goto :eof
)
if %WAITED% geq %MAX_WAIT% (
    call :log "[WARNING] %TASK_NAME% timeout after %MAX_WAIT% seconds"
    goto :eof
)
timeout /t 10 /nobreak >nul
set /a WAITED+=10
goto wait_loop
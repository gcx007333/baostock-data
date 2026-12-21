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
set CHECKPOINT_DIR=%SHARED_DIR%\checkpoints

if not exist %LOG_DIR% mkdir %LOG_DIR%
if not exist %FLAG_DIR% mkdir %FLAG_DIR%
if not exist %CHECKPOINT_DIR% mkdir %CHECKPOINT_DIR%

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

REM ========== 检查是否有断点续传 ==========
set RESUME_STEP=0
if exist %CHECKPOINT_DIR%\current_step.txt (
    set /p RESUME_STEP=<%CHECKPOINT_DIR%\current_step.txt
    call :log "[RESUME] 检测到中断点，将从第 !RESUME_STEP! 步继续执行"
    call :log "[RESUME] 如需重新开始，请删除 %CHECKPOINT_DIR% 文件夹"
    echo.
)

REM 清理旧的标记文件（仅在非续传时执行）
if %RESUME_STEP% equ 0 (
    del /q %FLAG_DIR%\*.flag 2>nul
    del /q %CHECKPOINT_DIR%\*.txt 2>nul
)

cd /d %PROJECT_DIR%

REM ========== 第零步：更新股票基本信息表 ==========
if %RESUME_STEP% leq 0 (
    call :log "========================================"
    call :log "[0/7] Updating stock basic info..."
    call :log "[0/7] Start stock basic update at %date% %time%"
    
    echo 0 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\update_stock_basic.py
    if %errorlevel% equ 0 (
        call :log "[OK] Stock basic update completed"
    ) else (
        call :log "[WARNING] Stock basic update failed, continuing..."
    )
    echo.
)

REM ========== 第一步：下载日K线 ==========
if %RESUME_STEP% leq 1 (
    call :log "========================================"
    call :log "[1/7] Downloading daily K-line data..."
    call :log "[1/7] Start daily download at %date% %time%"
    
    echo 1 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\download_kline_parallel.py --all-stocks --frequency d --mode incremental --groups 6
    if %errorlevel% equ 0 (
        echo Daily download completed > %FLAG_DIR%\daily_done.flag
        call :log "[OK] Daily download completed"
    ) else (
        echo Daily download failed > %FLAG_DIR%\daily_failed.flag
        call :log "[ERROR] Daily download failed"
        goto error
    )
    echo.
)

REM ========== 日线指标计算（串行） ==========
if %RESUME_STEP% leq 2 (
    call :log "========================================"
    call :log "[Compute-d] Computing daily indicators..."
    call :log "[Compute-d] Start date: %DAILY_START%"
    
    echo 2 > %CHECKPOINT_DIR%\current_step.txt
    
    call :log "[MA-d] Computing daily MA..."
    python scripts\update_indicators.py --frequency d --indicator ma --start-date %DAILY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Daily MA calculation may have issues, continuing..."
    )
    
    call :log "[MACD-d] Computing daily MACD..."
    python scripts\update_indicators.py --frequency d --indicator macd --start-date %DAILY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Daily MACD calculation may have issues, continuing..."
    )
    
    call :log "[RSI-d] Computing daily RSI..."
    python scripts\update_indicators.py --frequency d --indicator rsi --start-date %DAILY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Daily RSI calculation may have issues, continuing..."
    )
    
    echo Daily compute done > %FLAG_DIR%\daily_compute_done.flag
    call :log "[OK] Daily indicators completed"
    echo.
)

REM ========== 第二步：下载周K线 ==========
if %RESUME_STEP% leq 3 (
    call :log "========================================"
    call :log "[2/7] Downloading weekly K-line data..."
    call :log "[2/7] Start weekly download at %date% %time%"
    
    echo 3 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\download_kline_parallel.py --all-stocks --frequency w --mode incremental --groups 6
    if %errorlevel% equ 0 (
        echo Weekly download completed > %FLAG_DIR%\weekly_done.flag
        call :log "[OK] Weekly download completed"
    ) else (
        echo Weekly download failed > %FLAG_DIR%\weekly_failed.flag
        call :log "[ERROR] Weekly download failed"
        goto error
    )
    echo.
)

REM ========== 周线指标计算（串行） ==========
if %RESUME_STEP% leq 4 (
    call :log "========================================"
    call :log "[Compute-w] Computing weekly indicators..."
    call :log "[Compute-w] Start date: %WEEKLY_START%"
    
    echo 4 > %CHECKPOINT_DIR%\current_step.txt
    
    call :log "[MA-w] Computing weekly MA..."
    python scripts\update_indicators.py --frequency w --indicator ma --start-date %WEEKLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Weekly MA calculation may have issues, continuing..."
    )
    
    call :log "[MACD-w] Computing weekly MACD..."
    python scripts\update_indicators.py --frequency w --indicator macd --start-date %WEEKLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Weekly MACD calculation may have issues, continuing..."
    )
    
    call :log "[RSI-w] Computing weekly RSI..."
    python scripts\update_indicators.py --frequency w --indicator rsi --start-date %WEEKLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Weekly RSI calculation may have issues, continuing..."
    )
    
    echo Weekly compute done > %FLAG_DIR%\weekly_compute_done.flag
    call :log "[OK] Weekly indicators completed"
    echo.
)

REM ========== 第三步：下载月K线 ==========
if %RESUME_STEP% leq 5 (
    call :log "========================================"
    call :log "[3/7] Downloading monthly K-line data..."
    call :log "[3/7] Start monthly download at %date% %time%"
    
    echo 5 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\download_kline_parallel.py --all-stocks --frequency m --mode incremental --groups 6
    if %errorlevel% equ 0 (
        echo Monthly download completed > %FLAG_DIR%\monthly_done.flag
        call :log "[OK] Monthly download completed"
    ) else (
        echo Monthly download failed > %FLAG_DIR%\monthly_failed.flag
        call :log "[ERROR] Monthly download failed"
        goto error
    )
    echo.
)

REM ========== 月线指标计算（串行） ==========
if %RESUME_STEP% leq 6 (
    call :log "========================================"
    call :log "[Compute-m] Computing monthly indicators..."
    call :log "[Compute-m] Start date: %MONTHLY_START%"
    
    echo 6 > %CHECKPOINT_DIR%\current_step.txt
    
    call :log "[MA-m] Computing monthly MA..."
    python scripts\update_indicators.py --frequency m --indicator ma --start-date %MONTHLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Monthly MA calculation may have issues, continuing..."
    )
    
    call :log "[MACD-m] Computing monthly MACD..."
    python scripts\update_indicators.py --frequency m --indicator macd --start-date %MONTHLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Monthly MACD calculation may have issues, continuing..."
    )
    
    call :log "[RSI-m] Computing monthly RSI..."
    python scripts\update_indicators.py --frequency m --indicator rsi --start-date %MONTHLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Monthly RSI calculation may have issues, continuing..."
    )
    
    echo Monthly compute done > %FLAG_DIR%\monthly_compute_done.flag
    call :log "[OK] Monthly indicators completed"
    echo.
)

REM ========== 第四步：下载资金流向数据 ==========
if %RESUME_STEP% leq 7 (
    call :log "========================================"
    call :log "[4/7] Downloading money flow data..."
    
    echo 7 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\download_money_flow.py
    if %errorlevel% equ 0 (
        call :log "[OK] Money flow download completed"
    ) else (
        call :log "[WARNING] Money flow download failed, continuing..."
    )
    echo.
)

REM ========== 第五步：更新20日收益率 ==========
if %RESUME_STEP% leq 8 (
    call :log "========================================"
    call :log "[5/7] Updating 20-day return..."
    
    echo 8 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\update_ret_20d.py --start %TODAY% --end %TODAY%
    if %errorlevel% equ 0 (
        call :log "[OK] 20-day return update completed"
    ) else (
        call :log "[WARNING] 20-day return update failed, continuing..."
    )
    echo.
)

REM ========== 第六步：更新每日市场快照 ==========
if %RESUME_STEP% leq 9 (
    call :log "========================================"
    call :log "[6/7] Updating daily market snapshot..."
    
    echo 9 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\update_daily_spot.py
    if %errorlevel% equ 0 (
        call :log "[OK] Market snapshot update completed"
    ) else (
        call :log "[WARNING] Market snapshot update failed, continuing..."
    )
    echo.
)

REM ========== 第七步：更新分红数据 ==========
if %RESUME_STEP% leq 10 (
    call :log "========================================"
    call :log "[7/7] Updating dividend data..."
    
    echo 10 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\update_dividend_fhps.py
    if %errorlevel% equ 0 (
        call :log "[OK] Dividend data update completed"
    ) else (
        call :log "[WARNING] Dividend data update failed, continuing..."
    )
    echo.
)

REM ========== 第8步：生成策略信号 ==========
if %RESUME_STEP% leq 11 (
    call :log "========================================"
    call :log "[8/8] Generating trading signals..."
    call :log "[8/8] Start signal generation at %date% %time%"
    
    echo 11 > %CHECKPOINT_DIR%\current_step.txt
    
    REM 检查日线指标是否完成
    if not exist %FLAG_DIR%\daily_compute_done.flag (
        call :log "[WARNING] Daily indicators not completed, attempting signal generation anyway..."
    )
    
    REM 直接调用信号生成脚本
    if exist %SHARED_DIR%\scripts\generate_all_signals.bat (
        call %SHARED_DIR%\scripts\generate_all_signals.bat
        if %errorlevel% equ 0 (
            echo Signals done > %FLAG_DIR%\signals_done.flag
            call :log "[OK] Signal generation completed"
        ) else (
            call :log "[WARNING] Signal generation may have issues, continuing..."
        )
    ) else (
        call :log "[WARNING] Signal generation script not found"
    )
    echo.
)

REM ========== 所有任务完成 ==========
call :log "========================================"
call :log "[OK] All tasks completed!"
call :log "End Time: %date% %time%"
call :log "Log File: %LOG_FILE%"
call :log "========================================"

REM 清理断点续传标记
del %CHECKPOINT_DIR%\current_step.txt 2>nul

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
echo 当前中断点: 步骤已保存，重新运行脚本将从断点继续
echo 如需完全重启，请删除 %CHECKPOINT_DIR% 文件夹
echo ========================================
echo.

REM 继续执行其他任务（但标记为错误状态）
if %RESUME_STEP% leq 7 (
    echo Continuing with money flow download...
    python scripts\download_money_flow.py
)

if %RESUME_STEP% leq 8 (
    echo Continuing with 20-day return update...
    python scripts\update_ret_20d.py --start %TODAY% --end %TODAY%
)

if %RESUME_STEP% leq 9 (
    echo Continuing with market snapshot update...
    python scripts\update_daily_spot.py
)

if %RESUME_STEP% leq 10 (
    echo Continuing with dividend data update...
    python scripts\update_dividend_fhps.py
)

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
echo %~1 >> %LOG_FILE%
goto :eof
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
echo   串行版本: A-B-C-D-E 顺序执行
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

REM ##############################################
REM #  Step 0: 更新股票基本信息
REM ##############################################
if %RESUME_STEP% leq 0 (
    call :log "========================================"
    call :log "[Step 0/6] Updating stock basic info..."
    call :log "[Step 0/6] Start: %date% %time%"
    
    echo 0 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\update_stock_basic.py
    if %errorlevel% equ 0 (
        call :log "[OK] Stock basic update completed"
    ) else (
        call :log "[WARNING] Stock basic update failed, continuing..."
    )
    echo.
)

REM ##############################################
REM #  Step 1: 下载日K线
REM ##############################################
if %RESUME_STEP% leq 1 (
    call :log "========================================"
    call :log "[Step 1/6] Downloading daily K-line..."
    call :log "[Step 1/6] Start: %date% %time%"
    
    echo 1 > %CHECKPOINT_DIR%\current_step.txt
    
    python scripts\download_kline_parallel.py --all-stocks --frequency d --mode incremental --groups 1
    if %errorlevel% equ 0 (
        call :log "[OK] Daily K-line download completed"
    ) else (
        call :log "[ERROR] Daily K-line download failed"
        goto error
    )
    echo.
)

REM ##############################################
REM #  Step A: 日线指标计算
REM ##############################################
if %RESUME_STEP% leq 2 (
    call :log "========================================"
    call :log "[Step A/6] Computing daily indicators..."
    call :log "[Step A/6] Start: %date% %time%"
    
    echo 2 > %CHECKPOINT_DIR%\current_step.txt
    
    call :log "[A-MA] Computing daily MA..."
    python scripts\update_indicators.py --frequency d --indicator ma --start-date %DAILY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Daily MA calculation may have issues, continuing..."
    )
    
    call :log "[A-MACD] Computing daily MACD..."
    python scripts\update_indicators.py --frequency d --indicator macd --start-date %DAILY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Daily MACD calculation may have issues, continuing..."
    )
    
    call :log "[A-RSI] Computing daily RSI..."
    python scripts\update_indicators.py --frequency d --indicator rsi --start-date %DAILY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Daily RSI calculation may have issues, continuing..."
    )
    
    call :log "[OK] Daily indicators completed"
    echo.
)

REM ##############################################
REM #  Step B: 周K下载 + 周线指标计算
REM ##############################################
if %RESUME_STEP% leq 3 (
    call :log "========================================"
    call :log "[Step B/6] Weekly K-line download + indicators..."
    call :log "[Step B/6] Start: %date% %time%"
    
    echo 3 > %CHECKPOINT_DIR%\current_step.txt
    
    REM B1: 下载周K线
    call :log "[B-Download] Downloading weekly K-line..."
    python scripts\download_kline_parallel.py --all-stocks --frequency w --mode incremental --groups 1
    if %errorlevel% neq 0 (
        call :log "[ERROR] Weekly K-line download failed"
        goto error
    )
    call :log "[B-Download] Weekly K-line download completed"
    
    REM B2: 周线指标
    call :log "[B-MA] Computing weekly MA..."
    python scripts\update_indicators.py --frequency w --indicator ma --start-date %WEEKLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Weekly MA calculation may have issues, continuing..."
    )
    
    call :log "[B-MACD] Computing weekly MACD..."
    python scripts\update_indicators.py --frequency w --indicator macd --start-date %WEEKLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Weekly MACD calculation may have issues, continuing..."
    )
    
    call :log "[B-RSI] Computing weekly RSI..."
    python scripts\update_indicators.py --frequency w --indicator rsi --start-date %WEEKLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Weekly RSI calculation may have issues, continuing..."
    )
    
    call :log "[OK] Weekly K-line + indicators completed"
    echo.
)

REM ##############################################
REM #  Step C: 辅助数据更新
REM ##############################################
if %RESUME_STEP% leq 4 (
    call :log "========================================"
    call :log "[Step C/6] Updating auxiliary data..."
    call :log "[Step C/6] Start: %date% %time%"
    
    echo 4 > %CHECKPOINT_DIR%\current_step.txt
    
    call :log "[C-1] Downloading money flow..."
    python scripts\download_money_flow.py
    if %errorlevel% neq 0 (
        call :log "[WARNING] Money flow download failed, continuing..."
    )
    
    call :log "[C-2] Updating 20-day return..."
    python scripts\update_ret_20d.py --start %TODAY% --end %TODAY%
    if %errorlevel% neq 0 (
        call :log "[WARNING] 20-day return update failed, continuing..."
    )
    
    call :log "[C-3] Updating daily market snapshot..."
    python scripts\update_daily_spot.py
    if %errorlevel% neq 0 (
        call :log "[WARNING] Market snapshot update failed, continuing..."
    )
    
    call :log "[C-4] Updating dividend data..."
    python scripts\update_dividend_fhps.py
    if %errorlevel% neq 0 (
        call :log "[WARNING] Dividend data update failed, continuing..."
    )
    
    call :log "[OK] Auxiliary data update completed"
    echo.
)

REM ##############################################
REM #  Step D: 月K下载 + 月线指标计算
REM ##############################################
if %RESUME_STEP% leq 5 (
    call :log "========================================"
    call :log "[Step D/6] Monthly K-line download + indicators..."
    call :log "[Step D/6] Start: %date% %time%"
    
    echo 5 > %CHECKPOINT_DIR%\current_step.txt
    
    REM D1: 下载月K线
    call :log "[D-Download] Downloading monthly K-line..."
    python scripts\download_kline_parallel.py --all-stocks --frequency m --mode incremental --groups 1
    if %errorlevel% neq 0 (
        call :log "[ERROR] Monthly K-line download failed"
        goto error
    )
    call :log "[D-Download] Monthly K-line download completed"
    
    REM D2: 月线指标
    call :log "[D-MA] Computing monthly MA..."
    python scripts\update_indicators.py --frequency m --indicator ma --start-date %MONTHLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Monthly MA calculation may have issues, continuing..."
    )
    
    call :log "[D-MACD] Computing monthly MACD..."
    python scripts\update_indicators.py --frequency m --indicator macd --start-date %MONTHLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Monthly MACD calculation may have issues, continuing..."
    )
    
    call :log "[D-RSI] Computing monthly RSI..."
    python scripts\update_indicators.py --frequency m --indicator rsi --start-date %MONTHLY_START% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Monthly RSI calculation may have issues, continuing..."
    )
    
    call :log "[OK] Monthly K-line + indicators completed"
    echo.
)

REM ##############################################
REM #  Step E: 策略信号生成
REM ##############################################
if %RESUME_STEP% leq 6 (
    call :log "========================================"
    call :log "[Step E/6] Generating trading signals..."
    call :log "[Step E/6] Start: %date% %time%"
    
    echo 6 > %CHECKPOINT_DIR%\current_step.txt
    
    REM E1: 底背离信号
    call :log "[E-1] Generating bottom divergence signals..."
    python jukuan\generate_signals_parallel.py --start %TODAY% --end %TODAY% --workers 4
    if %errorlevel% neq 0 (
        call :log "[WARNING] Bottom divergence signal generation failed, continuing..."
    )
    
    REM 获取最近的周五日期
    for /f %%i in ('powershell -Command "function Get-LastFriday { $d = Get-Date; while ($d.DayOfWeek -ne 'Friday') { $d = $d.AddDays(-1) }; return $d.ToString('yyyy-MM-dd') }; Get-LastFriday"') do set LAST_FRIDAY=%%i
    
    REM E2: 周线高6信号
    call :log "[E-2] Generating weekly high6 signals for %LAST_FRIDAY%..."
    python jukuan\generate_weekly_high6.py --date %LAST_FRIDAY%
    if %errorlevel% neq 0 (
        call :log "[WARNING] High6 signal generation failed, continuing..."
    )
    
    REM E3: 底背离排序
    call :log "[E-3] Ranking bottom divergence signals..."
    python jukuan\rank_signals_for_today.py --date %TODAY%
    if %errorlevel% neq 0 (
        call :log "[WARNING] Bottom divergence ranking failed, continuing..."
    )
    
    REM E4: 高6排序
    call :log "[E-4] Ranking high6 signals..."
    python jukuan\rank_high7_signals.py --date %LAST_FRIDAY%
    if %errorlevel% neq 0 (
        call :log "[WARNING] High6 ranking failed, continuing..."
    )
    
    call :log "[OK] Signal generation completed"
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
echo [ERROR] Process failed at step %RESUME_STEP%!
echo 当前中断点: 步骤已保存，重新运行脚本将从断点继续
echo 如需完全重启，请删除 %CHECKPOINT_DIR% 文件夹
echo.
echo 检查日志: %LOG_FILE%
echo ========================================
echo.
pause
exit /b 1

REM ========== 日志函数 ==========
:log
echo %~1
echo %~1 >> %LOG_FILE%
goto :eof
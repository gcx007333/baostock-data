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
echo   优化版: 多分支并行处理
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
    
    python scripts\download_kline_parallel.py --all-stocks --frequency d --mode incremental --groups 1
    if %errorlevel% equ 0 (
        echo done > %FLAG_DIR%\daily_done.flag
        call :log "[OK] Daily download completed"
    ) else (
        echo failed > %FLAG_DIR%\daily_failed.flag
        call :log "[ERROR] Daily download failed"
        goto error
    )
    echo.
)

REM ========== 第二阶段：启动并行分支 ==========
if %RESUME_STEP% leq 2 (
    call :log "========================================"
    call :log "[2/7] Starting parallel branches..."
    
    echo 2 > %CHECKPOINT_DIR%\current_step.txt
    
    REM 启动分支A: 日线指标计算
    echo %date% %time% Starting branch A: Daily indicators > %FLAG_DIR%\branch_a_status.txt
    start "BranchA_DailyIndicators" cmd /c "%SHARED_DIR%\scripts\branch_a_daily_indicators.bat"
    call :log "[Branch A] Daily indicators calculation started"
    
    REM 启动分支B: 周K下载+指标
    echo %date% %time% Starting branch B: Weekly K-line + indicators > %FLAG_DIR%\branch_b_status.txt
    start "BranchB_WeeklyData" cmd /c "%SHARED_DIR%\scripts\branch_b_weekly_data.bat"
    call :log "[Branch B] Weekly K-line + indicators started"
    
    REM 启动分支C: 辅助数据更新
    echo %date% %time% Starting branch C: Auxiliary data > %FLAG_DIR%\branch_c_status.txt
    start "BranchC_AuxData" cmd /c "%SHARED_DIR%\scripts\branch_c_aux_data.bat"
    call :log "[Branch C] Auxiliary data update started"
    
    echo.
    call :log "All branches started. Waiting for completion..."
    call :log "This may take 15-25 minutes..."
    echo.
    
    REM 等待分支A完成
    call :wait_for_flag "%FLAG_DIR%\daily_compute_done.flag" "Branch A (Daily indicators)"
    if %errorlevel% neq 0 goto error
    
    REM 等待分支B完成
    call :wait_for_flag "%FLAG_DIR%\weekly_compute_done.flag" "Branch B (Weekly data)"
    if %errorlevel% neq 0 goto error
    
    REM 等待分支C完成
    call :wait_for_flag "%FLAG_DIR%\aux_done.flag" "Branch C (Auxiliary data)"
    if %errorlevel% neq 0 goto error
    
    call :log "[OK] All phase 1 branches completed"
    echo.
)

REM ========== 第三阶段：月K+指标 与 信号生成 并行 ==========
if %RESUME_STEP% leq 3 (
    call :log "========================================"
    call :log "[3/7] Starting phase 2: Monthly data + Signal generation..."
    
    echo 3 > %CHECKPOINT_DIR%\current_step.txt
    
    REM 启动分支D: 月K下载+指标
    echo %date% %time% Starting branch D: Monthly K-line + indicators > %FLAG_DIR%\branch_d_status.txt
    start "BranchD_MonthlyData" cmd /c "%SHARED_DIR%\scripts\branch_d_monthly_data.bat"
    call :log "[Branch D] Monthly K-line + indicators started"
    
    REM 启动分支E: 策略信号生成
    echo %date% %time% Starting branch E: Signal generation > %FLAG_DIR%\branch_e_status.txt
    start "BranchE_Signals" cmd /c "%SHARED_DIR%\scripts\branch_e_signals.bat"
    call :log "[Branch E] Signal generation started"
    
    echo.
    call :log "Phase 2 branches started. Waiting for completion..."
    echo.
    
    REM 等待分支D完成
    call :wait_for_flag "%FLAG_DIR%\monthly_compute_done.flag" "Branch D (Monthly data)"
    if %errorlevel% neq 0 goto error
    
    REM 等待分支E完成
    call :wait_for_flag "%FLAG_DIR%\signals_done.flag" "Branch E (Signals)"
    if %errorlevel% neq 0 goto error
    
    call :log "[OK] All phase 2 branches completed"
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
del %FLAG_DIR%\branch_*_status.txt 2>nul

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
echo 检查以下日志文件获取详细错误信息:
echo   - %FLAG_DIR%\branch_*_status.txt
echo   - %LOG_DIR%\*.log
echo ========================================
echo.
pause
exit /b 1

REM ========== 等待标记文件函数 ==========
:wait_for_flag
set FLAG_FILE=%~1
set BRANCH_NAME=%~2
set TIMEOUT=10800
set COUNTER=0

:wait_loop
if exist %FLAG_FILE% (
    for /f "tokens=*" %%a in (%FLAG_FILE%) do set FLAG_CONTENT=%%a
    if "!FLAG_CONTENT!"=="done" (
        call :log "[OK] %BRANCH_NAME% completed successfully"
        exit /b 0
    ) else if "!FLAG_CONTENT!"=="failed" (
        call :log "[ERROR] %BRANCH_NAME% failed"
        exit /b 1
    )
)

timeout /t 10 /nobreak >nul
set /a COUNTER+=10

if %COUNTER% geq %TIMEOUT% (
    call :log "[ERROR] %BRANCH_NAME% timeout (exceeded 1 hour)"
    exit /b 1
)

REM 每5分钟输出一次等待状态
set /a MOD=%COUNTER% %% 300
if %MOD% equ 0 (
    set /a MINUTES=%COUNTER%/60
    call :log "[WAIT] Still waiting for %BRANCH_NAME%... (!MINUTES! minutes)"
)

goto wait_loop

REM ========== 日志函数 ==========
:log
echo %~1
echo %~1 >> %LOG_FILE%
goto :eof
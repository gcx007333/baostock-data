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
set LOG_DIR=%PROJECT_DIR%\shared\logs

if not exist %LOG_DIR% mkdir %LOG_DIR%

REM 获取今天的日期
for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
set LOG_FILE=%LOG_DIR%\generate_signals_%TODAY%.log

echo ========================================
echo   生成每日策略信号
echo ========================================
echo 日期: %TODAY%
echo 日志: %LOG_FILE%
echo ========================================
echo.

REM ========== 第一步：生成底背离信号（日线+周线共振） ==========
echo [1/3] 生成底背离信号...
echo [%date% %time%] 开始生成底背离信号 >> %LOG_FILE%

cd /d %PROJECT_DIR%
python jukuan\generate_signals_parallel.py --start %TODAY% --end %TODAY% --workers 4

if %errorlevel% equ 0 (
    echo [OK] 底背离信号生成完成
    echo [%date% %time%] 底背离信号生成成功 >> %LOG_FILE%
) else (
    echo [WARNING] 底背离信号生成失败，继续执行...
    echo [%date% %time%] 底背离信号生成失败 >> %LOG_FILE%
)
echo.

REM ========== 第二步：生成周线高6信号 ==========
echo [2/3] 生成周线高6信号...
echo [%date% %time%] 开始生成高6信号 >> %LOG_FILE%

REM 获取最近的周五日期
for /f %%i in ('powershell -Command "function Get-LastFriday { $d = Get-Date; while ($d.DayOfWeek -ne 'Friday') { $d = $d.AddDays(-1) }; return $d.ToString('yyyy-MM-dd') }; Get-LastFriday"') do set LAST_FRIDAY=%%i

echo 最近周五: %LAST_FRIDAY%
echo 最近周五: %LAST_FRIDAY% >> %LOG_FILE%

python jukuan\generate_weekly_high6.py --date %LAST_FRIDAY%

if %errorlevel% equ 0 (
    echo [OK] 高6信号生成完成
    echo [%date% %time%] 高6信号生成成功 >> %LOG_FILE%
) else (
    echo [WARNING] 高6信号生成失败，继续执行...
    echo [%date% %time%] 高6信号生成失败 >> %LOG_FILE%
)
echo.

REM ========== 第三步：生成排序文件 ==========
echo [3/3] 生成排序CSV...
echo [%date% %time%] 开始生成排序文件 >> %LOG_FILE%

REM 底背离排序
python jukuan\rank_signals_for_today.py --date %TODAY%
echo [%date% %time%] 底背离排序完成 >> %LOG_FILE%

REM 高6排序（使用最近周五）
python jukuan\rank_high7_signals.py --date %LAST_FRIDAY%
echo [%date% %time%] 高6排序完成 >> %LOG_FILE%

echo.
echo ========================================
echo [OK] 所有信号生成完成
echo 结束时间: %date% %time%
echo 日志文件: %LOG_FILE%
echo ========================================
echo.

REM 写入标记文件，供主流程检测
echo done > %PROJECT_DIR%\shared\flags\signals_done.flag

exit /b 0
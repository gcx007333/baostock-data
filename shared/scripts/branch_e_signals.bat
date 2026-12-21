@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

call C:\ProgramData\anaconda3\Scripts\activate.bat trading

set PROJECT_DIR=D:\projects\Baostock-data
set FLAG_DIR=%PROJECT_DIR%\shared\flags
set LOG_DIR=%PROJECT_DIR%\shared\logs

for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i

set LOG_FILE=%LOG_DIR%\branch_e_signals_%TODAY%.log

echo ======================================== > %LOG_FILE%
echo Branch E: Signal Generation >> %LOG_FILE%
echo Start: %date% %time% >> %LOG_FILE%
echo ======================================== >> %LOG_FILE%

cd /d %PROJECT_DIR%

REM 生成底背离信号
echo [%time%] Generating bottom divergence signals... >> %LOG_FILE%
python jukuan\generate_signals_parallel.py --start %TODAY% --end %TODAY% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Signal generation failed, continuing... >> %LOG_FILE%
) else (
    echo [%time%] Signal generation completed >> %LOG_FILE%
)

REM 生成周线高6信号
for /f %%i in ('powershell -Command "function Get-LastFriday { $d = Get-Date; while ($d.DayOfWeek -ne 'Friday') { $d = $d.AddDays(-1) }; return $d.ToString('yyyy-MM-dd') }; Get-LastFriday"') do set LAST_FRIDAY=%%i

echo [%time%] Generating weekly high6 signals for %LAST_FRIDAY%... >> %LOG_FILE%
python jukuan\generate_weekly_high6.py --date %LAST_FRIDAY%
if %errorlevel% neq 0 (
    echo [%time%] WARNING: High6 signal generation failed, continuing... >> %LOG_FILE%
) else (
    echo [%time%] High6 signal generation completed >> %LOG_FILE%
)

REM 生成排序文件
echo [%time%] Generating ranking files... >> %LOG_FILE%

python jukuan\rank_signals_for_today.py --date %TODAY%
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Bottom divergence ranking failed >> %LOG_FILE%
) else (
    echo [%time%] Bottom divergence ranking completed >> %LOG_FILE%
)

python jukuan\rank_high7_signals.py --date %LAST_FRIDAY%
if %errorlevel% neq 0 (
    echo [%time%] WARNING: High6 ranking failed >> %LOG_FILE%
) else (
    echo [%time%] High6 ranking completed >> %LOG_FILE%
)

REM 写入完成标记
echo done > %FLAG_DIR%\signals_done.flag
echo [%time%] Branch E completed successfully >> %LOG_FILE%
echo done > %FLAG_DIR%\branch_e_status.txt

exit /b 0
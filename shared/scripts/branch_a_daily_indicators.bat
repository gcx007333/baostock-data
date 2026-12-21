@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

call C:\ProgramData\anaconda3\Scripts\activate.bat trading

set PROJECT_DIR=D:\projects\Baostock-data
set FLAG_DIR=%PROJECT_DIR%\shared\flags
set LOG_DIR=%PROJECT_DIR%\shared\logs

for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
for /f %%i in ('powershell -Command "(Get-Date).AddDays(-84).ToString('yyyy-MM-dd')"') do set DAILY_START=%%i

set LOG_FILE=%LOG_DIR%\branch_a_daily_indicators_%TODAY%.log

echo ======================================== > %LOG_FILE%
echo Branch A: Daily Indicators Calculation >> %LOG_FILE%
echo Start: %date% %time% >> %LOG_FILE%
echo ======================================== >> %LOG_FILE%

cd /d %PROJECT_DIR%

REM 计算日线MA
echo [%time%] Computing daily MA... >> %LOG_FILE%
python scripts\update_indicators.py --frequency d --indicator ma --start-date %DAILY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Daily MA calculation failed >> %LOG_FILE%
) else (
    echo [%time%] Daily MA completed >> %LOG_FILE%
)

REM 计算日线MACD
echo [%time%] Computing daily MACD... >> %LOG_FILE%
python scripts\update_indicators.py --frequency d --indicator macd --start-date %DAILY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Daily MACD calculation failed >> %LOG_FILE%
) else (
    echo [%time%] Daily MACD completed >> %LOG_FILE%
)

REM 计算日线RSI
echo [%time%] Computing daily RSI... >> %LOG_FILE%
python scripts\update_indicators.py --frequency d --indicator rsi --start-date %DAILY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Daily RSI calculation failed >> %LOG_FILE%
) else (
    echo [%time%] Daily RSI completed >> %LOG_FILE%
)

REM 写入完成标记
echo done > %FLAG_DIR%\daily_compute_done.flag
echo [%time%] Branch A completed successfully >> %LOG_FILE%
echo done > %FLAG_DIR%\branch_a_status.txt

exit /b 0
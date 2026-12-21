@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

call C:\ProgramData\anaconda3\Scripts\activate.bat trading

set PROJECT_DIR=D:\projects\Baostock-data
set FLAG_DIR=%PROJECT_DIR%\shared\flags
set LOG_DIR=%PROJECT_DIR%\shared\logs

for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
for /f %%i in ('powershell -Command "(Get-Date).AddDays(-420).ToString('yyyy-MM-dd')"') do set WEEKLY_START=%%i

set LOG_FILE=%LOG_DIR%\branch_b_weekly_data_%TODAY%.log

echo ======================================== > %LOG_FILE%
echo Branch B: Weekly K-line + Indicators >> %LOG_FILE%
echo Start: %date% %time% >> %LOG_FILE%
echo ======================================== >> %LOG_FILE%

cd /d %PROJECT_DIR%

REM 下载周K线
echo [%time%] Downloading weekly K-line... >> %LOG_FILE%
python scripts\download_kline_parallel.py --all-stocks --frequency w --mode incremental --groups 1
if %errorlevel% neq 0 (
    echo [%time%] ERROR: Weekly K-line download failed >> %LOG_FILE%
    echo failed > %FLAG_DIR%\weekly_done.flag
    echo failed > %FLAG_DIR%\weekly_compute_done.flag
    echo failed > %FLAG_DIR%\branch_b_status.txt
    exit /b 1
)
echo done > %FLAG_DIR%\weekly_done.flag
echo [%time%] Weekly K-line download completed >> %LOG_FILE%

REM 计算周线MA
echo [%time%] Computing weekly MA... >> %LOG_FILE%
python scripts\update_indicators.py --frequency w --indicator ma --start-date %WEEKLY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Weekly MA calculation failed >> %LOG_FILE%
)

REM 计算周线MACD
echo [%time%] Computing weekly MACD... >> %LOG_FILE%
python scripts\update_indicators.py --frequency w --indicator macd --start-date %WEEKLY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Weekly MACD calculation failed >> %LOG_FILE%
)

REM 计算周线RSI
echo [%time%] Computing weekly RSI... >> %LOG_FILE%
python scripts\update_indicators.py --frequency w --indicator rsi --start-date %WEEKLY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Weekly RSI calculation failed >> %LOG_FILE%
)

REM 写入完成标记
echo done > %FLAG_DIR%\weekly_compute_done.flag
echo [%time%] Branch B completed successfully >> %LOG_FILE%
echo done > %FLAG_DIR%\branch_b_status.txt

exit /b 0
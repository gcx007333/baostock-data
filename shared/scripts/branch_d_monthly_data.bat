@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

call C:\ProgramData\anaconda3\Scripts\activate.bat trading

set PROJECT_DIR=D:\projects\Baostock-data
set FLAG_DIR=%PROJECT_DIR%\shared\flags
set LOG_DIR=%PROJECT_DIR%\shared\logs

for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
for /f %%i in ('powershell -Command "(Get-Date).AddDays(-1820).ToString('yyyy-MM-dd')"') do set MONTHLY_START=%%i

set LOG_FILE=%LOG_DIR%\branch_d_monthly_data_%TODAY%.log

echo ======================================== > %LOG_FILE%
echo Branch D: Monthly K-line + Indicators >> %LOG_FILE%
echo Start: %date% %time% >> %LOG_FILE%
echo ======================================== >> %LOG_FILE%

cd /d %PROJECT_DIR%

REM 下载月K线
echo [%time%] Downloading monthly K-line... >> %LOG_FILE%
python scripts\download_kline_parallel.py --all-stocks --frequency m --mode incremental --groups 1
if %errorlevel% neq 0 (
    echo [%time%] ERROR: Monthly K-line download failed >> %LOG_FILE%
    echo failed > %FLAG_DIR%\monthly_done.flag
    echo failed > %FLAG_DIR%\monthly_compute_done.flag
    echo failed > %FLAG_DIR%\branch_d_status.txt
    exit /b 1
)
echo done > %FLAG_DIR%\monthly_done.flag
echo [%time%] Monthly K-line download completed >> %LOG_FILE%

REM 计算月线MA
echo [%time%] Computing monthly MA... >> %LOG_FILE%
python scripts\update_indicators.py --frequency m --indicator ma --start-date %MONTHLY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Monthly MA calculation failed >> %LOG_FILE%
)

REM 计算月线MACD
echo [%time%] Computing monthly MACD... >> %LOG_FILE%
python scripts\update_indicators.py --frequency m --indicator macd --start-date %MONTHLY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Monthly MACD calculation failed >> %LOG_FILE%
)

REM 计算月线RSI
echo [%time%] Computing monthly RSI... >> %LOG_FILE%
python scripts\update_indicators.py --frequency m --indicator rsi --start-date %MONTHLY_START% --workers 4
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Monthly RSI calculation failed >> %LOG_FILE%
)

REM 写入完成标记
echo done > %FLAG_DIR%\monthly_compute_done.flag
echo [%time%] Branch D completed successfully >> %LOG_FILE%
echo done > %FLAG_DIR%\branch_d_status.txt

exit /b 0
@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

call C:\ProgramData\anaconda3\Scripts\activate.bat trading

set PROJECT_DIR=D:\projects\Baostock-data
set FLAG_DIR=%PROJECT_DIR%\shared\flags
set LOG_DIR=%PROJECT_DIR%\shared\logs

for /f %%i in ('powershell -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i

set LOG_FILE=%LOG_DIR%\branch_c_aux_data_%TODAY%.log

echo ======================================== > %LOG_FILE%
echo Branch C: Auxiliary Data Update >> %LOG_FILE%
echo Start: %date% %time% >> %LOG_FILE%
echo ======================================== >> %LOG_FILE%

cd /d %PROJECT_DIR%

REM 下载资金流向数据
echo [%time%] Downloading money flow data... >> %LOG_FILE%
python scripts\download_money_flow.py
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Money flow download failed, continuing... >> %LOG_FILE%
) else (
    echo [%time%] Money flow download completed >> %LOG_FILE%
)

REM 更新20日收益率
echo [%time%] Updating 20-day return... >> %LOG_FILE%
python scripts\update_ret_20d.py --start %TODAY% --end %TODAY%
if %errorlevel% neq 0 (
    echo [%time%] WARNING: 20-day return update failed, continuing... >> %LOG_FILE%
) else (
    echo [%time%] 20-day return update completed >> %LOG_FILE%
)

REM 更新每日市场快照
echo [%time%] Updating daily market snapshot... >> %LOG_FILE%
python scripts\update_daily_spot.py
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Market snapshot update failed, continuing... >> %LOG_FILE%
) else (
    echo [%time%] Market snapshot update completed >> %LOG_FILE%
)

REM 更新分红数据
echo [%time%] Updating dividend data... >> %LOG_FILE%
python scripts\update_dividend_fhps.py
if %errorlevel% neq 0 (
    echo [%time%] WARNING: Dividend data update failed, continuing... >> %LOG_FILE%
) else (
    echo [%time%] Dividend data update completed >> %LOG_FILE%
)

REM 写入完成标记
echo done > %FLAG_DIR%\aux_done.flag
echo [%time%] Branch C completed successfully >> %LOG_FILE%
echo done > %FLAG_DIR%\branch_c_status.txt

exit /b 0
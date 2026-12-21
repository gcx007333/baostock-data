@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

:: =====================================================
:: 半自动交易建议生成器启动脚本
:: 用法：双击运行，或 run_advice.bat [日期 YYYY-MM-DD]
:: =====================================================

:: 切换到脚本所在目录
cd /d D:\projects\Baostock-data\assistant

:: 方法1：使用 conda run 直接执行（推荐）
conda run -n trading python advice_generator.py %*
if errorlevel 1 (
    echo 错误：无法在 trading 环境中执行脚本
    pause
    exit /b 1
)

:: 执行 Python 脚本
if "%1"=="" (
    echo 未指定日期，将使用最近交易日...
    python generate_advice.py
) else (
    echo 指定信号日期：%1
    python generate_advice.py --date %1
)

:: 保持窗口打开，方便查看输出
echo.
echo =====================================================
echo 执行完成，按任意键关闭窗口...
pause >nul
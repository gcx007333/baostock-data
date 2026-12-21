#!/bin/bash

# ========================================
# Linux端 - 串行指标计算脚本
# 等待Windows周K线下载完成，然后串行计算
# 包含智能回溯天数计算（基于交易日）
# ========================================

# 设置颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# ========== 激活Python环境 ==========
# 方法1：直接激活conda环境（推荐）
source ~/miniconda3/etc/profile.d/conda.sh
conda activate trading_gpu

# 验证Python是否可用
if ! command -v python &> /dev/null; then
    echo "${RED}❌ 错误: 找不到python命令${NC}"
    echo "请检查conda环境是否正确安装"
    exit 1
fi

echo "${GREEN}✅ Python环境已激活: $(which python)${NC}"
echo "${GREEN}✅ Python版本: $(python --version)${NC}"

# ========== 配置路径 ==========
PROJECT_DIR="/mnt/d/projects/Baostock-data"
SHARED_DIR="/mnt/windows_shared"
FLAG_DIR="$SHARED_DIR/flags"
LOG_DIR="$SHARED_DIR/logs"
LOCK_FILE="$SHARED_DIR/compute.lock"

# 确保目录存在
mkdir -p "$FLAG_DIR" "$LOG_DIR"

# 获取今天的日期
TODAY=$(date +%Y-%m-%d)
LOG_FILE="$LOG_DIR/linux_serial_$TODAY.log"

# 记录开始时间
START_TIME=$(date +%s)

# ========== 日志函数 ==========
log() {
    echo -e "$1" | tee -a "$LOG_FILE"
}

log_separator() {
    log "${BLUE}========================================${NC}"
}

# ========== 检查Windows周K线下载状态 ==========
check_windows_status() {
    local max_wait=7200  # 最多等待2小时
    local waited=0
    local check_interval=30  # 每30秒检查一次
    
    log_separator
    log "${YELLOW}⏳ 等待Windows周K线下载完成...${NC}"
    log "开始时间: $(date)"
    log_separator
    
    while [ $waited -lt $max_wait ]; do
        # 检查周线完成标志
        if [ -f "$FLAG_DIR/weekly_done.flag" ]; then
            log "${GREEN}✅ 检测到周K线下载完成${NC}"
            log "完成时间: $(date)"
            log "标志文件内容: $(cat "$FLAG_DIR/weekly_done.flag")"
            rm -f "$FLAG_DIR/weekly_done.flag"
            return 0
        fi
        
        # 检查失败标志
        if [ -f "$FLAG_DIR/daily_failed.flag" ] || [ -f "$FLAG_DIR/weekly_failed.flag" ] || [ -f "$FLAG_DIR/monthly_failed.flag" ]; then
            log "${RED}❌ Windows下载失败${NC}"
            rm -f "$FLAG_DIR/daily_failed.flag" "$FLAG_DIR/weekly_failed.flag" "$FLAG_DIR/monthly_failed.flag" 2>/dev/null
            return 1
        fi
        
        sleep $check_interval
        waited=$((waited + check_interval))
    done
    
    log "${RED}❌ 等待Windows周K线下载超时（2小时）${NC}"
    return 2
}

# ========== 串行执行一组任务 ==========
run_serial() {
    local freq=$1      # 频率: d, w, m
    local success=0
    local fail=0
    local start_date=""
    local lookback_desc=""
    
    log_separator
    log "${BLUE}🚀 开始串行计算${freq}线指标${NC}"
    log "开始时间: $(date)"
    
    # 根据频率设置回溯天数和描述
    if [ "$freq" == "d" ]; then
        lookback_desc="日线回溯 84天 (≈60交易日)"
        start_date=$(date -d "84 days ago" +%Y-%m-%d 2>/dev/null)
    elif [ "$freq" == "w" ]; then
        lookback_desc="周线回溯 420天 (≈300交易日)"
        start_date=$(date -d "420 days ago" +%Y-%m-%d 2>/dev/null)
    elif [ "$freq" == "m" ]; then
        lookback_desc="月线回溯 1820天 (≈1260交易日, 5年)"
        start_date=$(date -d "1820 days ago" +%Y-%m-%d 2>/dev/null)
    else
        log "${RED}错误: 未知频率 $freq${NC}"
        return 1
    fi
    
    # 检查日期是否获取成功
    if [ -z "$start_date" ] || [ "$start_date" == "" ]; then
        log "${RED}错误: 无法计算回溯日期${NC}"
        return 1
    fi
    
    log "$lookback_desc"
    log "回溯起始日期: $start_date"
    log_separator
    
    # 1. 计算 MA
    log "${YELLOW}[1/3] 计算 ${freq}线 MA...${NC}"
    python "$PROJECT_DIR/scripts/update_indicators.py" \
        --frequency $freq \
        --indicator ma \
        --start-date "$start_date" 2>&1 | tee -a "$LOG_FILE"
    
    if [ ${PIPESTATUS[0]} -eq 0 ]; then
        log "${GREEN}  ✅ MA计算成功${NC}"
        success=$((success + 1))
    else
        log "${RED}  ❌ MA计算失败${NC}"
        fail=$((fail + 1))
    fi
    echo "" >> "$LOG_FILE"
    
    # 2. 计算 MACD
    log "${YELLOW}[2/3] 计算 ${freq}线 MACD...${NC}"
    python "$PROJECT_DIR/scripts/update_indicators.py" \
        --frequency $freq \
        --indicator macd \
        --start-date "$start_date" 2>&1 | tee -a "$LOG_FILE"
    
    if [ ${PIPESTATUS[0]} -eq 0 ]; then
        log "${GREEN}  ✅ MACD计算成功${NC}"
        success=$((success + 1))
    else
        log "${RED}  ❌ MACD计算失败${NC}"
        fail=$((fail + 1))
    fi
    echo "" >> "$LOG_FILE"
    
    # 3. 计算 RSI
    log "${YELLOW}[3/3] 计算 ${freq}线 RSI...${NC}"
    python "$PROJECT_DIR/scripts/update_indicators.py" \
        --frequency $freq \
        --indicator rsi \
        --start-date "$start_date" 2>&1 | tee -a "$LOG_FILE"
    
    if [ ${PIPESTATUS[0]} -eq 0 ]; then
        log "${GREEN}  ✅ RSI计算成功${NC}"
        success=$((success + 1))
    else
        log "${RED}  ❌ RSI计算失败${NC}"
        fail=$((fail + 1))
    fi
    echo "" >> "$LOG_FILE"
    
    log_separator
    log "${GREEN}✅ ${freq}线指标计算完成 (成功: $success, 失败: $fail)${NC}"
    log "完成时间: $(date)"
    log_separator
    
    return $fail
}

# ========== 主函数 ==========
main() {
    log_separator
    log "${GREEN}🚀 Linux串行指标计算脚本启动${NC}"
    log "日期: $TODAY"
    log "日志文件: $LOG_FILE"
    log_separator
    
    # 检查是否已有实例在运行
    if [ -f "$LOCK_FILE" ]; then
        log "${RED}⚠️ 另一个计算实例可能正在运行 (锁文件存在: $LOCK_FILE)${NC}"
        log "锁文件内容: $(cat $LOCK_FILE)"
        log "如果确定没有其他实例在运行，请手动删除锁文件"
        exit 1
    fi
    
    # 创建锁文件
    echo "PID: $$, 开始时间: $(date)" > "$LOCK_FILE"
    
    # 步骤1: 等待Windows周K线下载完成
    check_windows_status
    windows_status=$?
    
    if [ $windows_status -ne 0 ]; then
        log "${RED}❌ Windows周K线下载未完成或失败，退出脚本${NC}"
        rm -f "$LOCK_FILE"
        exit 1
    fi
    
    # 步骤2: 串行计算日线指标
    run_serial "d"
    daily_result=$?
    
    # 步骤3: 串行计算周线指标
    run_serial "w"
    weekly_result=$?
    
    # 步骤4: 串行计算月线指标
    run_serial "m"
    monthly_result=$?
    
    # 计算总耗时
    END_TIME=$(date +%s)
    DURATION=$((END_TIME - START_TIME))
    HOURS=$((DURATION / 3600))
    MINUTES=$(( (DURATION % 3600) / 60 ))
    SECONDS=$((DURATION % 60))
    
    # 最终报告
    log_separator
    log "${GREEN}🎉 所有任务完成！${NC}"
    log "日线结果: $([ $daily_result -eq 0 ] && echo '✅全部成功' || echo '⚠️部分失败')"
    log "周线结果: $([ $weekly_result -eq 0 ] && echo '✅全部成功' || echo '⚠️部分失败')"
    log "月线结果: $([ $monthly_result -eq 0 ] && echo '✅全部成功' || echo '⚠️部分失败')"
    log "总耗时: ${HOURS}小时 ${MINUTES}分钟 ${SECONDS}秒"
    log "结束时间: $(date)"
    log_separator
    
    # 创建完成标志
    echo "计算完成于 $(date)" > "$FLAG_DIR/compute_done.flag"
    
    # 删除锁文件
    rm -f "$LOCK_FILE"
}

# 捕获中断信号
trap 'log "${RED}⚠️ 脚本被中断${NC}"; rm -f "$LOCK_FILE"; exit 1' INT TERM

# 执行主函数
main

exit 0
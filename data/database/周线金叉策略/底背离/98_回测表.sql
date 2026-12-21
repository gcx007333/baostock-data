USE BaostockData;
GO

-- =====================================================
-- 表1：策略参数配置表
-- =====================================================
CREATE TABLE dbo.backtest_strategy_config (
    config_id INT IDENTITY(1,1) PRIMARY KEY,
    backtest_name NVARCHAR(100) NOT NULL,
    param_name NVARCHAR(50) NOT NULL,
    param_value NVARCHAR(200) NOT NULL,
    param_type NVARCHAR(20) DEFAULT 'STRING',
    description NVARCHAR(200),
    created_date DATETIME DEFAULT GETDATE(),
    updated_date DATETIME DEFAULT GETDATE()
);

-- =====================================================
-- 表2：回测交易记录表
-- =====================================================
CREATE TABLE dbo.backtest_trade_records (
    trade_id INT IDENTITY(1,1) PRIMARY KEY,
    backtest_id NVARCHAR(50) NOT NULL,
    trade_date DATE NOT NULL,
    code VARCHAR(20) NOT NULL,
    code_name NVARCHAR(50),
    trade_type NVARCHAR(10) NOT NULL,
    trade_price DECIMAL(10,3),
    trade_volume INT,
    trade_amount DECIMAL(18,2),
    position_before DECIMAL(18,2),
    position_after DECIMAL(18,2),
    signal_phase VARCHAR(20),
    total_score_core INT,
    quality_grade VARCHAR(10),
    risk_count INT,
    weekly_golden_strict BIT,
    weekly_golden_loose BIT,
    resonance_level NVARCHAR(20),
    position_pct DECIMAL(5,2),
    sell_reason NVARCHAR(100),
    hold_days INT,
    profit_loss DECIMAL(10,2),
    profit_loss_pct DECIMAL(10,4),
    created_date DATETIME DEFAULT GETDATE()
);

-- =====================================================
-- 表3：每日持仓快照表
-- =====================================================
CREATE TABLE dbo.backtest_daily_position (
    snapshot_id INT IDENTITY(1,1) PRIMARY KEY,
    backtest_id NVARCHAR(50) NOT NULL,
    snapshot_date DATE NOT NULL,
    code VARCHAR(20) NOT NULL,
    code_name NVARCHAR(50),
    hold_volume INT,
    hold_value DECIMAL(18,2),
    cost_price DECIMAL(10,3),
    current_price DECIMAL(10,3),
    profit_loss DECIMAL(18,2),
    profit_loss_pct DECIMAL(10,4),
    hold_days INT,
    position_pct DECIMAL(5,2),
    entry_signal_score INT,
    entry_quality_grade VARCHAR(10),
    entry_resonance_level NVARCHAR(20),
    created_date DATETIME DEFAULT GETDATE()
);

-- =====================================================
-- 表4：回测汇总统计表
-- =====================================================
CREATE TABLE dbo.backtest_summary (
    summary_id INT IDENTITY(1,1) PRIMARY KEY,
    backtest_id NVARCHAR(50) NOT NULL,
    start_date DATE,
    end_date DATE,
    initial_capital DECIMAL(18,2),
    final_capital DECIMAL(18,2),
    total_return DECIMAL(10,4),
    annual_return DECIMAL(10,4),
    max_drawdown DECIMAL(10,4),
    sharpe_ratio DECIMAL(10,4),
    win_rate DECIMAL(10,4),
    total_trades INT,
    win_trades INT,
    lose_trades INT,
    avg_profit DECIMAL(10,4),
    avg_loss DECIMAL(10,4),
    max_single_profit DECIMAL(10,4),
    max_single_loss DECIMAL(10,4),
    avg_hold_days DECIMAL(10,2),
    created_date DATETIME DEFAULT GETDATE()
);

-- 创建索引
CREATE INDEX IX_trade_date ON dbo.backtest_trade_records(backtest_id, trade_date);
CREATE INDEX IX_trade_code ON dbo.backtest_trade_records(backtest_id, code);
CREATE INDEX IX_position_date ON dbo.backtest_daily_position(backtest_id, snapshot_date);
CREATE INDEX IX_position_code ON dbo.backtest_daily_position(backtest_id, code);

--TRUNCATE TABLE backtest_strategy_config
--TRUNCATE TABLE backtest_trade_records
--TRUNCATE TABLE backtest_daily_position
--TRUNCATE TABLE backtest_summary;
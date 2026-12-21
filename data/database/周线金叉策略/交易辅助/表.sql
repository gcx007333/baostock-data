CREATE TABLE dbo.my_positions (
    code VARCHAR(20) PRIMARY KEY,
    code_name NVARCHAR(50),
    buy_date DATE NOT NULL,
    cost_price DECIMAL(10,3) NOT NULL,
    hold_volume INT NOT NULL,            -- 持仓股数
    position_pct DECIMAL(5,2) NULL,      -- 仓位占比（如10.00表示10%），您录入时填写
    entry_signal_date DATE NULL,         -- 买入时依据的信号日期
    remarks NVARCHAR(100) NULL
);

CREATE TABLE dbo.daily_advice (
    advice_id INT IDENTITY(1,1) PRIMARY KEY,
    signal_date DATE NOT NULL,            -- 信号日期（T日）
    trade_date DATE NOT NULL,             -- 建议交易日期（T+1日）
    generated_time DATETIME DEFAULT GETDATE(),
    advice_type VARCHAR(20) NOT NULL,     -- 'SELL', 'BUY', 'WATCH'
    priority INT NULL,                    -- 建议优先级（买入时1,2,3...）
    code VARCHAR(20) NOT NULL,
    code_name NVARCHAR(50),
    signal_phase VARCHAR(20),
    total_score_core INT,
    quality_grade VARCHAR(10),
    resonance_level NVARCHAR(20),
    suggested_position_pct DECIMAL(5,2),  -- 建议仓位比例（10%或15%）
    sell_reason NVARCHAR(100) NULL,       -- 卖出原因
    top_div_cooling_penalty DECIMAL(10,2) NULL,
    gain_3d DECIMAL(10,4) NULL,
    gain_5d DECIMAL(10,4) NULL,
    rsi6 DECIMAL(10,4) NULL,
    remarks NVARCHAR(200) NULL
);


USE BaoStockData;
GO

INSERT INTO dbo.users (phone, password_hash, nickname)
VALUES ('18717716506', '$2b$12$5DlBF4YMZmI7O9ZHfNUOp.uc2j652ORTCCi4geVr.P87N/jTAE2t6', '测试用户');

-- my_positions 表增加 user_id
ALTER TABLE dbo.my_positions ADD user_id INT NULL;
GO

-- daily_advice 表增加 user_id（建议表也需要隔离）
ALTER TABLE dbo.daily_advice ADD user_id INT NULL;
GO

-- 如果有测试数据，先手动关联到您的测试用户（假设 user_id = 1）
--UPDATE dbo.my_positions SET user_id = 1 WHERE user_id IS NULL;
--UPDATE dbo.daily_advice SET user_id = 1 WHERE user_id IS NULL;
GO

-- 设置为 NOT NULL
ALTER TABLE dbo.my_positions ALTER COLUMN user_id INT NOT NULL;
ALTER TABLE dbo.daily_advice ALTER COLUMN user_id INT NOT NULL;
GO

ALTER TABLE dbo.my_positions ADD CONSTRAINT FK_my_positions_user
FOREIGN KEY (user_id) REFERENCES dbo.users(id);
GO

ALTER TABLE dbo.daily_advice ADD CONSTRAINT FK_daily_advice_user
FOREIGN KEY (user_id) REFERENCES dbo.users(id);
GO

CREATE TABLE dbo.score_detail (
    backtest_id VARCHAR(100),          -- 回测标识
    analysis_date DATE,                -- 信号日期
    code VARCHAR(20),                  -- 股票代码
    code_name NVARCHAR(50),            -- 股票名称
    base_score INT,                    -- 底背离基础评分 (total_score_core)
    resonance_bonus INT,               -- 周线共振加分 (严格+30/宽松+15)
    amp_score INT,                     -- 背离幅度加减分 (+10/-10)
    penalty_dif DECIMAL(10,2),         -- DIF未实质逆转扣分 (-30)
    penalty_fast1 DECIMAL(10,2),       -- 第一低点修复过快扣分 (-10)
    penalty_fast2 DECIMAL(10,2),       -- 第二低点修复过快扣分 (-10)
    penalty_rebound DECIMAL(10,2),     -- 从新低反弹幅度过大扣分 (-10/-20)
    ma5_bonus INT,                     -- 站上5日线超过0.5%加分 (+10)
	penalty_ma120 DECIMAL(10,2),       -- 120日线回撤扣分 (-10)
	penalty_ma60 DECIMAL(10,2),        -- 600日线回撤扣分 (-10)
    total_sort_score DECIMAL(10,2),    -- 最终排序得分
    created_at DATETIME DEFAULT GETDATE()  -- 记录创建时间
);
-- =====================================================
-- 第一步：创建量化因子管理表（最终版）
-- =====================================================

USE BaoStockData;
GO

-- =====================================================
-- 第一步：创建量化因子管理表（新架构版）
-- =====================================================
USE BaoStockData;
GO

-- 1. 因子元数据表（如已存在可跳过，或删除重建）
IF OBJECT_ID('dbo.quant_factor_metadata', 'U') IS NOT NULL
    DROP TABLE dbo.quant_factor_metadata;
GO

CREATE TABLE dbo.quant_factor_metadata (
    factor_id INT IDENTITY(1,1) PRIMARY KEY,
    factor_name NVARCHAR(100) NOT NULL UNIQUE,
    factor_category NVARCHAR(50) NOT NULL,          -- 'Alpha', 'RiskFilter', 'Bonus'
    factor_subcategory NVARCHAR(100) NULL,
    calculation_desc NVARCHAR(MAX) NULL,
    data_type NVARCHAR(20) DEFAULT 'DECIMAL(20,8)',
    is_alpha_factor BIT DEFAULT 1,
    is_risk_filter BIT DEFAULT 0,
    is_bonus BIT DEFAULT 0,
    default_weight DECIMAL(5,4) NULL,
    default_bonus INT NULL,
    default_penalty INT NULL,
    status NVARCHAR(20) DEFAULT 'active',
    created_date DATE DEFAULT GETDATE(),
    last_modified DATE DEFAULT GETDATE()
);
GO

-- 2. 信号快照表
IF OBJECT_ID('dbo.quant_signal_snapshot', 'U') IS NOT NULL
    DROP TABLE dbo.quant_signal_snapshot;
GO

CREATE TABLE dbo.quant_signal_snapshot (
    analysis_date DATE NOT NULL,
    stock_code NVARCHAR(20) NOT NULL,
    stock_name NVARCHAR(50) NULL,
    curr_price DECIMAL(10,3) NULL,
    
    -- 底背离核心因子（来自新底背离存储过程）
    divergence_structure_score INT NULL,            -- 底背离结构得分（0-30）
    signal_phase NVARCHAR(20) NULL,                 -- '已金叉', '即将金叉', '等待金叉'
    risk_count INT NULL,                            -- 风险个数
    
    -- 拆分出的全局因子（来自新底背离存储过程）
    dif_position_score INT NULL,                    -- DIF零轴位置得分（0-15）
    golden_strength_score INT NULL,                 -- 金叉强度得分（0-10）
    ma_position_score INT NULL,                     -- 均线位置得分（0-10）
    volume_quality_score INT NULL,                  -- 成交量质量得分（2-10）
    
    -- 周线趋势因子（主存储过程计算）
    has_golden_cross_weekly BIT DEFAULT 0,          -- 周线即将金叉
    trend_strength_weekly DECIMAL(10,4) NULL,       -- 趋势强度
    macd_quality_weekly DECIMAL(10,4) NULL,         -- MACD质量
    relative_strength_20d DECIMAL(10,4) NULL,       -- 相对强度
    
    -- 追高过滤字段
    low_3d_ex DECIMAL(10,3) NULL,
    low_5d_ex DECIMAL(10,3) NULL,
    high_20d_ex DECIMAL(10,3) NULL,
    rsi6 DECIMAL(10,4) NULL,
    
    -- 综合得分
    final_score DECIMAL(10,2) NULL,
    
    PRIMARY KEY (analysis_date, stock_code)
);
GO

CREATE INDEX IX_quant_signal_snapshot_date ON dbo.quant_signal_snapshot(analysis_date);
CREATE INDEX IX_quant_signal_snapshot_score ON dbo.quant_signal_snapshot(analysis_date, final_score DESC);
GO

-- =====================================================
-- 3. 插入完整的因子元数据
-- =====================================================

TRUNCATE TABLE dbo.quant_factor_metadata;

INSERT INTO dbo.quant_factor_metadata 
    (factor_name, factor_category, factor_subcategory, calculation_desc, 
     is_alpha_factor, is_risk_filter, is_bonus, default_weight, default_bonus, default_penalty, status)
VALUES
    -- ========== Alpha 因子（参与加权） ==========
    ('divergence_structure_score', 'Alpha', 'Reversal', 
     '底背离结构得分 = 背离间隔得分 + 背离幅度得分 + DIF拐头得分（满分30）', 
     1, 0, 0, 0.25, NULL, NULL, 'active'),
     
    ('dif_position_daily', 'Alpha', 'Trend', 
     '日线DIF零轴位置：≥0:15分；≥-0.15:12分；≥-0.30:9分；≥-0.50:5分；< -0.50:0分', 
     1, 0, 0, 0.10, NULL, NULL, 'active'),
     
    ('golden_strength_daily', 'Alpha', 'Momentum', 
     '日线金叉强度（仅已金叉时）：DIF上升>0.05:10分；>0.02:7分；>0:4分', 
     1, 0, 0, 0.05, NULL, NULL, 'active'),
     
    ('ma_position_daily', 'Alpha', 'Trend', 
     '均线位置：多头排列:10分；站上MA20:7分；站上MA60:4分；均线下方:0分', 
     1, 0, 0, 0.10, NULL, NULL, 'active'),
     
    ('volume_quality_daily', 'Alpha', 'Volume', 
     '成交量质量：量比>1.5且阳线:10分；量比>1.2:7分；量比>0.8且长下影:6分；量比<0.6且阳线:5分；其他:2分', 
     1, 0, 0, 0.05, NULL, NULL, 'active'),
     
    ('trend_strength_weekly', 'Alpha', 'Trend', 
     '周线趋势强度 = (close - ma5) / ma5', 
     1, 0, 0, 0.15, NULL, NULL, 'active'),
     
    ('macd_quality_weekly', 'Alpha', 'Trend', 
     '周线MACD质量 = (dif - dea) / close', 
     1, 0, 0, 0.10, NULL, NULL, 'active'),
     
    ('relative_strength_20d', 'Alpha', 'Momentum', 
     '20日相对强度 = stock_ret_20d - index_ret_20d', 
     1, 0, 0, 0.10, NULL, NULL, 'active'),

    -- ========== 加分项（不参与加权，直接加减） ==========
    ('signal_phase_bonus', 'Bonus', 'Reversal', 
     '信号阶段加分：已金叉+20，即将金叉+10', 
     0, 0, 1, NULL, NULL, NULL, 'active'),
     
    ('has_golden_cross_weekly', 'Bonus', 'Trend', 
     '周线即将金叉加分：满足+30', 
     0, 0, 1, NULL, 30, NULL, 'active'),

    -- ========== 扣分项 ==========
    ('risk_count', 'Penalty', 'RiskManagement', 
     '风险个数扣分：每风险-5分', 
     0, 0, 0, NULL, NULL, -5, 'active'),

    -- ========== 风险过滤因子 ==========
    ('gain_3d_filter_daily', 'RiskFilter', 'Reversal', 
     '3日涨幅过滤：<10%', 
     0, 1, 0, NULL, NULL, NULL, 'active'),
     
    ('gain_5d_filter_daily', 'RiskFilter', 'Reversal', 
     '5日涨幅过滤：<12%', 
     0, 1, 0, NULL, NULL, NULL, 'active'),
     
    ('high_distance_filter_daily', 'RiskFilter', 'Trend', 
     '距20日高点距离过滤：≥3%', 
     0, 1, 0, NULL, NULL, NULL, 'active'),
     
    ('rsi_filter_daily', 'RiskFilter', 'Reversal', 
     '日线RSI过滤：<70', 
     0, 1, 0, NULL, NULL, NULL, 'active');
GO

PRINT '第一步完成：表结构已创建，元数据已插入。';
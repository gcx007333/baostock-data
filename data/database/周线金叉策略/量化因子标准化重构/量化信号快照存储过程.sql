-- =====================================================
-- 主信号生成存储过程 V2（完整版：含顶背离检测与衰减扣分）
-- 名称：usp_QuantSignal_Main_V2
-- =====================================================
USE BaoStockData;
GO

-- 确保表包含新增字段（若无则添加）
IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.quant_signal_snapshot') AND name = 'money_flow_score')
    ALTER TABLE dbo.quant_signal_snapshot ADD money_flow_score DECIMAL(10,2) NULL;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.quant_signal_snapshot') AND name = 'low_volatility_score')
    ALTER TABLE dbo.quant_signal_snapshot ADD low_volatility_score DECIMAL(10,2) NULL;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.quant_signal_snapshot') AND name = 'corr_price_volume_score')
    ALTER TABLE dbo.quant_signal_snapshot ADD corr_price_volume_score DECIMAL(10,2) NULL;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.quant_signal_snapshot') AND name = 'top_divergence_penalty')
    ALTER TABLE dbo.quant_signal_snapshot ADD top_divergence_penalty INT DEFAULT 0;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.quant_signal_snapshot') AND name = 'has_new_top_divergence')
    ALTER TABLE dbo.quant_signal_snapshot ADD has_new_top_divergence BIT DEFAULT 0;
GO

CREATE OR ALTER PROCEDURE usp_QuantSignal_Main_V2
    @analysis_date DATE
AS
BEGIN
    SET NOCOUNT ON;

    -- =====================================================
    -- 第一部分：权重与参数配置（方案A + 新因子 + 顶背离）
    -- =====================================================
    DECLARE @w_divergence DECIMAL(5,4) = 0.30;     -- 底背离结构得分权重
    DECLARE @w_dif_pos DECIMAL(5,4) = 0.10;        -- DIF零轴位置得分权重
    DECLARE @w_golden_str DECIMAL(5,4) = 0.05;     -- 金叉强度得分权重
    DECLARE @w_ma_pos DECIMAL(5,4) = 0.10;         -- 均线位置得分权重
    DECLARE @w_volume DECIMAL(5,4) = 0.05;         -- 成交量质量得分权重
    DECLARE @w_trend DECIMAL(5,4) = 0.15;          -- 周线趋势强度权重
    DECLARE @w_macd DECIMAL(5,4) = 0.08;           -- 周线MACD质量权重
    DECLARE @w_relative DECIMAL(5,4) = 0.07;       -- 20日相对强度权重
    DECLARE @w_money_flow DECIMAL(5,4) = 0.05;     -- 资金流向得分权重
    DECLARE @w_low_vol DECIMAL(5,4) = 0.03;        -- 低波动率得分权重
    DECLARE @w_corr DECIMAL(5,4) = 0.00;           -- 价量相关性得分权重（暂禁用）

    -- 加分项
    DECLARE @bonus_golden_cross INT = 15;           -- 周线即将金叉加分
    DECLARE @bonus_phase_golden INT = 10;           -- 日线已金叉加分
    DECLARE @bonus_phase_near INT = 5;              -- 日线即将金叉加分

    -- 顶背离惩罚参数
    DECLARE @penalty_top_divergence INT = -15;      -- 顶背离基础扣分
    DECLARE @top_div_decay_days INT = 20;           -- 顶背离有效期（交易日）

    -- 底背离衰减与折扣
    DECLARE @decay_days INT = 30;                   -- 底背离有效期（交易日）
    DECLARE @risk_discount_factor DECIMAL(5,2) = 0.15;  -- 每风险折扣系数

    -- 追高过滤阈值
    DECLARE @max_gain_3d DECIMAL(5,3) = 0.10;
    DECLARE @max_gain_5d DECIMAL(5,3) = 0.12;
    DECLARE @min_high_distance DECIMAL(5,3) = 0.03;
    DECLARE @max_rsi DECIMAL(5,1) = 70;

    -- 清空当日旧数据
    DELETE FROM dbo.quant_signal_snapshot WHERE analysis_date = @analysis_date;

    -- =====================================================
    -- 第二部分：基础股票池（周线即将金叉）
    -- =====================================================
    WITH week_with_lag AS (
        SELECT 
            code, date, ma5, ma10, [close], dif, dea,
            LAG(ma5) OVER (PARTITION BY code ORDER BY date) AS prev_ma5,
            LAG(ma10) OVER (PARTITION BY code ORDER BY date) AS prev_ma10
        FROM kline_weekly
        WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
    ),
    latest_week AS (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY code ORDER BY date DESC) AS rn
        FROM week_with_lag
        WHERE date <= @analysis_date
    ),
    base_pool AS (
        SELECT code, [close], ma5, ma10, dif, dea
        FROM latest_week
        WHERE rn = 1
          AND ma5 >= ma10 * 0.99 
          AND prev_ma5 < prev_ma10 * 0.99
          AND code NOT LIKE 'sh.688%' AND code NOT LIKE 'sz.300%' AND code NOT LIKE 'sz.399%'
    ),
    
    -- =====================================================
    -- 第三部分：关联底背离核心表
    -- =====================================================
    div_data AS (
        SELECT * FROM dbo.divergence_core_snapshot 
        WHERE analysis_date = @analysis_date
    ),
    
    -- =====================================================
    -- 第四部分：日线数据（原有+新增，含顶背离检测所需字段）
    -- =====================================================
    daily_with_lag AS (
        SELECT 
            code, date, [close], [open], high, low, volume,
            dif, dea, ma20, ma60,
            LAG(dif, 1) OVER (PARTITION BY code ORDER BY date) AS prev_dif,
            LAG(volume, 5) OVER (PARTITION BY code ORDER BY date) AS volume_5d_ago,
            MIN([close]) OVER (PARTITION BY code ORDER BY date ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS low_3d_ex,
            MIN([close]) OVER (PARTITION BY code ORDER BY date ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING) AS low_5d_ex,
            MAX(high) OVER (PARTITION BY code ORDER BY date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS high_20d_ex,
            MAX(high) OVER (PARTITION BY code ORDER BY date ROWS BETWEEN 60 PRECEDING AND 1 PRECEDING) AS high_60d_ex,
            rsi6,
            STDEVP([close]) OVER (PARTITION BY code ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS volatility_20d,
            -- 顶背离检测基础：前一日收盘价和DIF
            LAG([close], 1) OVER (PARTITION BY code ORDER BY date) AS prev_close,
            LAG(dif, 1) OVER (PARTITION BY code ORDER BY date) AS prev_dif_td
        FROM kline_daily
        WHERE dif IS NOT NULL AND dea IS NOT NULL
    ),
    latest_daily AS (
        SELECT * FROM daily_with_lag WHERE date = @analysis_date
    ),
    
    -- =====================================================
    -- 第五部分：顶背离检测（近20日，含衰减计算）
    -- =====================================================
    top_div_raw AS (
        SELECT 
            code, date, [close], dif, prev_close, prev_dif_td,
            -- 顶背离条件：价格新高，DIF未新高，且DIF>0（零轴上方）或刚死叉
            CASE 
                WHEN [close] > prev_close AND dif < prev_dif_td AND dif > 0 THEN 1 
                ELSE 0 
            END AS is_top_div
        FROM daily_with_lag
        WHERE date > DATEADD(day, -@top_div_decay_days, @analysis_date) 
          AND date <= @analysis_date
    ),
    top_div_summary AS (
        SELECT 
            code,
            MAX(is_top_div) AS has_top_divergence,
            MIN(CASE WHEN is_top_div = 1 THEN date END) AS first_top_div_date,
            MAX(CASE WHEN is_top_div = 1 AND date = @analysis_date THEN 1 ELSE 0 END) AS is_new_top_div
        FROM top_div_raw
        GROUP BY code
    ),
    
    -- =====================================================
    -- 第六部分：资金流向数据
    -- =====================================================
    money_flow_data AS (
        SELECT code, net_inflow_5d 
        FROM daily_money_flow 
        WHERE date = @analysis_date
    ),
    
    -- =====================================================
    -- 第七部分：收益率数据
    -- =====================================================
    stock_ret AS (SELECT code, ret_20d FROM daily_ret_20d WHERE date = @analysis_date),
    index_ret_sh AS (SELECT ret_20d FROM daily_ret_20d WHERE code = 'sh.000001' AND date = @analysis_date),
    index_ret_sz AS (SELECT ret_20d FROM daily_ret_20d WHERE code = 'sz.399001' AND date = @analysis_date),
    
    -- =====================================================
    -- 第八部分：股票名称
    -- =====================================================
    stock_info AS (SELECT code AS code_with_prefix, code_name FROM stock_basic),

    -- =====================================================
    -- 第九部分：核心计算CTE
    -- =====================================================
    final_calc AS (
        SELECT 
            bp.code,
            si.code_name,
            ld.[close] AS curr_price,
            
            -- ----- 底背离核心因子 -----
            ISNULL(div.divergence_structure_score, 0) AS divergence_structure_score,
            ISNULL(div.signal_phase, '') AS signal_phase,
            ISNULL(div.risk_count, 0) AS risk_count,
            ISNULL(div.days_since_golden, 0) AS days_since_golden,
            
            -- ----- 原有全局因子 -----
            CASE 
                WHEN ld.dif >= 0 THEN 15 
                WHEN ld.dif >= -0.15 THEN 12 
                WHEN ld.dif >= -0.30 THEN 9 
                WHEN ld.dif >= -0.50 THEN 5 
                ELSE 0 
            END AS dif_position_score,
            
            CASE 
                WHEN ld.dif > ld.dea AND (ld.dif - ld.prev_dif) > 0.05 THEN 10 
                WHEN ld.dif > ld.dea AND (ld.dif - ld.prev_dif) > 0.02 THEN 7 
                WHEN ld.dif > ld.dea AND (ld.dif - ld.prev_dif) > 0 THEN 4 
                ELSE 0 
            END AS golden_strength_score,
            
            CASE 
                WHEN ld.[close] > ld.ma20 AND ld.ma20 > ld.ma60 THEN 10
                WHEN ld.[close] > ld.ma20 THEN 7
                WHEN ld.[close] > ld.ma60 THEN 4
                ELSE 0 
            END AS ma_position_score,
            
            CASE 
                WHEN ld.volume_5d_ago > 0 THEN
                    CASE 
                        WHEN ld.dif > ld.dea AND ld.volume * 1.0 / ld.volume_5d_ago > 1.5 AND ld.[close] > ld.[open] THEN 10
                        WHEN ld.dif > ld.dea AND ld.volume * 1.0 / ld.volume_5d_ago > 1.2 THEN 7
                        WHEN ld.volume * 1.0 / ld.volume_5d_ago > 0.8 
                             AND (ld.[close] - ld.low) / NULLIF(ld.high - ld.low, 0) > 0.5 THEN 6
                        WHEN ld.volume * 1.0 / ld.volume_5d_ago < 0.6 AND ld.[close] > ld.[open] THEN 5
                        ELSE 2
                    END
                ELSE 2
            END AS volume_quality_score,
            
            -- ----- 新增因子 -----
            CASE 
                WHEN ISNULL(mf.net_inflow_5d, 0) > 50000000 THEN 10
                WHEN ISNULL(mf.net_inflow_5d, 0) > 20000000 THEN 7
                WHEN ISNULL(mf.net_inflow_5d, 0) > 0 THEN 4
                ELSE 0
            END AS money_flow_score,
            
            CASE 
                WHEN ld.volatility_20d / NULLIF(ld.[close], 0) < 0.02 THEN 10
                WHEN ld.volatility_20d / NULLIF(ld.[close], 0) < 0.03 THEN 7
                WHEN ld.volatility_20d / NULLIF(ld.[close], 0) < 0.04 THEN 4
                ELSE 0
            END AS low_volatility_score,
            
            0 AS corr_price_volume_score,
            
            -- ----- 周线趋势因子 -----
            1 AS has_golden_cross_weekly,
            ROUND((bp.[close] - bp.ma5) / NULLIF(bp.ma5, 0), 4) AS trend_strength_weekly,
            ROUND((bp.dif - bp.dea) / NULLIF(bp.[close], 0), 4) AS macd_quality_weekly,
            ROUND(sr.ret_20d - CASE WHEN SUBSTRING(bp.code, 1, 2) = 'sh' 
                                    THEN ir_sh.ret_20d ELSE ir_sz.ret_20d END, 4) AS relative_strength_20d,
            
            -- ----- 追高过滤字段 -----
            ld.low_3d_ex,
            ld.low_5d_ex,
            ld.high_20d_ex,
            ld.high_60d_ex,
            ISNULL(ld.rsi6, 50) AS rsi6,
            
            -- ----- 顶背离惩罚（含衰减）-----
            CASE 
                WHEN td.has_top_divergence = 1 THEN 
                    @penalty_top_divergence * 
                    CASE 
                        WHEN DATEDIFF(day, td.first_top_div_date, @analysis_date) >= @top_div_decay_days THEN 0
                        ELSE 1.0 - DATEDIFF(day, td.first_top_div_date, @analysis_date) * 1.0 / @top_div_decay_days
                    END
                ELSE 0 
            END AS top_divergence_penalty,
            
            -- ----- 是否当日新出现顶背离（用于卖出信号）-----
            ISNULL(td.is_new_top_div, 0) AS has_new_top_divergence,
            
            -- ----- 底背离时间衰减系数 -----
            CASE 
                WHEN ISNULL(div.days_since_golden, 0) >= @decay_days THEN 0
                ELSE 1.0 - ISNULL(div.days_since_golden, 0) * 1.0 / @decay_days
            END AS decay_factor,
            
            -- ----- 风险折扣系数 -----
            CASE 
                WHEN ISNULL(div.risk_count, 0) >= 5 THEN 0.2
                ELSE 1.0 - ISNULL(div.risk_count, 0) * @risk_discount_factor
            END AS risk_discount

        FROM base_pool bp
        LEFT JOIN div_data div ON bp.code = div.code
        LEFT JOIN latest_daily ld ON bp.code = ld.code
        LEFT JOIN money_flow_data mf ON bp.code = mf.code
        LEFT JOIN top_div_summary td ON bp.code = td.code
        LEFT JOIN stock_ret sr ON bp.code = sr.code
        CROSS JOIN index_ret_sh ir_sh
        CROSS JOIN index_ret_sz ir_sz
        LEFT JOIN stock_info si ON si.code_with_prefix = bp.code
        WHERE ld.code IS NOT NULL
    )

    -- =====================================================
    -- 第十部分：最终插入（应用过滤和综合得分计算）
    -- =====================================================
    INSERT INTO dbo.quant_signal_snapshot (
        analysis_date, stock_code, stock_name, curr_price,
        divergence_structure_score, signal_phase, risk_count,
        dif_position_score, golden_strength_score, ma_position_score, volume_quality_score,
        money_flow_score, low_volatility_score, corr_price_volume_score,
        has_golden_cross_weekly, trend_strength_weekly, macd_quality_weekly, relative_strength_20d,
        low_3d_ex, low_5d_ex, high_20d_ex, rsi6,
        top_divergence_penalty, has_new_top_divergence,
        final_score
    )
    SELECT 
        @analysis_date,
        code,
        code_name,
        curr_price,
        divergence_structure_score,
        signal_phase,
        risk_count,
        dif_position_score,
        golden_strength_score,
        ma_position_score,
        volume_quality_score,
        money_flow_score,
        low_volatility_score,
        corr_price_volume_score,
        1,
        trend_strength_weekly,
        macd_quality_weekly,
        relative_strength_20d,
        low_3d_ex,
        low_5d_ex,
        high_20d_ex,
        rsi6,
        top_divergence_penalty,
        has_new_top_divergence,
        final_score
    FROM (
        SELECT 
            *,
            -- 综合得分计算（含顶背离扣分）
            (divergence_structure_score * decay_factor * risk_discount) * @w_divergence
            + dif_position_score * @w_dif_pos
            + golden_strength_score * @w_golden_str
            + ma_position_score * @w_ma_pos
            + volume_quality_score * @w_volume
            + money_flow_score * @w_money_flow
            + low_volatility_score * @w_low_vol
            + corr_price_volume_score * @w_corr
            + trend_strength_weekly * 100 * @w_trend
            + macd_quality_weekly * 100 * @w_macd
            + relative_strength_20d * @w_relative
            + @bonus_golden_cross
            + CASE WHEN signal_phase = '已金叉' THEN @bonus_phase_golden 
                   WHEN signal_phase = '即将金叉' THEN @bonus_phase_near ELSE 0 END
            + top_divergence_penalty
            AS final_score
        FROM final_calc
    ) AS scored
    WHERE (curr_price - low_3d_ex) / NULLIF(low_3d_ex, 0) < @max_gain_3d
      AND (curr_price - low_5d_ex) / NULLIF(low_5d_ex, 0) < @max_gain_5d
      AND (high_20d_ex - curr_price) / NULLIF(high_20d_ex, 0) >= @min_high_distance
      AND rsi6 < @max_rsi
    ORDER BY final_score DESC;

    -- =====================================================
    -- 返回当日结果
    -- =====================================================
    SELECT stock_code, stock_name, signal_phase, final_score, top_divergence_penalty, has_new_top_divergence
    FROM dbo.quant_signal_snapshot
    WHERE analysis_date = @analysis_date
    ORDER BY final_score DESC;

END
GO
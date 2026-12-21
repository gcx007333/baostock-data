USE BaostockData;
GO
-- =====================================================
-- 策略名称：错杀反弹股票筛选（最终修正版）
-- =====================================================

DECLARE @analysis_date DATE = '2026-04-08';

WITH 
-- =====================================================
-- 1. 大盘数据
-- =====================================================
market_with_rn AS (
    SELECT 
        [date],
        [close],
        [volume],
        ROW_NUMBER() OVER (ORDER BY [date]) as [rn]
    FROM [kline_daily]
    WHERE [code] = 'sh.000001'
),

market_trend AS (
    SELECT 
        m1.[date],
        m1.[close],
        m5.[close] as [close_5d_ago],
        (m1.[close] / NULLIF(m5.[close], 0) - 1) * 100 as [market_ret_5d],
        (
            SELECT AVG(m2.[volume] * 1.0)
            FROM market_with_rn m2
            WHERE m2.[rn] BETWEEN m1.[rn] - 5 AND m1.[rn] - 1
              AND m2.[rn] >= 1
        ) as [avg_volume_5d]
    FROM market_with_rn m1
    LEFT JOIN market_with_rn m5 ON m5.[rn] = m1.[rn] - 5
    WHERE m1.[date] = @analysis_date
),

-- =====================================================
-- 2. 个股数据（修正：先取历史数据，再计算窗口函数）
-- =====================================================
stock_data_with_lag AS (
    SELECT 
        [code],
        [date],
        [close],
        [volume],
        [turn],
        [peTTM],
        [pbMRQ],
        [rsi6],
        [ma20],
		[ma60],
        [isST],
        -- 前5日收盘价
        LAG([close], 5) OVER (PARTITION BY [code] ORDER BY [date]) as [close_5d_ago],
        -- 前20日收盘价
        LAG([close], 20) OVER (PARTITION BY [code] ORDER BY [date]) as [close_20d_ago],
        -- 前5日平均成交量
        AVG([volume]) OVER (
            PARTITION BY [code] 
            ORDER BY [date] 
            ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING
        ) as [avg_volume_5d]
    FROM [kline_daily]
    WHERE [date] <= @analysis_date
      AND [date] >= DATEADD(day, -90, @analysis_date)  -- 取最近90天，确保有足够历史数据
      AND [code] NOT LIKE 'sh.688%'
      AND [code] NOT LIKE 'sz.300%'
      AND [code] NOT LIKE 'sz.399%'
),

-- 取当天数据，且确保有5日前数据
stock_data AS (
    SELECT 
        [code],
        [date],
        [close],
        [volume],
        [turn],
        [peTTM],
        [pbMRQ],
        [rsi6],
        [ma20],
		[ma60],
        [close_5d_ago],
        [close_20d_ago],
        [avg_volume_5d]
    FROM stock_data_with_lag
    WHERE [date] = @analysis_date
      AND [close_5d_ago] IS NOT NULL  -- 必须有5日前数据
),

-- =====================================================
-- 3. 计算个股涨跌幅和量比
-- =====================================================
stock_ret AS (
    SELECT 
        [code],
		[date],
        [close] as [current_close],
        [volume] as [current_volume],
        [turn],
        [peTTM],
        [pbMRQ],
        [rsi6],
        [ma20],
		[ma60],
        [close_5d_ago],
        [close_20d_ago],
        -- 5日跌幅
        ([close] / NULLIF([close_5d_ago], 0) - 1) * 100 as [stock_ret_5d],
        -- 20日跌幅
        ([close] / NULLIF([close_20d_ago], 0) - 1) * 100 as [stock_ret_20d],
        -- 量比
        [volume] * 1.0 / NULLIF([avg_volume_5d], 0) as [volume_ratio]
    FROM [stock_data]
),

-- =====================================================
-- 4. 乖离率
-- =====================================================
deviation AS (
    SELECT 
        [code],
        ([current_close] - [ma20]) / NULLIF([ma20], 0) * 100 as [deviation_ma20]
    FROM [stock_ret]
),

-- =====================================================
-- 5. 资金流向
-- =====================================================
money_flow AS (
    SELECT 
        [code],
        [net_inflow_5d]
    FROM [daily_money_flow]
    WHERE [date] = @analysis_date
),

-- =====================================================
-- 6. 基础股票池（过滤）
-- =====================================================
base_stocks AS (
    SELECT 
        sr.[code],
        sr.[current_close] as [latest_price],
        sr.[turn] as [turnover_rate],
        --sr.[peTTM] as [pe],
        --sr.[pbMRQ] as [pb],
		dms.[pe_ttm] as [pe],
        dms.[pb] as [pb],
        sr.[rsi6],
        sr.[stock_ret_5d],
        sr.[stock_ret_20d],
        sr.[volume_ratio],
        d.[deviation_ma20],
        mf.[net_inflow_5d]
    FROM [stock_ret] sr
    LEFT JOIN [deviation] d ON sr.[code] = d.[code]
    LEFT JOIN [money_flow] mf ON sr.[code] = mf.[code]
	LEFT JOIN [daily_market_snapshot] dms ON sr.[code] = dms.[code] AND sr.[date] = dms.[date]
    WHERE dms.[pe_ttm] > 0 AND dms.[pe_ttm] < 40
      AND dms.[pb] > 0 AND dms.[pb] < 5
      AND sr.[turn] > 0.5
      AND sr.[stock_ret_5d] < 0
	  AND sr.[current_close] > sr.[ma60] * 0.95  -- 允许跌破5%，但不能太多
),

-- =====================================================
-- 7. 综合评分
-- =====================================================
final_scores AS (
    SELECT 
        b.[code],
        b.[latest_price],
        b.[turnover_rate],
        b.[pe],
        b.[pb],
        b.[rsi6],
        ROUND(b.[stock_ret_5d], 2) as [stock_ret_5d],
        ROUND(b.[stock_ret_20d], 2) as [stock_ret_20d],
        ROUND(b.[volume_ratio], 2) as [volume_ratio],
        ROUND(b.[deviation_ma20], 2) as [deviation_ma20],
        ROUND(ISNULL(b.[net_inflow_5d], 0) / 10000, 2) as [net_inflow_5d_亿],
        ROUND(b.[stock_ret_5d] - ISNULL(mt.[market_ret_5d], 0), 2) as [excess_drop_5d],
        
        -- 超跌分（30分）
        CASE 
            WHEN b.[stock_ret_5d] < -15 THEN 30
            WHEN b.[stock_ret_5d] < -12 THEN 25
            WHEN b.[stock_ret_5d] < -10 THEN 22
            WHEN b.[stock_ret_5d] < -8 THEN 18
            WHEN b.[stock_ret_5d] < -5 THEN 12
            ELSE 0
        END as [score_drop],
        
        -- 错杀分（20分）
        CASE 
            WHEN b.[pe] BETWEEN 10 AND 20 AND b.[pb] BETWEEN 1 AND 2.5 THEN 20
            WHEN b.[pe] BETWEEN 8 AND 25 AND b.[pb] BETWEEN 0.8 AND 3 THEN 16
            WHEN b.[pe] BETWEEN 5 AND 30 AND b.[pb] BETWEEN 0.5 AND 4 THEN 12
            ELSE 8
        END as [score_fundamental],
        
        -- 缩量分（25分）
        CASE 
            WHEN b.[volume_ratio] < 0.7 AND b.[stock_ret_5d] < -8 THEN 25
            WHEN b.[volume_ratio] < 0.8 AND b.[stock_ret_5d] < -5 THEN 22
            WHEN b.[volume_ratio] < 0.9 AND b.[stock_ret_5d] < -3 THEN 18
            WHEN b.[volume_ratio] BETWEEN 0.9 AND 1.2 AND b.[stock_ret_5d] < -3 THEN 12
            WHEN b.[volume_ratio] > 1.5 AND b.[stock_ret_5d] < -5 THEN 5
            ELSE 10
        END as [score_volume],
        
        -- 资金承接分（15分）
        CASE 
            WHEN ISNULL(b.[net_inflow_5d], 0) > 5000 AND b.[stock_ret_5d] < -5 THEN 15
            WHEN ISNULL(b.[net_inflow_5d], 0) > 3000 AND b.[stock_ret_5d] < -3 THEN 12
            WHEN ISNULL(b.[net_inflow_5d], 0) > 1000 AND b.[stock_ret_5d] < 0 THEN 8
            WHEN ISNULL(b.[net_inflow_5d], 0) > 0 AND b.[stock_ret_5d] < 0 THEN 5
            ELSE 0
        END as [score_money],
        
        -- RSI超卖分（10分）
        CASE 
            WHEN b.[rsi6] < 20 THEN 10
            WHEN b.[rsi6] < 25 THEN 8
            WHEN b.[rsi6] < 30 THEN 6
            WHEN b.[rsi6] < 35 THEN 4
            ELSE 0
        END as [score_rsi],
        
        -- 总分
        ROUND(
            (CASE WHEN b.[stock_ret_5d] < -15 THEN 30
                  WHEN b.[stock_ret_5d] < -12 THEN 25
                  WHEN b.[stock_ret_5d] < -10 THEN 22
                  WHEN b.[stock_ret_5d] < -8 THEN 18
                  WHEN b.[stock_ret_5d] < -5 THEN 12
                  ELSE 0 END)
            + (CASE WHEN b.[pe] BETWEEN 10 AND 20 AND b.[pb] BETWEEN 1 AND 2.5 THEN 20
                    WHEN b.[pe] BETWEEN 8 AND 25 AND b.[pb] BETWEEN 0.8 AND 3 THEN 16
                    WHEN b.[pe] BETWEEN 5 AND 30 AND b.[pb] BETWEEN 0.5 AND 4 THEN 12
                    ELSE 8 END)
            + (CASE WHEN b.[volume_ratio] < 0.7 AND b.[stock_ret_5d] < -8 THEN 25
                    WHEN b.[volume_ratio] < 0.8 AND b.[stock_ret_5d] < -5 THEN 22
                    WHEN b.[volume_ratio] < 0.9 AND b.[stock_ret_5d] < -3 THEN 18
                    WHEN b.[volume_ratio] BETWEEN 0.9 AND 1.2 AND b.[stock_ret_5d] < -3 THEN 12
                    WHEN b.[volume_ratio] > 1.5 AND b.[stock_ret_5d] < -5 THEN 5
                    ELSE 10 END)
            + (CASE WHEN ISNULL(b.[net_inflow_5d], 0) > 5000 AND b.[stock_ret_5d] < -5 THEN 15
                    WHEN ISNULL(b.[net_inflow_5d], 0) > 3000 AND b.[stock_ret_5d] < -3 THEN 12
                    WHEN ISNULL(b.[net_inflow_5d], 0) > 1000 AND b.[stock_ret_5d] < 0 THEN 8
                    WHEN ISNULL(b.[net_inflow_5d], 0) > 0 AND b.[stock_ret_5d] < 0 THEN 5
                    ELSE 0 END)
            + (CASE WHEN b.[rsi6] < 20 THEN 10
                    WHEN b.[rsi6] < 25 THEN 8
                    WHEN b.[rsi6] < 30 THEN 6
                    WHEN b.[rsi6] < 35 THEN 4
                    ELSE 0 END),
        2) as [total_score],
        
        -- 选股理由
        CASE 
            WHEN b.[volume_ratio] < 0.7 AND b.[stock_ret_5d] < -10 THEN '极度缩量超跌+最佳反弹标的'
            WHEN b.[volume_ratio] < 0.8 AND b.[stock_ret_5d] < -8 THEN '缩量下跌+抛压衰竭'
            WHEN b.[volume_ratio] < 0.85 AND ISNULL(b.[net_inflow_5d], 0) > 2000 THEN '缩量+资金流入'
            WHEN b.[rsi6] < 25 AND b.[volume_ratio] < 0.9 THEN 'RSI超卖+缩量'
            WHEN b.[stock_ret_5d] < -10 AND b.[volume_ratio] < 1 THEN '超跌+缩量'
            ELSE '缩量调整潜力股'
        END as [reason]
        
    FROM [base_stocks] b
    CROSS JOIN [market_trend] mt
    WHERE b.[stock_ret_5d] < mt.[market_ret_5d]   -- 跌幅大于大盘
      AND b.[rsi6] < 40                            -- RSI超卖  
)

-- =====================================================
-- 8. 最终输出
-- =====================================================
SELECT TOP 100
    fs.[code],
	sb.[code_name],
	ssm.sector_name,
    ROUND([latest_price], 2) as [price],
    [stock_ret_5d] as [ret_5d],
    [excess_drop_5d] as [excess_drop],
    [volume_ratio] as [vol_ratio],
    [deviation_ma20] as [deviation],
    [turnover_rate] as [turnover],
    [net_inflow_5d_亿] as [net_inflow],
    [pe],
    [pb],
    [rsi6],
    [total_score],
    [reason]
FROM [final_scores] fs
LEFT JOIN stock_basic sb ON sb.[code] = fs.[code]
LEFT JOIN stock_sector_mapping ssm ON ssm.code = substring (fs.code, 4, 6) and sector_type = 'industry'
WHERE [total_score] >= 50
ORDER BY
[rsi6] ASC,
[volume_ratio] ASC,
[total_score] DESC,
    [excess_drop_5d] ASC;
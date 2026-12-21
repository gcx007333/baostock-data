USE BaostockData;
GO
-- =====================================================
-- 策略名称：错杀反弹股票筛选 - 23日前30只股票在24日的涨跌幅
-- =====================================================

DECLARE @analysis_date_23 DATE = '2026-03-23';
DECLARE @analysis_date_24 DATE = '2026-03-24';

-- =====================================================
-- 1. 23日的大盘数据
-- =====================================================
WITH market_with_rn_23 AS (
    SELECT 
        [date],
        [close],
        [volume],
        ROW_NUMBER() OVER (ORDER BY [date]) as [rn]
    FROM [kline_daily]
    WHERE [code] = 'sh.000001'
),

market_trend_23 AS (
    SELECT 
        m1.[date],
        m1.[close],
        m5.[close] as [close_5d_ago],
        (m1.[close] / NULLIF(m5.[close], 0) - 1) * 100 as [market_ret_5d],
        (
            SELECT AVG(m2.[volume] * 1.0)
            FROM market_with_rn_23 m2
            WHERE m2.[rn] BETWEEN m1.[rn] - 5 AND m1.[rn] - 1
              AND m2.[rn] >= 1
        ) as [avg_volume_5d]
    FROM market_with_rn_23 m1
    LEFT JOIN market_with_rn_23 m5 ON m5.[rn] = m1.[rn] - 5
    WHERE m1.[date] = @analysis_date_23
),

-- =====================================================
-- 2. 23日个股数据
-- =====================================================
stock_data_with_lag_23 AS (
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
        LAG([close], 5) OVER (PARTITION BY [code] ORDER BY [date]) as [close_5d_ago],
        LAG([close], 20) OVER (PARTITION BY [code] ORDER BY [date]) as [close_20d_ago],
        AVG([volume]) OVER (
            PARTITION BY [code] 
            ORDER BY [date] 
            ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING
        ) as [avg_volume_5d]
    FROM [kline_daily]
    WHERE [date] <= @analysis_date_23
      AND [date] >= DATEADD(day, -90, @analysis_date_23)
      AND [code] NOT LIKE 'sh.688%'
      AND [code] NOT LIKE 'sz.300%'
      AND [code] NOT LIKE 'sz.399%'
),

stock_data_23 AS (
    SELECT 
        [code],
        [close] as [current_close_23],
        [volume] as [current_volume_23],
        [turn],
        [peTTM],
        [pbMRQ],
        [rsi6],
        [ma20],
        [ma60],
        [close_5d_ago],
        [close_20d_ago],
        [avg_volume_5d]
    FROM stock_data_with_lag_23
    WHERE [date] = @analysis_date_23
      AND [close_5d_ago] IS NOT NULL
),

-- =====================================================
-- 3. 23日计算个股涨跌幅和量比
-- =====================================================
stock_ret_23 AS (
    SELECT 
        [code],
        [current_close_23],
        [current_volume_23],
        [turn],
        [peTTM],
        [pbMRQ],
        [rsi6],
        [ma20],
        [ma60],
        [close_5d_ago],
        [close_20d_ago],
        ([current_close_23] / NULLIF([close_5d_ago], 0) - 1) * 100 as [stock_ret_5d],
        ([current_close_23] / NULLIF([close_20d_ago], 0) - 1) * 100 as [stock_ret_20d],
        [current_volume_23] * 1.0 / NULLIF([avg_volume_5d], 0) as [volume_ratio]
    FROM [stock_data_23]
),

-- =====================================================
-- 4. 23日乖离率
-- =====================================================
deviation_23 AS (
    SELECT 
        [code],
        ([current_close_23] - [ma20]) / NULLIF([ma20], 0) * 100 as [deviation_ma20]
    FROM [stock_ret_23]
),

-- =====================================================
-- 5. 23日资金流向
-- =====================================================
money_flow_23 AS (
    SELECT 
        [code],
        [net_inflow_5d]
    FROM [daily_money_flow]
    WHERE [date] = @analysis_date_23
),

-- =====================================================
-- 6. 23日基础股票池
-- =====================================================
base_stocks_23 AS (
    SELECT 
        sr.[code],
        sr.[current_close_23],
        sr.[turn] as [turnover_rate],
        sr.[peTTM] as [pe],
        sr.[pbMRQ] as [pb],
        sr.[rsi6],
        sr.[stock_ret_5d],
        sr.[stock_ret_20d],
        sr.[volume_ratio],
        d.[deviation_ma20],
        mf.[net_inflow_5d]
    FROM [stock_ret_23] sr
    LEFT JOIN [deviation_23] d ON sr.[code] = d.[code]
    LEFT JOIN [money_flow_23] mf ON sr.[code] = mf.[code]
    WHERE sr.[peTTM] > 0 AND sr.[peTTM] < 40
      AND sr.[pbMRQ] > 0 AND sr.[pbMRQ] < 5
      AND sr.[turn] > 0.5
      AND sr.[stock_ret_5d] < 0
      AND sr.[current_close_23] > sr.[ma60] * 0.95
),

-- =====================================================
-- 7. 23日综合评分
-- =====================================================
final_scores_23 AS (
    SELECT 
        b.[code],
        b.[current_close_23] as [price_23],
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
        2) as [total_score]
        
    FROM [base_stocks_23] b
    CROSS JOIN [market_trend_23] mt
    WHERE b.[stock_ret_5d] < mt.[market_ret_5d]
      AND b.[rsi6] < 40
),

-- =====================================================
-- 8. 23日前30只股票（按RSI最低、量比最低、总分最高排序）
-- =====================================================
selected_stocks_23 AS (
    SELECT TOP 30
        fs.[code],
        fs.[price_23],
        fs.[stock_ret_5d],
        fs.[excess_drop_5d],
        fs.[volume_ratio],
        fs.[deviation_ma20],
        fs.[turnover_rate],
        fs.[net_inflow_5d_亿],
        fs.[pe],
        fs.[pb],
        fs.[rsi6],
        fs.[total_score]
    FROM [final_scores_23] fs
    WHERE [total_score] >= 50
    ORDER BY
	    fs.[volume_ratio] ASC,
	    fs.[excess_drop_5d] ASC,
	    fs.[total_score] DESC,
        fs.[rsi6] ASC
),

-- =====================================================
-- 9. 24日收盘价
-- =====================================================
price_24 AS (
    SELECT 
        [code],
        [close] as [price_24]
    FROM [kline_daily]
    WHERE [date] = @analysis_date_24
),

-- =====================================================
-- 10. 计算24日涨跌幅
-- =====================================================
final_result AS (
    SELECT 
        ss.[code],
        sb.[code_name],
        ss.[price_23],
        p24.[price_24],
        ROUND((p24.[price_24] / NULLIF(ss.[price_23], 0) - 1) * 100, 2) as [ret_24],
        ss.[stock_ret_5d] as [ret_5d_23],
        ss.[excess_drop_5d],
        ss.[volume_ratio] as [vol_ratio],
        ss.[deviation_ma20] as [deviation],
        ss.[turnover_rate] as [turnover],
        ss.[net_inflow_5d_亿] as [net_inflow],
        ss.[pe],
        ss.[pb],
        ss.[rsi6],
        ss.[total_score]
    FROM [selected_stocks_23] ss
    LEFT JOIN [price_24] p24 ON ss.[code] = p24.[code]
    LEFT JOIN [stock_basic] sb ON sb.[code] = ss.[code]
)

-- =====================================================
-- 11. 最终输出（23日前30只 + 24日涨跌幅）
-- =====================================================
SELECT 
    [code],
    [code_name],
    [price_23] as [price_03-23],
    [price_24] as [price_03-24],
    [ret_24] as [ret_24_%],
    [ret_5d_23] as [ret_5d_23_%],
    [excess_drop_5d] as [excess_drop_23],
    [vol_ratio] as [vol_ratio_23],
    [deviation] as [deviation_ma20_23],
    [turnover] as [turnover_23_%],
    [net_inflow] as [net_inflow_5d_亿_23],
    [pe],
    [pb],
    [rsi6],
    [total_score]
FROM [final_result]
WHERE [price_24] IS NOT NULL
ORDER BY [ret_24] DESC;
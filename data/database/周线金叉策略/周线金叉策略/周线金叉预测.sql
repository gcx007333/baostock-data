USE BaostockData;
GO

WITH 
target_date AS (
    SELECT '2026-07-16' as analysis_date
),

-- 1. 周线LAG（用于周线金叉判断）
week_with_lag AS (
    SELECT 
        code,
        date,
        ma5,
        ma10,
		ma30,
		[open],
        [close],
		high,
        low,
        volume,
        turn,
		dif,
		dea,
		macd,
        LAG(ma5) OVER (PARTITION BY code ORDER BY date) as prev_ma5,
        LAG(ma10) OVER (PARTITION BY code ORDER BY date) as prev_ma10,
        LAG(volume) OVER (PARTITION BY code ORDER BY date) as prev_volume,
		LAG(dif) OVER (PARTITION BY code ORDER BY date) as prev_dif,
        LAG(dea) OVER (PARTITION BY code ORDER BY date) as prev_dea,
        LAG(macd) OVER (PARTITION BY code ORDER BY date) as prev_macd,
		LAG([close]) OVER (PARTITION BY code ORDER BY date) as prev_close,
		LAG([open]) OVER (PARTITION BY code ORDER BY date) as prev_open,
		LAG(high) OVER (PARTITION BY code ORDER BY date) as prev_high,
		LAG(low) OVER (PARTITION BY code ORDER BY date) as prev_low,
		LAG(turn) OVER (PARTITION BY code ORDER BY date) as prev_turn
    FROM kline_weekly
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),

current_week AS (
    SELECT *
    FROM week_with_lag
    WHERE date = (SELECT analysis_date FROM target_date)
),

-- 2. 获取近5个交易日的日换手率（使用ROW_NUMBER排序）
daily_turnover AS (
    SELECT 
        code,
        date,
        turn,
        ROW_NUMBER() OVER (PARTITION BY code ORDER BY date DESC) as rn
    FROM kline_daily
    WHERE date <= (SELECT analysis_date FROM target_date)
      AND date > DATEADD(day, -10, (SELECT analysis_date FROM target_date))  -- 取前10天确保能拿到5个交易日
),
daily_turnover_pivot AS (
    SELECT 
        code,
        MAX(CASE WHEN rn = 1 THEN turn END) as turn_d0,   -- 信号日
        MAX(CASE WHEN rn = 2 THEN turn END) as turn_d1,   -- 前1天
        MAX(CASE WHEN rn = 3 THEN turn END) as turn_d2,   -- 前2天
        MAX(CASE WHEN rn = 4 THEN turn END) as turn_d3,   -- 前3天
        MAX(CASE WHEN rn = 5 THEN turn END) as turn_d4    -- 前4天
    FROM daily_turnover
    GROUP BY code
),

-- 3. 从预计算表获取股票20日涨幅
stock_ret AS (
    SELECT code, ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE date = t.analysis_date
),

-- 4. 获取指数20日涨幅
index_ret_sh AS (
    SELECT ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE code = 'sh.000001' AND date = t.analysis_date
),
index_ret_sz AS (
    SELECT ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE code = 'sz.399001' AND date = t.analysis_date
),

-- 5. 获取指数当日收盘价和30日均线
index_sh_today AS (
    SELECT [close], ma30
    FROM kline_daily
    WHERE code = 'sh.000001' AND date = (SELECT analysis_date FROM target_date)
),
index_sz_today AS (
    SELECT [close], ma30
    FROM kline_daily
    WHERE code = 'sz.399001' AND date = (SELECT analysis_date FROM target_date)
),

-- 6. 计算"即将金叉"信号
golden_cross_before AS (
    SELECT 
        cw.code,
        cw.date,
        cw.ma5,
        cw.ma10,
		cw.ma30,
        cw.[close],
        cw.low,
		cw.high,
        cw.volume,
		cw.turn,
        cw.prev_turn,
        cw.prev_ma5,
        cw.prev_ma10,
		cw.dif,
        cw.dea,
        cw.prev_dif,
        cw.prev_dea,
        CASE 
            WHEN cw.ma5 >= cw.ma10 * 0.99 
                 AND cw.prev_ma5 < cw.prev_ma10 * 0.99
            THEN 1 ELSE 0 
        END as is_before_cross,
        CASE 
            WHEN cw.dif <= cw.prev_dif AND cw.dea >= cw.prev_dea THEN 1
            ELSE 0 
        END as is_macd_death_risk,	
		CASE 
		    WHEN (cw.high - cw.low)/cw.[close] > 0.1 AND cw.[open] > cw.[close] THEN 1
			ELSE 0
		END as is_irregular_wave,
		CASE
			WHEN cw.prev_open < cw.prev_close 
			 AND cw.[open] < cw.[close] 
			 AND cw.[close] < cw.prev_close
			THEN 1
			ELSE 0
		END as is_continuous_fall,
		CASE
			WHEN cw.[close] < cw.ma5*0.99
			THEN 1
			ELSE 0
		END as is_under_ma5,
		CASE
			WHEN cw.[close] < 4 
			THEN 1
			ELSE 0
		END as is_cheep,
        ROUND((cw.ma5 - cw.ma10) / cw.ma10 * 100, 3) as ma_diff_percent,
        ROUND((cw.ma5 - cw.prev_ma5) / NULLIF(cw.prev_ma5, 0) * 100, 3) as ma5_growth_rate
    FROM current_week cw
),

-- 7. 合并数据
final_candidates AS (
    SELECT 
        gcb.*,
        sr.ret_20d as stock_ret_20d,
        CASE 
            WHEN SUBSTRING(gcb.code, 1, 2) = 'sh' THEN ir_sh.ret_20d
            WHEN SUBSTRING(gcb.code, 1, 2) = 'sz' THEN ir_sz.ret_20d
            ELSE NULL
        END as index_ret_20d,
        CASE 
            WHEN SUBSTRING(gcb.code, 1, 2) = 'sh' THEN ish.[close]
            WHEN SUBSTRING(gcb.code, 1, 2) = 'sz' THEN isz.[close]
            ELSE NULL
        END as index_close,
        CASE 
            WHEN SUBSTRING(gcb.code, 1, 2) = 'sh' THEN ish.ma30
            WHEN SUBSTRING(gcb.code, 1, 2) = 'sz' THEN isz.ma30
            ELSE NULL
        END as index_ma30,
		CASE 
        WHEN gcb.ma5_growth_rate > 0 AND gcb.[close] > gcb.ma5 THEN '强势信号'
        ELSE '一般信号'
        END as signal_strength
    FROM golden_cross_before gcb
    LEFT JOIN stock_ret sr ON gcb.code = sr.code
    LEFT JOIN index_ret_sh ir_sh ON 1=1
    LEFT JOIN index_ret_sz ir_sz ON 1=1
    CROSS JOIN index_sh_today ish
    CROSS JOIN index_sz_today isz
    WHERE gcb.is_before_cross = 1
	  AND gcb.is_macd_death_risk = 0
	  AND gcb.is_irregular_wave = 0
	  AND gcb.is_continuous_fall = 0
	  AND gcb.is_under_ma5 = 0
	  AND gcb.is_cheep = 0
)

-- 最终输出
SELECT
	fc.code,
	sb.code_name,
	dmf.net_inflow_instant,
	dmf.net_inflow_5d,
    fc.code,
	ssm.sector_name,
    fc.date,
    fc.ma5,
    fc.ma10,
    fc.[close],
    fc.low,
    -- 近5个交易日换手率
    ROUND(dtp.turn_d0, 2) as turn_t0,      -- 当日换手率
    ROUND(dtp.turn_d1, 2) as turn_t1,      -- 前1日换手率
    ROUND(dtp.turn_d2, 2) as turn_t2,      -- 前2日换手率
    ROUND(dtp.turn_d3, 2) as turn_t3,      -- 前3日换手率
    ROUND(dtp.turn_d4, 2) as turn_t4,      -- 前4日换手率
    -- 辅助统计
    ROUND((dtp.turn_d0 + dtp.turn_d1 + dtp.turn_d2 + dtp.turn_d3 + dtp.turn_d4) / 5, 2) as turn_avg_5d,  -- 5日均值
    ROUND((dtp.turn_d0 - dtp.turn_d4) / NULLIF(dtp.turn_d4, 0) * 100, 2) as turn_change_5d_pct,  -- 5日变化率
    fc.ma_diff_percent,
    fc.ma5_growth_rate,
    ROUND((fc.[close] - fc.ma5) / fc.ma5 * 100, 3) as price_to_ma5_pct,
    '即将金叉' as signal_type,
    NULL as distance_last_cross,
    fc.stock_ret_20d,
    fc.index_ret_20d,
    fc.index_close,
    fc.index_ma30,
    CASE 
        WHEN fc.stock_ret_20d > fc.index_ret_20d THEN 1 
        ELSE 0 
    END as beat_index
FROM final_candidates fc 
LEFT JOIN stock_basic sb ON sb.code = fc.code
LEFT JOIN daily_money_flow dmf ON dmf.code = fc.code AND dmf.date = fc.date
LEFT JOIN stock_sector_mapping ssm ON ssm.code = SUBSTRING(fc.code, 4, 6) and sector_type = 'industry'
LEFT JOIN daily_turnover_pivot dtp ON dtp.code = fc.code
WHERE 1=1
  AND sb.code_name NOT Like '%ST%'
  AND fc.stock_ret_20d > fc.index_ret_20d
  AND fc.stock_ret_20d IS NOT NULL
  AND fc.index_ret_20d IS NOT NULL
  AND fc.code NOT LIKE 'sh.688%'
  AND fc.code NOT LIKE 'sz.300%'
  AND fc.code NOT LIKE 'sz.301%'
  AND fc.code NOT LIKE 'sz.302%'
ORDER BY sector_name, ma5_growth_rate desc;
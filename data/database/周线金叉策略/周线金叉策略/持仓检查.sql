USE BaostockData;
GO


-- =====================================================
-- 持仓股票动态卖出评估 (修正版)
-- =====================================================

DECLARE @analysis_date DATE = '2026-03-04';  -- 当前日期

-- 先用临时表存储持仓信息，避免重复计算
WITH 
-- 1. 获取当前持仓
current_positions AS (
    SELECT 
        code,
        stock_name,
        buy_date,
        buy_price,
        shares,
        hold_weeks,
        DATEDIFF(day, buy_date, @analysis_date) as hold_days,
        CAST(DATEDIFF(day, buy_date, @analysis_date) / 7.0 AS DECIMAL(5,1)) as hold_weeks_actual
    FROM portfolio_positions
    WHERE status = 'holding'
),

-- 2. 获取持仓股票今日的日线数据
today_data AS (
    SELECT 
        kd.code,
        kd.date,
        kd.[close] as current_price,
        kd.ma5,
        kd.ma10,
        kd.ma20,
        kd.ma30,
        kd.volume,
        kd.dif,
        kd.dea,
        -- 均线状态
        CASE WHEN kd.ma5 > kd.ma10 THEN 1 ELSE 0 END as ma5_above_ma10,
        CASE WHEN kd.ma5 < kd.ma10 THEN 1 ELSE 0 END as is_death,
        -- MACD状态
        CASE WHEN kd.dif > kd.dea THEN 1 ELSE 0 END as macd_bull
    FROM kline_daily kd
    WHERE kd.date = @analysis_date
      AND kd.code IN (SELECT code FROM current_positions)
),

-- 3. 获取昨日数据（用于判断刚死叉）
yesterday_data AS (
    SELECT 
        kd.code,
        CASE WHEN kd.ma5 > kd.ma10 THEN 1 ELSE 0 END as yesterday_ma5_above_ma10,
        CASE WHEN kd.ma5 < kd.ma10 THEN 1 ELSE 0 END as yesterday_is_death
    FROM kline_daily kd
    WHERE kd.date = DATEADD(day, -1, @analysis_date)
      AND kd.code IN (SELECT code FROM current_positions)
),

-- 4. 获取5日前的成交量
volume_5d_ago AS (
    SELECT 
        kd.code,
        kd.volume as volume_5d_ago
    FROM kline_daily kd
    WHERE kd.date = DATEADD(day, -5, @analysis_date)
      AND kd.code IN (SELECT code FROM current_positions)
),

-- 5. 获取前5天的死叉状态（用于计算持续天数）
recent_days AS (
    SELECT 
        kd.code,
        kd.date,
        CASE WHEN kd.ma5 < kd.ma10 THEN 1 ELSE 0 END as is_death,
        ROW_NUMBER() OVER (PARTITION BY kd.code ORDER BY kd.date DESC) as days_ago
    FROM kline_daily kd
    WHERE kd.date <= @analysis_date 
      AND kd.date > DATEADD(day, -10, @analysis_date)
      AND kd.code IN (SELECT code FROM current_positions)
),

-- 6. 计算死叉持续天数
death_days_calc AS (
    SELECT 
        code,
        -- 计算连续死叉天数
        CASE 
            WHEN MAX(CASE WHEN days_ago = 1 THEN is_death ELSE 0 END) = 1 THEN
                CASE 
                    WHEN MAX(CASE WHEN days_ago = 2 THEN is_death ELSE 0 END) = 1 THEN
                        CASE 
                            WHEN MAX(CASE WHEN days_ago = 3 THEN is_death ELSE 0 END) = 1 THEN
                                CASE 
                                    WHEN MAX(CASE WHEN days_ago = 4 THEN is_death ELSE 0 END) = 1 THEN
                                        CASE 
                                            WHEN MAX(CASE WHEN days_ago = 5 THEN is_death ELSE 0 END) = 1 THEN 5
                                            ELSE 4
                                        END
                                    ELSE 3
                                END
                            ELSE 2
                        END
                    ELSE 1
                END
            ELSE 0
        END as continuous_death_days
    FROM recent_days
    WHERE days_ago <= 5
    GROUP BY code
),

-- 7. 获取前一日MACD状态
yesterday_macd AS (
    SELECT 
        kd.code,
        CASE WHEN kd.dif > kd.dea THEN 1 ELSE 0 END as prev_macd_bull
    FROM kline_daily kd
    WHERE kd.date = DATEADD(day, -1, @analysis_date)
      AND kd.code IN (SELECT code FROM current_positions)
),

-- 8. 获取周线数据
weekly_data AS (
    SELECT 
        kw.code,
        CASE WHEN kw.ma5 > kw.ma10 THEN 1 ELSE 0 END as week_ma5_above_ma10
    FROM kline_weekly kw
    WHERE kw.date = @analysis_date
      AND kw.code IN (SELECT code FROM current_positions)
),

-- 9. 获取前一周周线数据
prev_weekly_data AS (
    SELECT 
        kw.code,
        CASE WHEN kw.ma5 > kw.ma10 THEN 1 ELSE 0 END as prev_week_ma5_above_ma10
    FROM kline_weekly kw
    WHERE kw.date = (
        SELECT MAX(date) 
        FROM kline_weekly 
        WHERE code = kw.code AND date < @analysis_date
    )
      AND kw.code IN (SELECT code FROM current_positions)
),

-- 10. 获取大盘数据
market_data AS (
    SELECT 
        [close] as market_close,
        ma20 as market_ma20,
        ma30 as market_ma30,
        CASE 
            WHEN [close] < ma20 THEN '大盘风险-破MA20'
            WHEN [close] < ma30 THEN '大盘风险-破MA30'
            ELSE NULL
        END as market_risk_signal
    FROM kline_daily 
    WHERE code = 'sh.000001' AND date = @analysis_date
)

-- 11. 合并所有数据
SELECT 
    cp.code,
    cp.stock_name,
    CONVERT(VARCHAR(10), cp.buy_date, 23) as buy_date,
    ROUND(cp.buy_price, 2) as buy_price,
    ROUND(td.current_price, 2) as current_price,
    ROUND((td.current_price / cp.buy_price - 1) * 100, 2) as profit_percent,
    cp.hold_days,
    
    -- 技术状态
    ROUND(td.ma5, 2) as ma5,
    ROUND(td.ma10, 2) as ma10,
    ROUND((td.current_price - td.ma5) / td.ma5 * 100, 2) as pct_from_ma5,
    ROUND(td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1), 2) as volume_ratio,
    
    -- 死叉状态
    CASE 
        WHEN td.is_death = 0 THEN '金叉'
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 THEN '死叉(第1天)'
        WHEN td.is_death = 1 AND ddc.continuous_death_days <= 3 THEN '死叉(持续' + CAST(ddc.continuous_death_days AS VARCHAR) + '天)'
        WHEN td.is_death = 1 AND ddc.continuous_death_days > 3 THEN '死叉(超期' + CAST(ddc.continuous_death_days AS VARCHAR) + '天)'
        ELSE '纠缠'
    END as ma_status,
    
    -- 卖出信号
    LTRIM(RTRIM(
        ISNULL(
            CASE 
                WHEN (td.current_price / cp.buy_price - 1) * 100 >= 15 THEN '止盈-15% '
                WHEN (td.current_price / cp.buy_price - 1) * 100 >= 10 THEN '止盈-10% '
                WHEN (td.current_price / cp.buy_price - 1) * 100 >= 5 THEN '止盈-5% '
                ELSE ''
            END, ''
        ) +
        ISNULL(
            CASE 
                WHEN (td.current_price / cp.buy_price - 1) * 100 <= -8 THEN '止损-8% '
                WHEN (td.current_price / cp.buy_price - 1) * 100 <= -5 AND td.current_price < td.ma5 * 0.98 THEN '移动止损-跌破MA5 '
                ELSE ''
            END, ''
        ) +
        ISNULL(
            CASE 
                WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 THEN '日线死叉-刚发生 '
                WHEN td.is_death = 1 AND ddc.continuous_death_days <= 3 THEN '日线死叉-持续' + CAST(ddc.continuous_death_days AS VARCHAR) + '天 '
                WHEN td.is_death = 1 AND ddc.continuous_death_days > 3 THEN '日线死叉-超期' + CAST(ddc.continuous_death_days AS VARCHAR) + '天 '
                WHEN ISNULL(wd.week_ma5_above_ma10, 1) = 0 AND ISNULL(pwd.prev_week_ma5_above_ma10, 1) = 1 THEN '周线死叉 '
                ELSE ''
            END, ''
        ) +
        ISNULL(
            CASE 
                WHEN td.macd_bull = 0 AND ISNULL(ym.prev_macd_bull, 1) = 1 THEN 'MACD死叉 '
                ELSE ''
            END, ''
        ) +
        ISNULL(
            CASE 
                WHEN ABS((td.current_price / cp.buy_price - 1) * 100) <= 2 
                     AND td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 1.5 
                     AND td.current_price < td.ma5 THEN '放量滞涨-出货 '
                WHEN (td.current_price / cp.buy_price - 1) * 100 < -3 
                     AND td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 THEN '放量大跌-恐慌 '
                ELSE ''
            END, ''
        ) +
        ISNULL(
            CASE 
                WHEN (td.current_price - td.ma20) / td.ma20 * 100 > 15 THEN '超买-远离MA20 '
                WHEN (td.current_price - td.ma30) / td.ma30 * 100 > 20 THEN '超买-远离MA30 '
                ELSE ''
            END, ''
        ) +
        ISNULL(md.market_risk_signal, '')
    )) as sell_signals,
    
    -- 操作建议
    CASE 
        -- 强制卖出
        WHEN (td.current_price / cp.buy_price - 1) * 100 <= -8 THEN '强制卖出'
        WHEN (td.current_price / cp.buy_price - 1) * 100 >= 15 AND td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 THEN '强制卖出'
        WHEN td.current_price < td.ma5 * 0.95 AND td.ma5 < td.ma10 THEN '强制卖出'
        WHEN td.is_death = 1 AND ddc.continuous_death_days > 3 THEN '强制卖出'
        -- 强烈建议
        WHEN (td.current_price / cp.buy_price - 1) * 100 >= 10 THEN '强烈建议卖出'
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 AND (td.current_price / cp.buy_price - 1) * 100 > 0 THEN '强烈建议卖出'
        WHEN td.macd_bull = 0 AND td.ma5_above_ma10 = 0 THEN '强烈建议卖出'
        -- 建议卖出
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 THEN '建议卖出'
        WHEN td.is_death = 1 AND ddc.continuous_death_days <= 3 THEN '建议卖出'
        WHEN td.ma5_above_ma10 = 0 THEN '建议卖出'
        WHEN td.current_price < td.ma10 THEN '建议卖出'
        WHEN td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 AND (td.current_price / cp.buy_price - 1) * 100 < 0 THEN '建议卖出'
        -- 持有
        WHEN td.ma5_above_ma10 = 1 AND td.current_price > td.ma5 AND (td.current_price / cp.buy_price - 1) * 100 > 0 THEN '继续持有'
        ELSE '观望'
    END as action_suggestion,
    
    -- 优先级
    CASE 
        WHEN (td.current_price / cp.buy_price - 1) * 100 <= -8 THEN 1
        WHEN (td.current_price / cp.buy_price - 1) * 100 >= 15 AND td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 THEN 2
        WHEN td.current_price < td.ma5 * 0.95 AND td.ma5 < td.ma10 THEN 3
        WHEN td.is_death = 1 AND ddc.continuous_death_days > 3 THEN 3
        WHEN (td.current_price / cp.buy_price - 1) * 100 >= 10 THEN 4
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 AND (td.current_price / cp.buy_price - 1) * 100 > 0 THEN 4
        WHEN td.macd_bull = 0 AND td.ma5_above_ma10 = 0 THEN 5
        WHEN td.current_price < td.ma20 AND (td.current_price / cp.buy_price - 1) * 100 < -3 THEN 6
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 THEN 7
        WHEN td.is_death = 1 AND ddc.continuous_death_days <= 3 THEN 8
        WHEN td.ma5_above_ma10 = 0 THEN 7
        WHEN td.current_price < td.ma10 THEN 8
        WHEN td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 AND (td.current_price / cp.buy_price - 1) * 100 < 0 THEN 9
        ELSE 99
    END as priority,
    
    -- 预警等级
    CASE 
        WHEN (td.current_price / cp.buy_price - 1) * 100 <= -8 THEN '紧急止损'
        WHEN (td.current_price / cp.buy_price - 1) * 100 >= 15 AND td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 THEN '紧急止盈'
        WHEN td.current_price < td.ma5 * 0.95 AND td.ma5 < td.ma10 THEN '技术破位'
        WHEN td.is_death = 1 AND ddc.continuous_death_days > 3 THEN '死叉超期'
        WHEN (td.current_price / cp.buy_price - 1) * 100 >= 10 THEN '止盈线'
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 AND (td.current_price / cp.buy_price - 1) * 100 > 0 THEN '刚死叉有盈利'
        WHEN td.is_death = 1 AND ISNULL(yd.yesterday_is_death, 0) = 0 THEN '刚死叉'
        WHEN td.macd_bull = 0 AND td.ma5_above_ma10 = 0 THEN '双死叉'
        WHEN td.current_price < td.ma20 AND (td.current_price / cp.buy_price - 1) * 100 < -3 THEN '破20日线'
        WHEN td.is_death = 1 AND ddc.continuous_death_days <= 3 THEN '持续死叉'
        WHEN td.ma5_above_ma10 = 0 THEN '日线死叉'
        WHEN td.current_price < td.ma10 THEN '破10日线'
        WHEN td.volume * 1.0 / NULLIF(v5.volume_5d_ago, 1) > 2 AND (td.current_price / cp.buy_price - 1) * 100 < 0 THEN '放量下跌'
        ELSE '正常持有'
    END as warning_level

FROM current_positions cp
LEFT JOIN today_data td ON cp.code = td.code
LEFT JOIN yesterday_data yd ON cp.code = yd.code
LEFT JOIN volume_5d_ago v5 ON cp.code = v5.code
LEFT JOIN death_days_calc ddc ON cp.code = ddc.code
LEFT JOIN yesterday_macd ym ON cp.code = ym.code
LEFT JOIN weekly_data wd ON cp.code = wd.code
LEFT JOIN prev_weekly_data pwd ON cp.code = pwd.code
CROSS JOIN market_data md
ORDER BY 
    priority ASC,
    profit_percent DESC;
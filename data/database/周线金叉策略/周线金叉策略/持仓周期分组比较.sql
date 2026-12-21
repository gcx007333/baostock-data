USE HistoryData;
GO

-- =====================================================
-- 参数设置
-- =====================================================
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';

-- =====================================================
-- 主查询
-- =====================================================
WITH 
-- 1. 周线LAG数据
week_with_lag AS (
    SELECT 
        code,
        date,
        ma5,
        ma10,
        [close],
        LAG(ma5)  OVER (PARTITION BY code ORDER BY date) AS prev_ma5,
        LAG(ma10) OVER (PARTITION BY code ORDER BY date) AS prev_ma10
    FROM kline_weekly
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),

-- 2. 周线即将金叉信号
weekly_signal AS (
    SELECT 
        code,
        date AS signal_date,
        ma5,
        ma10,
        [close] AS weekly_close,
        CASE 
            WHEN ma5 < ma10 
             AND (ma10 - ma5) / NULLIF(ma10, 0) <= 0.01
             AND (prev_ma10 - prev_ma5) / NULLIF(prev_ma10, 0) > 0.01
            THEN 1 
            ELSE 0 
        END AS is_before_cross,
        ROUND((ma5 - ma10) / NULLIF(ma10, 0) * 100, 3) AS ma_diff_pct
    FROM week_with_lag
    WHERE date BETWEEN @start_date AND @end_date
),

-- 3. 底背离信号（不做过期限制，只要当天有底背离记录即可）
divergence_signal AS (
    SELECT DISTINCT
        analysis_date,
        code
    FROM divergence_signal_history_v2
    WHERE analysis_date BETWEEN @start_date AND @end_date
      AND low_date_2nd IS NOT NULL
),

-- 4. 合并信号：当天同时满足周线即将金叉 + 底背离
-- 4. 合并信号：当天同时满足周线即将金叉 + 底背离
combined_signal AS (
    SELECT 
        w.signal_date,
        w.code,
        w.ma5,
        w.ma10,
        w.weekly_close,
        w.ma_diff_pct
    FROM weekly_signal w
    INNER JOIN divergence_signal d 
        ON w.code = d.code 
        AND w.signal_date = d.analysis_date
    WHERE w.is_before_cross = 1
      AND w.code NOT LIKE 'sh.688%'
      AND w.code NOT LIKE 'sz.300%'
      AND w.code NOT LIKE 'sz.301%'
      AND w.code NOT LIKE 'sz.302%'
      AND w.code NOT LIKE 'sz.399%'
      AND w.code NOT LIKE 'sh.000%'
),

-- 5. 日线排序
daily_ranked AS (
    SELECT 
        code,
        date,
        [close],
        ROW_NUMBER() OVER (PARTITION BY code ORDER BY date) AS rn
    FROM kline_daily
    WHERE date >= @start_date
),

-- 6. 信号日对应的日线序号
signal_with_rn AS (
    SELECT 
        cs.*,
        dr.rn AS signal_rn,
        dr.[close] AS signal_close
    FROM combined_signal cs
    LEFT JOIN daily_ranked dr 
        ON cs.code = dr.code 
        AND cs.signal_date = dr.date
),

-- 7. 计算未来N日收益
future_returns AS (
    SELECT 
        s.signal_date,
        s.code,
        s.ma5,
        s.ma10,
        s.weekly_close,
        s.ma_diff_pct,
        s.signal_close,
        YEAR(s.signal_date) AS signal_year,
        -- 持仓1天（次日收盘卖出）
        (d1.[close] - s.signal_close) / NULLIF(s.signal_close, 0) AS ret_1d,
        -- 持仓5天
        (d5.[close] - s.signal_close) / NULLIF(s.signal_close, 0) AS ret_5d,
        -- 持仓10天
        (d10.[close] - s.signal_close) / NULLIF(s.signal_close, 0) AS ret_10d
    FROM signal_with_rn s
    LEFT JOIN daily_ranked d1 
        ON s.code = d1.code AND d1.rn = s.signal_rn + 1
    LEFT JOIN daily_ranked d5 
        ON s.code = d5.code AND d5.rn = s.signal_rn + 5
    LEFT JOIN daily_ranked d10 
        ON s.code = d10.code AND d10.rn = s.signal_rn + 10
)

-- =====================================================
-- 8. 按年份 + 持仓天数分组统计
-- =====================================================
SELECT 
    signal_year,
    hold_period,
    signal_count,
    valid_count,
    avg_return_pct,
    min_return_pct,
    max_return_pct,
    std_return_pct,
    win_rate_pct
FROM (
    SELECT 
        signal_year,
        '持仓1天' AS hold_period,
        COUNT(*) AS signal_count,
        COUNT(ret_1d) AS valid_count,
        ROUND(AVG(ret_1d) * 100, 2) AS avg_return_pct,
        ROUND(MIN(ret_1d) * 100, 2) AS min_return_pct,
        ROUND(MAX(ret_1d) * 100, 2) AS max_return_pct,
        ROUND(STDEV(ret_1d) * 100, 2) AS std_return_pct,
        ROUND(SUM(CASE WHEN ret_1d > 0 THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(ret_1d), 0), 2) AS win_rate_pct,
        1 AS sort_order
    FROM future_returns
    GROUP BY signal_year

    UNION ALL

    SELECT 
        signal_year,
        '持仓5天',
        COUNT(*),
        COUNT(ret_5d),
        ROUND(AVG(ret_5d) * 100, 2),
        ROUND(MIN(ret_5d) * 100, 2),
        ROUND(MAX(ret_5d) * 100, 2),
        ROUND(STDEV(ret_5d) * 100, 2),
        ROUND(SUM(CASE WHEN ret_5d > 0 THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(ret_5d), 0), 2),
        2
    FROM future_returns
    GROUP BY signal_year

    UNION ALL

    SELECT 
        signal_year,
        '持仓10天',
        COUNT(*),
        COUNT(ret_10d),
        ROUND(AVG(ret_10d) * 100, 2),
        ROUND(MIN(ret_10d) * 100, 2),
        ROUND(MAX(ret_10d) * 100, 2),
        ROUND(STDEV(ret_10d) * 100, 2),
        ROUND(SUM(CASE WHEN ret_10d > 0 THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(ret_10d), 0), 2),
        3
    FROM future_returns
    GROUP BY signal_year
) t
ORDER BY signal_year, sort_order;
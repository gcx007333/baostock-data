use HistoryData

-- 修复 ORDER BY 别名问题：使用数值排序替代别名引用
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';

WITH
weekly_base AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        [close],
        dif,
        dea,
        LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_weekly
    WHERE is_temporary = 0
      AND CAST([date] AS DATE) BETWEEN @start_date AND @end_date
),
td_raw AS (
    SELECT *,
        CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up_flag
    FROM weekly_base
),
td_reset AS (
    SELECT *,
        CASE WHEN up_flag = 1 THEN 0 ELSE 1 END AS reset_flag
    FROM td_raw
),
td_seq AS (
    SELECT *,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS seq_id
    FROM td_reset
),
td_final AS (
    SELECT *,
        SUM(up_flag) OVER (PARTITION BY code, seq_id ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_count
    FROM td_seq
),
daily_down_base AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        [close],
        LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily
    WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, @start_date)
      AND CAST([date] AS DATE) <= @end_date
),
daily_down_seq AS (
    SELECT
        code, trade_date,
        CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS down,
        CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM daily_down_base
),
daily_down_grouped AS (
    SELECT
        code, trade_date, down, reset_flag,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id
    FROM daily_down_seq
),
daily_down_count AS (
    SELECT
        code, trade_date,
        SUM(down) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_down_count
    FROM daily_down_grouped
),
future_returns AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        (LEAD([close], 1) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) - [close]) 
            / NULLIF([close], 0) AS next_week_return
    FROM kline_weekly
    WHERE is_temporary = 0
),
signal_data AS (
    SELECT
        t.code,
        t.trade_date,
        d.daily_down_count,
        f.next_week_return
    FROM td_final t
    LEFT JOIN daily_down_count d ON t.code = d.code AND t.trade_date = d.trade_date
    LEFT JOIN future_returns f ON t.code = f.code AND t.trade_date = f.trade_date
    WHERE t.td_count = 6
      AND t.dif > t.dea
      AND t.dif > 0
      AND f.next_week_return IS NOT NULL
      AND d.daily_down_count IS NOT NULL
      AND t.code NOT LIKE 'sh.000%' AND t.code NOT LIKE 'sz.399%'
      AND t.code NOT LIKE 'sh.688%'
      AND t.code NOT LIKE 'sz.300%' AND t.code NOT LIKE 'sz.301%' AND t.code NOT LIKE 'sz.302%'
      AND t.code NOT LIKE 'bj.%'
)

SELECT 
    down_group,
    signal_count,
    avg_next_week_return,
    stddev_return,
    min_return,
    max_return
FROM (
    -- TD4~TD9 分组
    SELECT 
        CASE 
            WHEN daily_down_count = 4 THEN '日线向下TD4'
            WHEN daily_down_count = 5 THEN '日线向下TD5'
            WHEN daily_down_count = 6 THEN '日线向下TD6'
            WHEN daily_down_count = 7 THEN '日线向下TD7'
            WHEN daily_down_count = 8 THEN '日线向下TD8'
            WHEN daily_down_count = 9 THEN '日线向下TD9'
            ELSE '其他日线序列'
        END AS down_group,
        1 AS sort_order,
        COUNT(*) AS signal_count,
        AVG(next_week_return) AS avg_next_week_return,
        STDEV(next_week_return) AS stddev_return,
        MIN(next_week_return) AS min_return,
        MAX(next_week_return) AS max_return
    FROM signal_data
    GROUP BY 
        CASE 
            WHEN daily_down_count = 4 THEN '日线向下TD4'
            WHEN daily_down_count = 5 THEN '日线向下TD5'
            WHEN daily_down_count = 6 THEN '日线向下TD6'
            WHEN daily_down_count = 7 THEN '日线向下TD7'
            WHEN daily_down_count = 8 THEN '日线向下TD8'
            WHEN daily_down_count = 9 THEN '日线向下TD9'
            ELSE '其他日线序列'
        END

    UNION ALL

    -- 整体（不限日线）
    SELECT 
        '整体（不限日线）' AS down_group,
        2 AS sort_order,
        COUNT(*) AS signal_count,
        AVG(next_week_return) AS avg_next_week_return,
        STDEV(next_week_return) AS stddev_return,
        MIN(next_week_return) AS min_return,
        MAX(next_week_return) AS max_return
    FROM signal_data
) AS combined
ORDER BY 
    sort_order,
    CASE down_group
        WHEN '日线向下TD4' THEN 1
        WHEN '日线向下TD5' THEN 2
        WHEN '日线向下TD6' THEN 3
        WHEN '日线向下TD7' THEN 4
        WHEN '日线向下TD8' THEN 5
        WHEN '日线向下TD9' THEN 6
        WHEN '其他日线序列' THEN 7
        ELSE 8
    END;
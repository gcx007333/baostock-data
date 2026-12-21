USE BaoStockData;

-- 月线向下序列（收盘 < 4月前收盘）TD4~TD9 详细分组 vs 整体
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

-- 周线信号（预先筛选，减少后续数据量）
weekly_signals AS (
    SELECT DISTINCT code, trade_date
    FROM td_final
    WHERE td_count = 6 AND dif > dea AND dif > 0
),

-- ★ 所有周线和月线日期的大集合
all_dates AS (
    SELECT code, trade_date, 'week' AS source FROM weekly_signals
    UNION
    SELECT code, date, 'month' AS source
    FROM kline_monthly
    WHERE CAST([date] AS DATE) >= DATEADD(MONTH, -12, @start_date)
      AND CAST([date] AS DATE) <= @end_date
),

-- 用窗口函数找每个周线日期之前的最近月线日期
date_map AS (
    SELECT
        code,
        trade_date,
        source,
        CASE WHEN source = 'month' THEN trade_date END AS month_date,
        MAX(CASE WHEN source = 'month' THEN trade_date END) 
            OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS last_month_date
    FROM all_dates
),

-- 只保留周线日期，并带上最近月线日期
week_with_month AS (
    SELECT DISTINCT code, trade_date, last_month_date
    FROM date_map
    WHERE source = 'week'
),

-- ★ 月线向下序列（收盘 < 4月前收盘）
monthly_down_base AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        [close],
        LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_monthly
    WHERE CAST([date] AS DATE) >= DATEADD(MONTH, -12, @start_date)
      AND CAST([date] AS DATE) <= @end_date
),
monthly_down_seq AS (
    SELECT
        code, trade_date,
        CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS down,
        CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM monthly_down_base
),
monthly_down_grouped AS (
    SELECT
        code, trade_date, down, reset_flag,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id
    FROM monthly_down_seq
),
monthly_down_count_all AS (
    SELECT
        code, trade_date,
        SUM(down) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS monthly_down_count
    FROM monthly_down_grouped
),

-- 周线信号 + 最近月线的TD序列
monthly_down_count AS (
    SELECT
        w.code,
        w.trade_date,
        m.monthly_down_count
    FROM week_with_month w
    LEFT JOIN monthly_down_count_all m 
        ON w.code = m.code AND w.last_month_date = m.trade_date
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
        m.monthly_down_count,
        f.next_week_return
    FROM td_final t
    LEFT JOIN monthly_down_count m ON t.code = m.code AND t.trade_date = m.trade_date
    LEFT JOIN future_returns f ON t.code = f.code AND t.trade_date = f.trade_date
    WHERE t.td_count = 6
      AND t.dif > t.dea
      AND t.dif > 0
      AND f.next_week_return IS NOT NULL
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
            WHEN monthly_down_count = 4 THEN '月线向下TD4'
            WHEN monthly_down_count = 5 THEN '月线向下TD5'
            WHEN monthly_down_count = 6 THEN '月线向下TD6'
            WHEN monthly_down_count = 7 THEN '月线向下TD7'
            WHEN monthly_down_count = 8 THEN '月线向下TD8'
            WHEN monthly_down_count = 9 THEN '月线向下TD9'
            WHEN monthly_down_count IS NULL THEN '无月线数据'
            ELSE '其他月线序列'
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
            WHEN monthly_down_count = 4 THEN '月线向下TD4'
            WHEN monthly_down_count = 5 THEN '月线向下TD5'
            WHEN monthly_down_count = 6 THEN '月线向下TD6'
            WHEN monthly_down_count = 7 THEN '月线向下TD7'
            WHEN monthly_down_count = 8 THEN '月线向下TD8'
            WHEN monthly_down_count = 9 THEN '月线向下TD9'
            WHEN monthly_down_count IS NULL THEN '无月线数据'
            ELSE '其他月线序列'
        END

    UNION ALL

    -- 整体（不限月线）
    SELECT 
        '整体（不限月线）' AS down_group,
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
        WHEN '月线向下TD4' THEN 1
        WHEN '月线向下TD5' THEN 2
        WHEN '月线向下TD6' THEN 3
        WHEN '月线向下TD7' THEN 4
        WHEN '月线向下TD8' THEN 5
        WHEN '月线向下TD9' THEN 6
        WHEN '其他月线序列' THEN 7
        WHEN '无月线数据' THEN 8
        ELSE 9
    END;
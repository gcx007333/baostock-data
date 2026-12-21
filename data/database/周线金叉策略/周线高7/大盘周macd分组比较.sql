USE HistoryData;

-- 周线TD高6信号次周收益分析（按大盘周线MACD状态分组）
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
DECLARE @index_code VARCHAR(20) = 'sh.000001';

WITH
-- 大盘周线MACD状态
index_weekly AS (
    SELECT
        CAST([date] AS DATE) AS trade_date,
        CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull
    FROM kline_weekly
    WHERE code = @index_code
      AND is_temporary = 0
      AND CAST([date] AS DATE) BETWEEN @start_date AND @end_date
),

-- 个股周线TD高6计算（与日线TD版本完全一致）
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

-- 次周收益（与日线TD版本完全一致）
future_returns AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        (LEAD([close], 1) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) - [close]) 
            / NULLIF([close], 0) AS next_week_return
    FROM kline_weekly
    WHERE is_temporary = 0
),

-- ★ 信号 + 大盘MACD + 次周收益
signal_data AS (
    SELECT
        t.code,
        t.trade_date,
        idx.is_bull,
        f.next_week_return
    FROM td_final t
    INNER JOIN index_weekly idx ON t.trade_date = idx.trade_date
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
    macd_group,
    signal_count,
    avg_next_week_return,
    stddev_return,
    min_return,
    max_return,
    win_rate
FROM (
    SELECT 
        CASE 
            WHEN is_bull = 1 THEN '大盘周线MACD金叉'
            ELSE '大盘周线MACD死叉'
        END AS macd_group,
        1 AS sort_order,
        COUNT(*) AS signal_count,
        AVG(next_week_return) AS avg_next_week_return,
        STDEV(next_week_return) AS stddev_return,
        MIN(next_week_return) AS min_return,
        MAX(next_week_return) AS max_return,
        SUM(CASE WHEN next_week_return > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate
    FROM signal_data
    GROUP BY CASE WHEN is_bull = 1 THEN '大盘周线MACD金叉' ELSE '大盘周线MACD死叉' END

    UNION ALL

    SELECT 
        '整体（不限大盘MACD）' AS macd_group,
        2 AS sort_order,
        COUNT(*) AS signal_count,
        AVG(next_week_return) AS avg_next_week_return,
        STDEV(next_week_return) AS stddev_return,
        MIN(next_week_return) AS min_return,
        MAX(next_week_return) AS max_return,
        SUM(CASE WHEN next_week_return > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate
    FROM signal_data
) AS combined
ORDER BY 
    sort_order,
    CASE macd_group
        WHEN '大盘周线MACD金叉' THEN 1
        WHEN '大盘周线MACD死叉' THEN 2
        ELSE 3
    END;
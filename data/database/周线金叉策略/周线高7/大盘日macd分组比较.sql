USE HistoryData;

-- 周线TD高6信号次周收益分析（按大盘日线MACD状态分组）
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
DECLARE @index_code VARCHAR(20) = 'sh.000001';

WITH
-- 大盘日线MACD状态
index_daily AS (
    SELECT
        CAST([date] AS DATE) AS trade_date,
        CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull
    FROM kline_daily
    WHERE code = @index_code
      AND CAST([date] AS DATE) BETWEEN @start_date AND @end_date
),

-- 个股周线TD高6计算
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

-- 次周收益
future_returns AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        (LEAD([close], 1) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) - [close]) 
            / NULLIF([close], 0) AS next_week_return
    FROM kline_weekly
    WHERE is_temporary = 0
),

-- ★ 先筛选出符合条件的信号
valid_signals AS (
    SELECT code, trade_date
    FROM td_final
    WHERE td_count = 6
      AND dif > dea
      AND dif > 0
      AND code NOT LIKE 'sh.000%' AND code NOT LIKE 'sz.399%'
      AND code NOT LIKE 'sh.688%'
      AND code NOT LIKE 'sz.300%' AND code NOT LIKE 'sz.301%' AND code NOT LIKE 'sz.302%'
      AND code NOT LIKE 'bj.%'
),

-- ★ 为每个信号日期匹配最近的大盘日线MACD状态
signal_with_index AS (
    SELECT
        s.code,
        s.trade_date,
        idx.is_bull
    FROM valid_signals s
    OUTER APPLY (
        SELECT TOP 1 is_bull
        FROM index_daily
        WHERE trade_date <= s.trade_date
        ORDER BY trade_date DESC
    ) idx
),

-- 关联次周收益
signal_data AS (
    SELECT
        s.code,
        s.trade_date,
        s.is_bull,
        f.next_week_return
    FROM signal_with_index s
    INNER JOIN future_returns f ON s.code = f.code AND s.trade_date = f.trade_date
    WHERE f.next_week_return IS NOT NULL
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
            WHEN is_bull = 1 THEN '大盘日线MACD金叉'
            ELSE '大盘日线MACD死叉'
        END AS macd_group,
        1 AS sort_order,
        COUNT(*) AS signal_count,
        AVG(next_week_return) AS avg_next_week_return,
        STDEV(next_week_return) AS stddev_return,
        MIN(next_week_return) AS min_return,
        MAX(next_week_return) AS max_return,
        SUM(CASE WHEN next_week_return > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate
    FROM signal_data
    GROUP BY CASE WHEN is_bull = 1 THEN '大盘日线MACD金叉' ELSE '大盘日线MACD死叉' END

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
        WHEN '大盘日线MACD金叉' THEN 1
        WHEN '大盘日线MACD死叉' THEN 2
        ELSE 3
    END;
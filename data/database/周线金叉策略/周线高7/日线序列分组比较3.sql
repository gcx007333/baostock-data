use HistoryData

-- 日线方向评分分组统计（纯SQL版，不含python）
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';

WITH
-- 周线TD序列
weekly_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close], dif, dea,
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_weekly t
    WHERE is_temporary = 0 AND CAST([date] AS DATE) BETWEEN @start_date AND @end_date
      AND t.code NOT LIKE 'sh.000%' AND t.code NOT LIKE 'sz.399%'
      AND t.code NOT LIKE 'sh.688%'
      AND t.code NOT LIKE 'sz.300%' AND t.code NOT LIKE 'sz.301%' AND t.code NOT LIKE 'sz.302%'
      AND t.code NOT LIKE 'bj.%'
),
td_raw AS (SELECT *, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up_flag FROM weekly_base),
td_reset AS (SELECT *, CASE WHEN up_flag = 1 THEN 0 ELSE 1 END AS reset_flag FROM td_raw),
td_seq AS (
    SELECT *, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS seq_id
    FROM td_reset
),
td_final AS (
    SELECT *, SUM(up_flag) OVER (PARTITION BY code, seq_id ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_count
    FROM td_seq
),
-- 日线向上序列
daily_up_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily
    WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, @start_date) AND CAST([date] AS DATE) <= @end_date
),
daily_up_seq AS (SELECT *, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up FROM daily_up_base),
daily_up_reset AS (SELECT *, CASE WHEN up = 1 THEN 0 ELSE 1 END AS reset_flag FROM daily_up_seq),
daily_up_grouped AS (
    SELECT *, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id
    FROM daily_up_reset
),
daily_up_count AS (
    SELECT code, trade_date, SUM(up) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_up_count
    FROM daily_up_grouped
),
-- 日线向下序列
daily_down_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily
    WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, @start_date) AND CAST([date] AS DATE) <= @end_date
),
daily_down_seq AS (SELECT *, CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS down FROM daily_down_base),
daily_down_reset AS (SELECT *, CASE WHEN down = 1 THEN 0 ELSE 1 END AS reset_flag FROM daily_down_seq),
daily_down_grouped AS (
    SELECT *, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id
    FROM daily_down_reset
),
daily_down_count AS (
    SELECT code, trade_date, SUM(down) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_down_count
    FROM daily_down_grouped
),
-- 次周收益率
future_returns AS (
    SELECT code, CAST([date] AS DATE) AS trade_date,
           (LEAD([close], 1) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) - [close]) / NULLIF([close], 0) AS next_week_return
    FROM kline_weekly WHERE is_temporary = 0
),
-- 评分分组
scored_signals AS (
    SELECT t.trade_date,
           CASE
               WHEN (d.daily_down_count IN (4,6,8) OR u.daily_up_count = 9) THEN '加分'
               WHEN d.daily_down_count = 9 THEN '减分1'
               WHEN u.daily_up_count IN (4,5,6) THEN '减分2'
               ELSE '中性'
           END AS signal_group,
           f.next_week_return
    FROM td_final t
    LEFT JOIN daily_down_count d ON t.code = d.code AND t.trade_date = d.trade_date
    LEFT JOIN daily_up_count u ON t.code = u.code AND t.trade_date = u.trade_date
    LEFT JOIN future_returns f ON t.code = f.code AND t.trade_date = f.trade_date
    WHERE t.td_count = 6 AND t.dif > t.dea AND f.next_week_return IS NOT NULL and t.dif > 0
),
-- 纯TD6+金叉基准（不限日线）
base_signals AS (
    SELECT t.trade_date, '纯TD6+金叉' AS signal_group, f.next_week_return
    FROM td_final t
    LEFT JOIN future_returns f ON t.code = f.code AND t.trade_date = f.trade_date and t.dif > 0
    WHERE t.td_count = 6 AND t.dif > t.dea AND f.next_week_return IS NOT NULL
),
-- 合并
all_signals AS (
    SELECT * FROM scored_signals
    UNION ALL
    SELECT * FROM base_signals
)

SELECT 
    signal_group,
    COUNT(*) AS signal_count,
    AVG(next_week_return) AS avg_next_week_return,
    STDEV(next_week_return) AS stddev_return,
    MIN(next_week_return) AS min_return,
    MAX(next_week_return) AS max_return
FROM all_signals
GROUP BY signal_group
ORDER BY 
    CASE signal_group
        WHEN '加分' THEN 1
        WHEN '减分1' THEN 2
        WHEN '减分2' THEN 3
        WHEN '中性' THEN 4
        WHEN '纯TD6+金叉' THEN 5
        ELSE 6
    END;
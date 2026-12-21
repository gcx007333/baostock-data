DECLARE @target_date DATE = '2026-03-06';   -- 改成你想看的周五日期

WITH
base_data AS (
    SELECT 
        code,
        [date],
        [open],
        [close],
        dif,
        dea,
        LAG([close], 4) OVER (PARTITION BY code ORDER BY [date]) AS prev4_close
    FROM kline_weekly
    WHERE is_temporary = 0
      AND [date] >= '2025-06-03'
),
step1 AS (
    SELECT *,
           CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up,
           CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM base_data
),
step2 AS (
    SELECT *,
           SUM(reset_flag) OVER (PARTITION BY code ORDER BY [date] 
                                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_sequence_id
    FROM step1
),
td_series AS (
    SELECT *,
           SUM(up) OVER (PARTITION BY code, td_sequence_id ORDER BY [date]) AS td_count
    FROM step2
),
high7_signals AS (
    SELECT code, [date] AS signal_date, [open], [close]
    FROM td_series
    WHERE td_count = 7
      AND up = 1
      AND dif > dea
      AND [date] = @target_date
)
SELECT 
    code,
    signal_date,
    [open] AS week_open,
    [close] AS week_close,
    ([close] - [open]) / [open] AS week_return
FROM high7_signals
ORDER BY code;
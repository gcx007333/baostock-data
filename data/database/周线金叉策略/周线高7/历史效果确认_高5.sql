DECLARE @start_date DATE = '2025-06-03';
DECLARE @end_date   DATE = '2026-05-04';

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
high5_signals AS (
    SELECT code, [date] AS signal_date
    FROM td_series
    WHERE td_count = 5           -- ¸ÄÎª5
      AND up = 1
      AND dif > dea
      AND [date] BETWEEN @start_date AND @end_date
),
next_week_return AS (
    SELECT 
        h.code,
        h.signal_date,
        nw.[date] AS next_week_date,
        nw.[open] AS next_week_open,
        nw.[close] AS next_week_close,
        (nw.[close] - nw.[open]) / NULLIF(nw.[open], 0) AS week_return
    FROM high5_signals h
    CROSS APPLY (
        SELECT TOP 1 *
        FROM kline_weekly
        WHERE code = h.code
          AND is_temporary = 0
          AND [date] > h.signal_date
        ORDER BY [date]
    ) nw
)
SELECT 
    signal_date,
    COUNT(*) AS stock_count,
    AVG(week_return) AS avg_return,
    SUM(CASE WHEN week_return > 0 THEN 1 ELSE 0 END) AS win_count,
    SUM(CASE WHEN week_return <= 0 THEN 1 ELSE 0 END) AS loss_count,
    CAST(SUM(CASE WHEN week_return > 0 THEN 1 ELSE 0 END) AS FLOAT) / COUNT(*) AS win_rate
FROM next_week_return
WHERE week_return IS NOT NULL
GROUP BY signal_date
ORDER BY signal_date;
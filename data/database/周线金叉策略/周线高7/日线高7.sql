use BaostockData

-- 列出所有日线序列高7信号的详细信息（含信号日PE）
DECLARE @start_date DATE = '2025-01-01';
DECLARE @end_date   DATE = '2026-04-24';

WITH
daily_td AS (
    SELECT code, [date], [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY [date]) AS prev4_close
    FROM kline_daily
    WHERE [date] >= DATEADD(DAY, -60, @start_date)
),
daily_td_seq AS (
    SELECT code, [date],
           CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up,
           CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM daily_td
),
daily_td_grouped AS (
    SELECT code, [date], up, reset_flag,
           SUM(reset_flag) OVER (PARTITION BY code ORDER BY [date] ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id
    FROM daily_td_seq
),
daily_td_count AS (
    SELECT code, [date],
           SUM(up) OVER (PARTITION BY code, td_seq_id ORDER BY [date]) AS td_count
    FROM daily_td_grouped
),
weekly_next AS (
    SELECT 
        code,
        [date],
        LEAD(pctChg) OVER (PARTITION BY code ORDER BY [date]) AS next_week_return
    FROM dbo.kline_weekly
    WHERE is_temporary = 0
      AND [date] >= DATEADD(WEEK, -1, @start_date)
      AND [date] <= DATEADD(WEEK, 1, @end_date)
),
signal_data AS (
    SELECT 
        s.code,
        s.analysis_date,
        dt.td_count,
        wn.next_week_return,
        k.peTTM              -- 新增PE字段
    FROM dbo.weekly_high7_signal s
    LEFT JOIN daily_td_count dt ON s.code = dt.code AND dt.[date] = s.analysis_date
    LEFT JOIN weekly_next wn ON s.code = wn.code AND wn.[date] = s.analysis_date
    LEFT JOIN dbo.kline_daily k ON s.code = k.code AND k.[date] = s.analysis_date   -- 关联日线PE
    WHERE s.analysis_date BETWEEN @start_date AND @end_date
      AND s.code NOT LIKE 'sh.000%' AND s.code NOT LIKE 'sz.399%'
      AND s.code NOT LIKE 'sh.688%'
      AND s.code NOT LIKE 'sz.300%' AND s.code NOT LIKE 'sz.301%' AND s.code NOT LIKE 'sz.302%'
      AND s.code NOT LIKE 'bj.%'
      AND wn.next_week_return IS NOT NULL
      AND dt.td_count IS NOT NULL
)
SELECT 
    code,
    analysis_date,
    td_count,
    peTTM,                  -- 市盈率（TTM），若无数据则为NULL
    next_week_return
FROM signal_data
WHERE td_count = 7
ORDER BY analysis_date, code;
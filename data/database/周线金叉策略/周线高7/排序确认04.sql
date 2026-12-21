use BaostockData
go

DECLARE @start_date DATE = '2025-01-01';
DECLARE @end_date   DATE = '2026-04-24';

WITH weekly_next AS (
    SELECT 
        code,
        date,
        pctChg,
        LEAD(pctChg) OVER (PARTITION BY code ORDER BY date) AS next_week_return,
        LEAD(date)   OVER (PARTITION BY code ORDER BY date) AS next_week_date
    FROM dbo.kline_weekly
    WHERE is_temporary = 0
      AND date >= DATEADD(week, -1, @start_date)
      AND date <= DATEADD(week, 1, @end_date)
),
signal_data AS (
    SELECT 
        s.week1_return,
        wn.next_week_return
    FROM dbo.weekly_high7_signal s
    LEFT JOIN weekly_next wn ON s.code = wn.code AND wn.date = s.analysis_date
    WHERE s.analysis_date >= @start_date
      AND s.analysis_date <= @end_date
      AND s.code NOT LIKE 'sh.000%' AND s.code NOT LIKE 'sz.399%'
      AND s.code NOT LIKE 'sh.688%'
      AND s.code NOT LIKE 'sz.300%' AND s.code NOT LIKE 'sz.301%' AND s.code NOT LIKE 'sz.302%'
      AND s.code NOT LIKE 'bj.%'
      AND wn.next_week_return IS NOT NULL
      AND s.week1_return IS NOT NULL
),
grouped AS (
    SELECT 
        CASE 
            WHEN week1_return < 0 THEN 'week1 < 0'
            WHEN week1_return >= 0 AND week1_return < 2 THEN '0% ¡Ü week1 < 2%'
            WHEN week1_return >= 2 AND week1_return < 5 THEN '2% ¡Ü week1 < 5%'
            WHEN week1_return >= 5 AND week1_return < 10 THEN '5% ¡Ü week1 < 10%'
            WHEN week1_return >= 10 AND week1_return < 20 THEN '10% ¡Ü week1 < 20%'
            WHEN week1_return >= 20 THEN 'week1 ¡Ý 20%'
        END AS week1_group,
        next_week_return
    FROM signal_data
)
SELECT 
    week1_group,
    COUNT(*) AS signal_count,
    AVG(next_week_return) AS avg_next_return,
    STDEV(next_week_return) AS stddev_next_return,
    MIN(next_week_return) AS min_return,
    MAX(next_week_return) AS max_return
FROM grouped
WHERE week1_group IS NOT NULL
GROUP BY week1_group
ORDER BY 
    CASE 
        WHEN week1_group = 'week1 < 0' THEN 1
        WHEN week1_group = '0% ¡Ü week1 < 2%' THEN 2
        WHEN week1_group = '2% ¡Ü week1 < 5%' THEN 3
        WHEN week1_group = '5% ¡Ü week1 < 10%' THEN 4
        WHEN week1_group = '10% ¡Ü week1 < 20%' THEN 5
        WHEN week1_group = 'week1 ¡Ý 20%' THEN 6
    END;
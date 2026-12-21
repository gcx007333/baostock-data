use BaostockData
go

DECLARE @start_date DATE = '2025-08-08';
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
        k.peTTM AS signal_pe,
        s.week1_return,
		s.total_3week_return,
        wn.next_week_return
    FROM dbo.weekly_high7_signal s
    LEFT JOIN dbo.kline_daily k ON s.code = k.code AND k.[date] = s.analysis_date
    LEFT JOIN weekly_next wn ON s.code = wn.code AND wn.date = s.analysis_date
    WHERE s.analysis_date >= @start_date
      AND s.analysis_date <= @end_date
      AND s.code NOT LIKE 'sh.000%' AND s.code NOT LIKE 'sz.399%'
      AND s.code NOT LIKE 'sh.688%'
      AND s.code NOT LIKE 'sz.300%' AND s.code NOT LIKE 'sz.301%' AND s.code NOT LIKE 'sz.302%'
      AND s.code NOT LIKE 'bj.%'
      AND wn.next_week_return IS NOT NULL
      AND s.week1_return IS NOT NULL
      AND k.peTTM IS NOT NULL
)
SELECT 
    CASE 
        WHEN signal_pe >= 0 THEN 'PE>=0'
        ELSE 'PE<0'
    END AS pe_group,
    CASE 
        WHEN week1_return >= 0 THEN 'week1>=0'
        ELSE 'week1<0'
    END AS week1_group,
    COUNT(*) AS signal_count,
    AVG(next_week_return) AS avg_next_return,
    STDEV(next_week_return) AS stddev_next_return,
    MIN(next_week_return) AS min_return,
    MAX(next_week_return) AS max_return
FROM signal_data
GROUP BY 
    CASE WHEN signal_pe >= 0 THEN 'PE>=0' ELSE 'PE<0' END,
    CASE WHEN week1_return >= 0 THEN 'week1>=0' ELSE 'week1<0' END
ORDER BY pe_group, week1_group;
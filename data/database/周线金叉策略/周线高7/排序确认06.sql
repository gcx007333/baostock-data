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
        s.analysis_date,
		s.code,
		s.code_name,
		s.week1_return,
		s.total_3week_return,
		d.peTTM,
        wn.next_week_return
    FROM dbo.weekly_high7_signal s
    LEFT JOIN weekly_next wn ON s.code = wn.code AND wn.date = s.analysis_date
	LEFT JOIN kline_daily d ON s.code = d.code AND s.analysis_date = d.date
    WHERE s.analysis_date >= @start_date
      AND s.analysis_date <= @end_date
      AND s.code NOT LIKE 'sh.000%' AND s.code NOT LIKE 'sz.399%'
      AND s.code NOT LIKE 'sh.688%'
      AND s.code NOT LIKE 'sz.300%' AND s.code NOT LIKE 'sz.301%' AND s.code NOT LIKE 'sz.302%'
      AND s.code NOT LIKE 'bj.%'
      AND wn.next_week_return IS NOT NULL
	  AND s.week1_return IS NOT NULL
      AND s.total_3week_return IS NOT NULL
),
grouped AS (
    SELECT 
        CASE 
            WHEN total_3week_return < 0 THEN 'total_3W < 0'
            WHEN total_3week_return >= 0 AND total_3week_return < 2 THEN '0% ¡Ü total_3W < 2%'
            WHEN total_3week_return >= 2 AND total_3week_return < 5 THEN '2% ¡Ü total_3W < 5%'
            WHEN total_3week_return >= 5 AND total_3week_return < 10 THEN '5% ¡Ü total_3W < 10%'
            WHEN total_3week_return >= 10 AND total_3week_return < 20 THEN '10% ¡Ü total_3W < 20%'
            WHEN total_3week_return >= 20 THEN 'total_3W ¡Ý 20%'
        END AS total_3W_group,
        next_week_return
    FROM signal_data
)
select s.*,  
		case when s.total_3week_return < 0 then '3w' else '1w' end  as return_type 
		from signal_data s 
		where (s.total_3week_return < 0 or (week1_return >=10 and week1_return<20)) and s.analysis_date = '2026-03-19'

SELECT 
    total_3W_group,
    COUNT(*) AS signal_count,
    AVG(next_week_return) AS avg_next_return,
    STDEV(next_week_return) AS stddev_next_return,
    MIN(next_week_return) AS min_return,
    MAX(next_week_return) AS max_return
FROM grouped
WHERE total_3W_group IS NOT NULL
GROUP BY total_3W_group
ORDER BY 
    CASE 
        WHEN total_3W_group = 'total_3W < 0' THEN 1
        WHEN total_3W_group = '0% ¡Ü total_3W < 2%' THEN 2
        WHEN total_3W_group = '2% ¡Ü total_3W < 5%' THEN 3
        WHEN total_3W_group = '5% ¡Ü total_3W < 10%' THEN 4
        WHEN total_3W_group = '10% ¡Ü total_3W < 20%' THEN 5
        WHEN total_3W_group = 'total_3W ¡Ý 20%' THEN 6
		WHEN total_3W_group = 'total_3W < 0,week1_return' THEN 7
    END;
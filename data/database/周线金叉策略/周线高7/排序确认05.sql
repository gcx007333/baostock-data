use BaostockData
go

DECLARE @start_date DATE = '2025-08-15';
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
      AND k.peTTM IS NOT NULL
	  AND total_3week_return < 0 OR (week1_return >=10 AND week1_return <20)
),
grouped AS (
    SELECT 
        CASE 
            WHEN signal_pe < 0 THEN 'PE < 0'
            WHEN signal_pe >= 0 AND signal_pe < 10 THEN '0 ¡Ü PE < 10'
            WHEN signal_pe >= 10 AND signal_pe < 20 THEN '10 ¡Ü PE < 20'
            WHEN signal_pe >= 20 AND signal_pe < 30 THEN '20 ¡Ü PE < 30'
            WHEN signal_pe >= 30 AND signal_pe < 50 THEN '30 ¡Ü PE < 50'
            WHEN signal_pe >= 50 THEN 'PE ¡Ý 50'
        END AS pe_group,
        next_week_return
    FROM signal_data
)
SELECT 
    pe_group,
    COUNT(*) AS signal_count,
    AVG(next_week_return) AS avg_next_return,
    STDEV(next_week_return) AS stddev_next_return,
    MIN(next_week_return) AS min_return,
    MAX(next_week_return) AS max_return
FROM grouped
WHERE pe_group IS NOT NULL
GROUP BY pe_group
ORDER BY 
    CASE 
        WHEN pe_group = 'PE < 0' THEN 1
        WHEN pe_group = '0 ¡Ü PE < 10' THEN 2
        WHEN pe_group = '10 ¡Ü PE < 20' THEN 3
        WHEN pe_group = '20 ¡Ü PE < 30' THEN 4
        WHEN pe_group = '30 ¡Ü PE < 50' THEN 5
        WHEN pe_group = 'PE ¡Ý 50' THEN 6
    END;

	select * from kline_weekly where code = 'sh.000001' and is_temporary = 0 order by date

	    SELECT 
        code,
        date,
        pctChg,
        LEAD(pctChg) OVER (PARTITION BY code ORDER BY date) AS next_week_return,
        LEAD(date)   OVER (PARTITION BY code ORDER BY date) AS next_week_date
    FROM dbo.kline_weekly
    WHERE is_temporary = 0

	select * from kline_weekly w left join kline_daily d on d.code = w.code and w.date =d.date
	 where w.code like '%600259' and w.date>= '2026-11-21' and is_temporary = 0 order by w.date asc

WITH weekly_next AS (
    SELECT 
        code,
        date,
        pctChg,
        LEAD(pctChg) OVER (PARTITION BY code ORDER BY date) AS next_week_return,
        LEAD(date)   OVER (PARTITION BY code ORDER BY date) AS next_week_date
    FROM dbo.kline_weekly
    WHERE is_temporary = 0
	)


	 select s.analysis_date,
			s.code,
			s.code_name,
			s.sector_name,
			s.week1_return,
			s.total_3week_return,
			d.peTTM,
			n.next_week_return
	  from  weekly_high7_signal s 
	  LEFT JOIN kline_daily d on s.analysis_date = d.date and s.code =d.code
	  LEFT JOIN weekly_next n on s.analysis_date = n.date and s.code =n.code
	  --where  s.analysis_date >= '2025-08-15' and s.analysis_date <= '2026-04-24'
	  where analysis_date ='2025-08-15'
	  AND s.code NOT LIKE 'sh.000%' AND s.code NOT LIKE 'sz.399%'
      AND s.code NOT LIKE 'sh.688%'
      AND s.code NOT LIKE 'sz.300%' AND s.code NOT LIKE 'sz.301%' AND s.code NOT LIKE 'sz.302%'
	  order by next_week_return desc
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
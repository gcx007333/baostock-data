use BaostockData
go

With 
weekly_next AS (
    SELECT 
        code,
        date,
        pctChg,
        LEAD(pctChg) OVER (PARTITION BY code ORDER BY date) AS next_week_return,
        LEAD(date)   OVER (PARTITION BY code ORDER BY date) AS next_week_date
    FROM dbo.kline_weekly
    WHERE is_temporary = 0
),

signals AS (
	select 
		s.analysis_date,
		s.code,
		s.code_name,
		n.next_week_date,
		n.next_week_return,
		case when n.next_week_return >=0 then 1
			 else 0
			 end as 'win_cnt',
		case when n.next_week_return <0 then 1
			 else 0
			 end as 'loss_cnt'

	from weekly_high7_signal s
	left join kline_daily d on d.date = s.analysis_date and d.code = s.code
	left join weekly_next n on n.date = s.analysis_date and n.code = s.code
)

SELECT
    s.analysis_date,
    COUNT(*) AS signal_cnt,
    AVG(next_week_return) AS win_avg,
    SUM(win_cnt) AS win_cnt,
    SUM(loss_cnt) AS loss_cnt,
    ROUND(SUM(win_cnt) * 1.0 / NULLIF(SUM(loss_cnt) + SUM(win_cnt), 0), 2) AS win_ptg
FROM signals s
GROUP BY s.analysis_date
ORDER BY s.analysis_date;

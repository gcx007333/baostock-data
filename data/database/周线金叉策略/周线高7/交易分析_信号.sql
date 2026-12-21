use BaostockData
go
select analysis_date, count(*) from weekly_high7_signal where total_3week_return < 0 OR (week1_return >=10 AND week1_return <20)
 group by analysis_date order by analysis_date asc
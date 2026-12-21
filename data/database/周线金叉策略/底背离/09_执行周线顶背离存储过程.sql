DECLARE @d DATE;
DECLARE cur CURSOR FOR 
    SELECT DISTINCT date FROM kline_weekly
    WHERE date >= '2026-02-27' AND date <= '2026-04-15'
    ORDER BY date;

OPEN cur;
FETCH NEXT FROM cur INTO @d;
WHILE @@FETCH_STATUS = 0
BEGIN
    EXEC usp_TopDivergence_Weekly_Update_V2 @analysis_date = @d;
    FETCH NEXT FROM cur INTO @d;
END
CLOSE cur;
DEALLOCATE cur;

EXEC usp_TopDivergence_Weekly_Update_V1 @analysis_date = '2026-03-10';
SELECT * FROM dbo.top_divergence_weekly_snapshot WHERE analysis_date = '2026-03-10' AND code = 'sz.002051';

select * from kline_weekly where date = '2026-05-14';


select * from kline_daily where date = '2026-05-14';
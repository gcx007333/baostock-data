DECLARE @d DATE;
DECLARE cur CURSOR FOR 
    SELECT DISTINCT date FROM kline_daily 
    WHERE date >= '2026-02-27' AND date <= '2026-04-15'
    ORDER BY date;

OPEN cur;
FETCH NEXT FROM cur INTO @d;
WHILE @@FETCH_STATUS = 0
BEGIN
    EXEC usp_TopDivergence_Update_V6 @analysis_date = @d;
    FETCH NEXT FROM cur INTO @d;
END
CLOSE cur;
DEALLOCATE cur;


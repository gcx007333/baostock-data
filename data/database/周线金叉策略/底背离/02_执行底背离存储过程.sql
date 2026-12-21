USE BaostockData;
GO

--当日即将金叉股票
EXEC usp_Divergence_Signal_Update_V2 @analysis_date = '2026-04-10', @signal_filter = 'NEAR';

--历史数据回补脚本
--如果之前从未运行过 V3 存储过程，需从指定起始日期批量执行以填充历史表。

-- 正确做法：只循环实际有K线数据的日期
DECLARE @d DATE;
DECLARE cur CURSOR FOR 
    SELECT DISTINCT date FROM kline_daily 
    WHERE date >= '2026-02-27' AND date <= '2026-04-15'
    ORDER BY date;

OPEN cur;
FETCH NEXT FROM cur INTO @d;
WHILE @@FETCH_STATUS = 0
BEGIN
    EXEC usp_Divergence_Signal_Update_V3 @analysis_date = @d, @signal_filter = 'ALL';
    FETCH NEXT FROM cur INTO @d;
END
CLOSE cur;
DEALLOCATE cur;

-- 清空历史表
-- TRUNCATE TABLE divergence_signal_history_V2;
-- DELETE FROM divergence_signal_history_V2 WHERE analysis_date = '2026-04-13'
SELECT 
    --signal_phase,
    --COUNT(*) AS cnt,
	*
FROM dbo.divergence_signal_history_v2
WHERE analysis_date = '2026-04-10'   -- 改为您的分析日期
GROUP BY signal_phase;
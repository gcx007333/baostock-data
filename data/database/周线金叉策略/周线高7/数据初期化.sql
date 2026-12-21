USE [BaostockData];
GO

--DELETE stock_basic;
--DELETE kline_daily;
--DELETE kline_weekly;
--DELETE kline_monthly;
--DELETE daily_ret_20d;


--python scripts\update_stock_basic.py
SELECT * FROM stock_basic; 
SELECT * FROM kline_monthly where code = 'sh.000001' order by date asc

SELECT * FROM SYS.SYSPROCESSES WHERE BLOCKED <> 0;

USE [BaostockData];
GO

--truncate table stock_basic;
--truncate table kline_daily;
--truncate table kline_weekly;
--truncate table kline_monthly;
--truncate table daily_ret_20d;


--python scripts\update_stock_basic.py
SELECT * FROM stock_basic; 
SELECT * FROM kline_monthly where code = 'sh.000001' order by date asc

SELECT * FROM SYS.SYSPROCESSES WHERE BLOCKED <> 0;

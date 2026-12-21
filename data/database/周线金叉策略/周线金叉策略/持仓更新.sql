USE [BaostockData]
GO

INSERT INTO [dbo].[portfolio_positions]
           ([code]
           ,[stock_name]
           ,[buy_date]
           ,[buy_price]
           ,[shares]
           ,[hold_weeks]
           ,[status]
           ,[sell_date]
           ,[sell_price]
           ,[profit]
		   )
     VALUES
           ('sh.603829'
           ,'洛凯股份'
           ,'2026-03-02'
           ,24.660
           ,800
           ,2
           ,'holding'
           ,null
           ,null
           ,null
		   )

UPDATE [dbo].[portfolio_positions]
   SET 
	   --[code] = <code, nvarchar(20),>
      [stock_name] = '厦门银行'
      --[buy_date] = <buy_date, date,>
      --[buy_price] = <buy_price, decimal(10,2),>
      --[shares] = <shares, int,>
      --[hold_weeks] = <hold_weeks, int,>
      --[status] = <status, nvarchar(20),>
      --[sell_date] = <sell_date, date,>
      --[sell_price] = <sell_price, decimal(10,2),>
      --[profit] = <profit, decimal(10,2),>
      --[update_time] = <update_time, datetime,>
 WHERE [code] = 'sh.601187'
GO




SELECT TOP (1000) [id]
      ,[code]
      ,[stock_name]
      ,[buy_date]
      ,[buy_price]
      ,[shares]
      ,[hold_weeks]
      ,[status]
      ,[sell_date]
      ,[sell_price]
      ,[profit]
      ,[update_time]
  FROM [BaostockData].[dbo].[portfolio_positions]

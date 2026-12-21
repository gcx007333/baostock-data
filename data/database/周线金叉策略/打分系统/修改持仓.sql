SELECT TOP (1000) [id]
      ,[stock_code]
      ,[stock_name]
      ,[buy_date]
      ,[buy_price]
      ,[shares]
      ,[pool_type]
      ,[buy_score]
      ,[buy_rank]
      ,[buy_grade]
      ,[status]
      ,[sell_date]
      ,[sell_price]
      ,[sell_reason]
      ,[create_time]
      ,[update_time]
  FROM [BaostockData].[dbo].[portfolio_holdings]
--delete from portfolio_holdings where stock_name = '中国银河'
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sz.000933','神火股份','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sh.601156','东航物流','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sh.601233','桐昆股份','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sh.601766','中国中车','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sz.002091','江苏国泰','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sh.600546','山煤国际','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sh.600267','海正药业','2026-07-31','A','hold')
 insert into portfolio_holdings (stock_code, stock_name, buy_date,buy_grade,status) values ('sz.002468','申通快递','2026-07-31','A','hold')
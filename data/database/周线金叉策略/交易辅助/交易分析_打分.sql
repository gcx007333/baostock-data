SELECT TOP (1000) [backtest_id]
      ,[analysis_date]
      ,[code]
      ,[code_name]
      ,[base_score]
      ,[resonance_bonus]
      ,[amp_score]
      ,[penalty_dif]
      ,[penalty_fast1]
      ,[penalty_fast2]
      ,[penalty_rebound]
      ,[ma5_score]
      ,[penalty_ma120]
      ,[penalty_ma60]
      ,[total_sort_score]
      ,[created_at]
  FROM [BaostockData].[dbo].[score_detail]
  where backtest_id like '%20260507_16%'  and code like '002189%'

  select analysis_date, MAX(total_sort_score) from [score_detail] where backtest_id like '%20260506_0835%' group by analysis_date





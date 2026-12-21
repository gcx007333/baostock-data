-- ========================================================
-- 验证策略B：某只股票在某信号日的周线向下TD值
-- 替换变量值即可
-- ========================================================
DECLARE @code VARCHAR(20) = 'sz.002427';
DECLARE @signal_date DATE = '2026-06-15';
DECLARE @start_date DATE = DATEADD(WEEK, -120, @signal_date);

WITH weekly_down_base AS (
    SELECT code, [date], [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY [date]) AS prev4_close
    FROM kline_weekly
    WHERE is_temporary = 0
      AND code = @code
      AND [date] BETWEEN @start_date AND @signal_date
),
weekly_down_step1 AS (
    SELECT *,
           CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS is_down,
           CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM weekly_down_base
),
weekly_down_step2 AS (
    SELECT *,
           SUM(reset_flag) OVER (PARTITION BY code ORDER BY [date]
                                 ROWS UNBOUNDED PRECEDING) AS td_seq_group
    FROM weekly_down_step1
),
weekly_down_final AS (
    SELECT code, [date], [close], prev4_close, is_down, reset_flag, td_seq_group,
           SUM(is_down) OVER (PARTITION BY code, td_seq_group ORDER BY [date]) AS weekly_td_down
    FROM weekly_down_step2
)

SELECT [date], 
       ROUND([close], 2) AS 收盘价,
       ROUND(prev4_close, 2) AS 前4周收盘,
       CASE WHEN is_down = 1 THEN '向下' ELSE '向上' END AS 方向,
       td_seq_group AS 序列组,
       weekly_td_down AS TD计数
FROM weekly_down_final
ORDER BY [date] DESC;
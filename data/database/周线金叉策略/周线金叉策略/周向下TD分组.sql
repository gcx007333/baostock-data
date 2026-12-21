USE HistoryData;
GO

DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
DECLARE @hold_days  INT  = 5;
DECLARE @eff_date   DATE = DATEADD(DAY, -120, @start_date);

WITH
week_with_lag AS (
    SELECT 
        code, date, ma5, ma10,
        LAG(ma5)  OVER (PARTITION BY code ORDER BY date) AS prev_ma5,
        LAG(ma10) OVER (PARTITION BY code ORDER BY date) AS prev_ma10
    FROM kline_weekly
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),

weekly_signal AS (
    SELECT code, date AS signal_date,
        CASE 
            WHEN ma5 < ma10 
             AND (ma10 - ma5) / NULLIF(ma10, 0) <= 0.01
             AND (prev_ma10 - prev_ma5) / NULLIF(prev_ma10, 0) > 0.01
            THEN 1 ELSE 0 
        END AS is_before_cross
    FROM week_with_lag
    WHERE date BETWEEN @start_date AND @end_date
),

divergence_signal AS (
    SELECT DISTINCT analysis_date, code
    FROM divergence_signal_history_v2
    WHERE analysis_date BETWEEN @start_date AND @end_date
      AND low_date_2nd IS NOT NULL
),

combined_signal AS (
    SELECT w.signal_date, w.code
    FROM weekly_signal w
    INNER JOIN divergence_signal d 
        ON w.code = d.code AND w.signal_date = d.analysis_date
    WHERE w.is_before_cross = 1
      AND w.code NOT LIKE 'sh.688%'
      AND w.code NOT LIKE 'sz.300%'
      AND w.code NOT LIKE 'sz.301%'
      AND w.code NOT LIKE 'sz.302%'
      AND w.code NOT LIKE 'sz.399%'
      AND w.code NOT LIKE 'sh.000%'
),

daily_kline AS (
    SELECT code, date, [open],
        LEAD([open], 1) OVER (PARTITION BY code ORDER BY date) AS next_open,
        LEAD([close], @hold_days) OVER (PARTITION BY code ORDER BY date) AS future_close
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND DATEADD(DAY, @hold_days + 10, @end_date)
),

signal_with_price AS (
    SELECT cs.signal_date, cs.code, k.next_open AS buy_price, k.future_close AS sell_price
    FROM combined_signal cs
    JOIN daily_kline k ON cs.code = k.code AND cs.signal_date = k.date
    WHERE k.next_open IS NOT NULL
),

weekly_raw AS (
    SELECT code, date, [close],
        LAG([close], 4) OVER (PARTITION BY code ORDER BY date) AS prev4_close
    FROM kline_weekly
    WHERE date BETWEEN @eff_date AND DATEADD(DAY, @hold_days + 10, @end_date)
),
weekly_td_step1 AS (
    SELECT *,
        CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS is_down,
        CASE WHEN [close] >= prev4_close OR prev4_close IS NULL THEN 1 ELSE 0 END AS reset_flag
    FROM weekly_raw
),
weekly_td_step2 AS (
    SELECT *,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY date ROWS UNBOUNDED PRECEDING) AS td_seq_group
    FROM weekly_td_step1
),
weekly_td AS (
    SELECT code, date,
        SUM(is_down) OVER (PARTITION BY code, td_seq_group ORDER BY date) AS td_down_count
    FROM weekly_td_step2
),

signal_with_td AS (
    SELECT sp.*, 
        ISNULL(wt.td_down_count, 0) AS weekly_td_down,
        ROW_NUMBER() OVER (PARTITION BY sp.signal_date, sp.code ORDER BY wt.date DESC) AS rn
    FROM signal_with_price sp
    LEFT JOIN weekly_td wt ON sp.code = wt.code AND wt.date <= sp.signal_date AND wt.td_down_count > 0
),

signal_with_return AS (
    SELECT 
        weekly_td_down,
        CASE 
            WHEN sell_price IS NOT NULL AND buy_price != 0
            THEN (sell_price - buy_price) / buy_price ELSE NULL 
        END AS return_1d,
        CASE 
            WHEN weekly_td_down = 0 THEN '无向下序列'
            WHEN weekly_td_down = 1 THEN '周线向下TD1'
            WHEN weekly_td_down = 2 THEN '周线向下TD2'
            WHEN weekly_td_down = 3 THEN '周线向下TD3'
            WHEN weekly_td_down = 4 THEN '周线向下TD4'
            WHEN weekly_td_down = 5 THEN '周线向下TD5'
            WHEN weekly_td_down = 6 THEN '周线向下TD6'
            WHEN weekly_td_down = 7 THEN '周线向下TD7'
            WHEN weekly_td_down = 8 THEN '周线向下TD8'
            WHEN weekly_td_down = 9 THEN '周线向下TD9'
            ELSE '周线向下TD9+'
        END AS weekly_td_group
    FROM signal_with_td
    WHERE rn = 1
),

grouped AS (
    SELECT weekly_td_group AS td_group, return_1d FROM signal_with_return
    UNION ALL
    SELECT '整体' AS td_group, return_1d FROM signal_with_return
)

SELECT 
    td_group AS 周线向下序列组,
    COUNT(*) AS 总信号数,
    COUNT(return_1d) AS 有效样本,
    COUNT(*) - COUNT(return_1d) AS 缺失样本,
    SUM(CASE WHEN return_1d > 0 THEN 1 ELSE 0 END) AS 盈利次数,
    SUM(CASE WHEN return_1d <= 0 THEN 1 ELSE 0 END) AS 亏损次数,
    ROUND(CAST(SUM(CASE WHEN return_1d > 0 THEN 1 ELSE 0 END) AS FLOAT) / NULLIF(COUNT(return_1d), 0), 4) AS 胜率,
    ROUND(AVG(return_1d), 4) AS 平均收益率,
    ROUND(STDEV(return_1d), 4) AS 收益率标准差,
    ROUND(SUM(return_1d), 4) AS 累计收益率,
    @hold_days AS 持有天数,
    '底背离+周线即将金叉×周线向下TD' AS 信号类型
FROM grouped
GROUP BY td_group
ORDER BY 
    CASE td_group
        WHEN '无向下序列' THEN 0
        WHEN '周线向下TD1' THEN 1 WHEN '周线向下TD2' THEN 2
        WHEN '周线向下TD3' THEN 3 WHEN '周线向下TD4' THEN 4
        WHEN '周线向下TD5' THEN 5 WHEN '周线向下TD6' THEN 6
        WHEN '周线向下TD7' THEN 7 WHEN '周线向下TD8' THEN 8
        WHEN '周线向下TD9' THEN 9 WHEN '周线向下TD9+' THEN 10
        WHEN '整体' THEN 99
    END;
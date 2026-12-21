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

-- ★ 获取信号日的日线DIF值
daily_dif AS (
    SELECT code, date, dif
    FROM kline_daily
    WHERE date BETWEEN @start_date AND @end_date
),

signal_with_dif AS (
    SELECT 
        cs.signal_date, 
        cs.code,
        d.dif,
        CASE WHEN d.dif > 0 THEN 'DIF零轴上方' ELSE 'DIF零轴下方' END AS dif_position
    FROM combined_signal cs
    INNER JOIN daily_dif d ON cs.code = d.code AND cs.signal_date = d.date
),

daily_kline AS (
    SELECT code, date, [open],
        LEAD([open], 1) OVER (PARTITION BY code ORDER BY date) AS next_open,
        LEAD([close], @hold_days) OVER (PARTITION BY code ORDER BY date) AS future_close
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND DATEADD(DAY, @hold_days + 10, @end_date)
),

signal_with_price AS (
    SELECT 
        sd.signal_date, 
        sd.code, 
        sd.dif_position,
        k.next_open AS buy_price, 
        k.future_close AS sell_price
    FROM signal_with_dif sd
    JOIN daily_kline k ON sd.code = k.code AND sd.signal_date = k.date
    WHERE k.next_open IS NOT NULL
),

signal_with_return AS (
    SELECT 
        dif_position,
        CASE 
            WHEN sell_price IS NOT NULL AND buy_price != 0
            THEN (sell_price - buy_price) / buy_price ELSE NULL 
        END AS return_1d
    FROM signal_with_price
),

grouped AS (
    SELECT dif_position AS dif_group, return_1d FROM signal_with_return
    UNION ALL
    SELECT '整体' AS dif_group, return_1d FROM signal_with_return
)

SELECT 
    dif_group AS DIF位置,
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
    '底背离+周线即将金叉×日线DIF位置' AS 信号类型
FROM grouped
GROUP BY dif_group
ORDER BY 
    CASE dif_group
        WHEN 'DIF零轴上方' THEN 1
        WHEN 'DIF零轴下方' THEN 2
        WHEN '整体' THEN 3
    END;
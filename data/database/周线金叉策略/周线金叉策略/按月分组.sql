USE HistoryData;
GO

DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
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
        LEAD([open], 1)  OVER (PARTITION BY code ORDER BY date) AS next_open,
        LEAD([close], 1)  OVER (PARTITION BY code ORDER BY date) AS future_close_1d,
        LEAD([close], 5)  OVER (PARTITION BY code ORDER BY date) AS future_close_5d,
        LEAD([close], 10) OVER (PARTITION BY code ORDER BY date) AS future_close_10d
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND DATEADD(DAY, 20, @end_date)
),

signal_with_price AS (
    SELECT 
        cs.signal_date, cs.code,
        YEAR(cs.signal_date) AS yr,
        MONTH(cs.signal_date) AS mth,
        k.next_open AS buy_price,
        k.future_close_1d AS sell_price_1d,
        k.future_close_5d AS sell_price_5d,
        k.future_close_10d AS sell_price_10d
    FROM combined_signal cs
    JOIN daily_kline k ON cs.code = k.code AND cs.signal_date = k.date
    WHERE k.next_open IS NOT NULL
),

returns AS (
    SELECT yr, mth, signal_date, code,
        CASE WHEN sell_price_1d IS NOT NULL AND buy_price != 0 
             THEN (sell_price_1d - buy_price) / buy_price END AS ret_1d,
        CASE WHEN sell_price_5d IS NOT NULL AND buy_price != 0 
             THEN (sell_price_5d - buy_price) / buy_price END AS ret_5d,
        CASE WHEN sell_price_10d IS NOT NULL AND buy_price != 0 
             THEN (sell_price_10d - buy_price) / buy_price END AS ret_10d
    FROM signal_with_price
),

-- 按年月分组
monthly AS (
    SELECT 
        yr AS 年份, mth AS 月份,
        CAST(yr AS VARCHAR) + '-' + RIGHT('0' + CAST(mth AS VARCHAR), 2) AS 年月,
        COUNT(*) AS 信号数,
        ROUND(AVG(ret_1d) * 100, 2) AS 持仓1天均收益,
        ROUND(AVG(ret_5d) * 100, 2) AS 持仓5天均收益,
        ROUND(AVG(ret_10d) * 100, 2) AS 持仓10天均收益,
        ROUND(SUM(CASE WHEN ret_1d > 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(ret_1d), 2) AS 持仓1天胜率,
        ROUND(SUM(CASE WHEN ret_5d > 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(ret_5d), 2) AS 持仓5天胜率,
        ROUND(SUM(CASE WHEN ret_10d > 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(ret_10d), 2) AS 持仓10天胜率
    FROM returns
    GROUP BY yr, mth
),

-- 按月份汇总（跨年合并）
month_summary AS (
    SELECT 
        月份,
        SUM(信号数) AS 信号数,
        ROUND(SUM(信号数 * 持仓1天均收益) / NULLIF(SUM(信号数), 0), 2) AS 持仓1天均收益,
        ROUND(SUM(信号数 * 持仓5天均收益) / NULLIF(SUM(信号数), 0), 2) AS 持仓5天均收益,
        ROUND(SUM(信号数 * 持仓10天均收益) / NULLIF(SUM(信号数), 0), 2) AS 持仓10天均收益,
        ROUND(SUM(信号数 * 持仓1天胜率) / NULLIF(SUM(信号数), 0), 2) AS 持仓1天胜率,
        ROUND(SUM(信号数 * 持仓5天胜率) / NULLIF(SUM(信号数), 0), 2) AS 持仓5天胜率,
        ROUND(SUM(信号数 * 持仓10天胜率) / NULLIF(SUM(信号数), 0), 2) AS 持仓10天胜率
    FROM monthly
    GROUP BY 月份
)

-- 详细：按年月
SELECT 年份, 月份, 信号数, 持仓1天均收益, 持仓1天胜率, 
       持仓5天均收益, 持仓5天胜率, 持仓10天均收益, 持仓10天胜率
FROM monthly
ORDER BY 年份, 月份;

-- 汇总：按月份（跨年合并），想看的话注释掉上面，打开下面
-- SELECT * FROM month_summary ORDER BY 月份;
USE HistoryData
GO

-- ============================================================
-- 底背离站上均线后 5 日收益统计 —— 增加量能过滤
-- 过滤条件：站上日成交量 > 前一日成交量的 1.5 倍
-- 注意：volume 字段为 bigint 类型
-- ============================================================
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
DECLARE @hold_days  INT  = 5;

DECLARE @eff_date   DATE = DATEADD(DAY, -60, @start_date);
DECLARE @max_date   DATE = DATEADD(DAY, @hold_days + 30, @end_date);

WITH
divergence AS (
    SELECT DISTINCT code, low_date_2nd
    FROM dbo.divergence_signal_history_v2
    WHERE low_date_2nd IS NOT NULL
),

kline_with_future AS (
    SELECT 
        code,
        date,
        [close],
        [volume],
        ma5,
        ma10,
        ma20,
        ma60,
        ma120,
        LEAD([close], @hold_days) OVER (
            PARTITION BY code 
            ORDER BY date
        ) AS future_close,
        -- 前一日成交量，用于判断放量突破
        LAG([volume]) OVER (
            PARTITION BY code 
            ORDER BY date
        ) AS prev_volume
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND @max_date
),

divergence_day_kline AS (
    SELECT 
        d.code,
        d.low_date_2nd,
        k.[close] AS divergence_close,
        k.ma5,
        k.ma10,
        k.ma20,
        k.ma60,
        k.ma120
    FROM divergence d
    JOIN kline_with_future k 
        ON d.code = k.code 
        AND d.low_date_2nd = k.date
),

break_events AS (
    SELECT 
        k.code,
        dk.low_date_2nd,
        k.date,
        k.[close],
        k.[volume],
        k.prev_volume,
        k.future_close,
        ma_type.ma_name,
        ma_type.ma_value
    FROM divergence_day_kline dk
    JOIN kline_with_future k 
        ON dk.code = k.code 
        AND k.date > dk.low_date_2nd
    CROSS APPLY (
        VALUES 
            ('MA5',   k.ma5,   dk.ma5),
            ('MA10',  k.ma10,  dk.ma10),
            ('MA20',  k.ma20,  dk.ma20),
            ('MA60',  k.ma60,  dk.ma60),
            ('MA120', k.ma120, dk.ma120)
    ) AS ma_type(ma_name, ma_value, divergence_ma_value)
    WHERE k.[close] > ma_type.ma_value                          -- 站上均线
      AND dk.divergence_close <= ma_type.divergence_ma_value    -- 背离时在均线下方
      AND k.prev_volume IS NOT NULL                             -- 有前一日量能数据
      AND k.[volume] > 1.5 * k.prev_volume                     -- 放量1.5倍以上
),

first_break AS (
    SELECT 
        code,
        low_date_2nd,
        ma_name,
        MIN(date) AS break_date
    FROM break_events
    GROUP BY code, low_date_2nd, ma_name
),

unique_break AS (
    SELECT 
        code,
        ma_name,
        break_date,
        MIN(low_date_2nd) AS low_date_2nd
    FROM first_break
    WHERE break_date BETWEEN @start_date AND @end_date
    GROUP BY code, ma_name, break_date
),

all_results AS (
    SELECT 
        u.code,
        u.ma_name,
        u.break_date,
        YEAR(u.break_date) AS 年份,
        k.[close] AS break_close,
        k.[volume] AS break_volume,
        k.prev_volume,
        CAST(k.[volume] AS FLOAT) / NULLIF(k.prev_volume, 0) AS vol_ratio,
        k.future_close AS end_close,
        CASE 
            WHEN k.future_close IS NOT NULL AND k.[close] != 0 
            THEN (k.future_close - k.[close]) / k.[close] 
            ELSE NULL 
        END AS return_period
    FROM unique_break u
    JOIN kline_with_future k 
        ON u.code = k.code 
        AND u.break_date = k.date
)

-- ============================================================
-- 主统计：按年份 + 均线
-- ============================================================
SELECT 
    年份,
    ma_name AS 均线,
    COUNT(*) AS 总交易次数,
    COUNT(return_period) AS 有效交易次数,
    COUNT(*) - COUNT(return_period) AS 缺失样本数,
    SUM(CASE WHEN return_period > 0 THEN 1 ELSE 0 END) AS 盈利次数,
    SUM(CASE WHEN return_period <= 0 THEN 1 ELSE 0 END) AS 亏损次数,
    ROUND(
        CAST(SUM(CASE WHEN return_period > 0 THEN 1 ELSE 0 END) AS FLOAT) 
        / NULLIF(COUNT(return_period), 0), 
        4
    ) AS 胜率,
    ROUND(AVG(return_period), 4) AS 平均收益率,
    ROUND(STDEV(return_period), 4) AS 收益率标准差,
    -- 平均放量倍数
    ROUND(AVG(vol_ratio), 2) AS 平均放量倍数,
    @hold_days AS 持有天数
FROM all_results
WHERE return_period IS NOT NULL
GROUP BY 年份, ma_name
ORDER BY 年份, ma_name;
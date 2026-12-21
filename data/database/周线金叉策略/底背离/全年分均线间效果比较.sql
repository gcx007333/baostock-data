USE HistoryData
GO

-- ============================================================
-- 首次站上各均线后 N 个交易日收益统计（优化版 v2）
-- 改进：
--   1. LEAD 窗口函数实现真正的 N 个交易日后取值
--   2. 合并 5 条均线的重复逻辑
--   3. 排除背离时已高于该均线的信号
--   4. 增加缺失样本数统计
-- ============================================================
DECLARE @start_date DATE = '2023-01-01';   -- 站上日区间起点
DECLARE @end_date   DATE = '2026-04-30';   -- 站上日区间终点
DECLARE @hold_days  INT  = 10;             -- 持有交易日数

DECLARE @eff_date   DATE = DATEADD(DAY, -60, @start_date);
DECLARE @max_date   DATE = DATEADD(DAY, @hold_days + 30, @end_date);

-- ============================================================
-- 1. 底背离信号池（去重）
-- ============================================================
WITH
divergence AS (
    SELECT DISTINCT code, low_date_2nd
    FROM dbo.divergence_signal_history_v2
    WHERE low_date_2nd IS NOT NULL
),

-- ============================================================
-- 2. K线数据 + LEAD取未来收盘价
-- ============================================================
kline_with_future AS (
    SELECT 
        code,
        date,
        [close],
        ma5,
        ma10,
        ma20,
        ma60,
        ma120,
        LEAD([close], @hold_days) OVER (
            PARTITION BY code 
            ORDER BY date
        ) AS future_close
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND @max_date
),

-- ============================================================
-- 3. 背离发生日的均线数据（用于判断当时是否已在均线上方）
-- ============================================================
divergence_day_kline AS (
    SELECT 
        d.code,
        d.low_date_2nd,
        k.[close]  AS divergence_close,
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

-- ============================================================
-- 4. 标记站上均线的事件，同时排除背离时已高于均线的信号
-- ============================================================
break_events AS (
    SELECT 
        k.code,
        dk.low_date_2nd,
        k.date,
        k.[close],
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
    -- 核心过滤：
    -- 1. 当天收盘价站上均线
    -- 2. 背离发生日收盘价必须 <= 对应均线（即背离时还在均线下方）
    WHERE k.[close] > ma_type.ma_value
      AND dk.divergence_close <= ma_type.divergence_ma_value
),

-- ============================================================
-- 5. 取背离后首次站上各均线的日期
-- ============================================================
first_break AS (
    SELECT 
        code,
        low_date_2nd,
        ma_name,
        MIN(date) AS break_date
    FROM break_events
    GROUP BY code, low_date_2nd, ma_name
),

-- ============================================================
-- 6. 去重：同一 code + break_date 保留最早的 low_date_2nd
--    并限定站上日在统计区间内
-- ============================================================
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

-- ============================================================
-- 7. 关联站上日详情 + 收益率计算
-- ============================================================
all_results AS (
    SELECT 
        u.code,
        u.ma_name,
        u.break_date,
        k.[close] AS break_close,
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
-- 8. 输出统计结果
-- ============================================================
SELECT 
    ma_name       AS 均线,
    COUNT(*)      AS 总交易次数,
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
    @hold_days AS 持有天数
FROM all_results
GROUP BY ma_name
ORDER BY ma_name;
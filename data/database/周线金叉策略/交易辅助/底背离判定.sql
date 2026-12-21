USE BaoStockData;
GO

-- =====================================================
-- 诊断脚本：华海药业 MACD 数据及底背离判定
-- 代码：sh.600521
-- =====================================================

DECLARE @code VARCHAR(20) = 'sz.300712';
DECLARE @start DATE = '2026-01-01';
DECLARE @end   DATE = '2026-04-30';

-- 1. 基础数据 + 金叉死叉标记
WITH raw_data AS (
    SELECT 
        date,
        [close],
        dif,
        dea,
        CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull,
        LAG(CASE WHEN dif > dea THEN 1 ELSE 0 END, 1) OVER (ORDER BY date) AS prev_is_bull
    FROM kline_daily
    WHERE code = @code AND date BETWEEN @start AND @end
),
cross_points AS (
    SELECT 
        date,
        [close],
        dif,
        dea,
        is_bull,
        prev_is_bull,
        CASE WHEN prev_is_bull = 1 AND is_bull = 0 THEN 1 ELSE 0 END AS is_death_cross,
        CASE WHEN prev_is_bull = 0 AND is_bull = 1 THEN 1 ELSE 0 END AS is_golden_cross
    FROM raw_data
)

-- 2. 输出所有记录，并标注金叉/死叉
SELECT 
    date,
    [close],
    dif,
    dea,
    is_bull,
    CASE WHEN is_golden_cross = 1 THEN '★ 金叉' WHEN is_death_cross = 1 THEN '▼ 死叉' ELSE '' END AS cross_mark,
    is_death_cross,
    is_golden_cross
FROM cross_points
ORDER BY date ASC;
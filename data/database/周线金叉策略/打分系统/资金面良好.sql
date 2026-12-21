-- ============================================================
-- 参数
-- ============================================================
DECLARE @start_date DATE = '2026-09-01';   -- 起始日
DECLARE @end_date DATE = '2026-09-28';     -- 截止日

-- ============================================================
-- 区间内资金因子持续为正的股票，输出截止日打分
-- ============================================================
WITH fund_range AS (
    -- 统计区间内每只股票的资金因子天数和正天数
    SELECT stock_code,
           COUNT(*) AS total_days,
           SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) AS pos_days
    FROM factor_daily
    WHERE [date] BETWEEN @start_date AND @end_date
      AND fund_score IS NOT NULL
    GROUP BY stock_code
),
all_positive AS (
    -- 筛选区间内每天资金因子都为正的
    SELECT stock_code
    FROM fund_range
    WHERE total_days = pos_days
      AND total_days >= DATEDIFF(DAY, @start_date, @end_date) * 0.6  -- 数据覆盖至少60%的日期
)
SELECT 
    fd.stock_code,
    sb.code_name,
    bs2.board_name AS 申万二级,
    fd.[date] AS 截止日,
    fd.rank,
    fd.grade,
    fd.core_score,
    fd.industry_score,
    fd.trend_score,
    fd.fund_score,
    fd.sentiment_score,
    fd.total_score,
    fd.market_cap_yi AS 市值亿
FROM factor_daily fd
JOIN all_positive ap ON fd.stock_code = ap.stock_code
LEFT JOIN stock_basic sb ON sb.code = fd.stock_code AND sb.type = '1'
LEFT JOIN stock_industry_sw sw2 ON fd.stock_code = sw2.stock_code AND sw2.board_level = 2
LEFT JOIN industry_board_sw bs2 ON sw2.board_code = bs2.board_code
WHERE fd.[date] = @end_date
ORDER BY fd.rank;
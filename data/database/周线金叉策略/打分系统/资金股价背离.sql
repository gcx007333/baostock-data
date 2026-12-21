use BaoStockData
-- ============================================================
-- 参数
-- ============================================================
DECLARE @eval_date DATE = '2026-10-09';    -- 评价日

-- ============================================================
-- 连续3次下跌（4天数据）+ 资金因子连续3次上涨（4天数据）
-- ============================================================
WITH trade_dates AS (
    SELECT DISTINCT TOP 4 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date
    ORDER BY [date] DESC
),
price_seq AS (
    SELECT k.code AS stock_code, k.[date], k.[close],
           ROW_NUMBER() OVER (PARTITION BY k.code ORDER BY k.[date] DESC) AS rn
    FROM kline_daily k
    WHERE k.[date] IN (SELECT [date] FROM trade_dates)
      AND k.tradestatus = 1
),
price_check AS (
    SELECT stock_code,
           MAX(CASE WHEN rn = 1 THEN [close] END) AS c1,
           MAX(CASE WHEN rn = 2 THEN [close] END) AS c2,
           MAX(CASE WHEN rn = 3 THEN [close] END) AS c3,
           MAX(CASE WHEN rn = 4 THEN [close] END) AS c4
    FROM price_seq
    GROUP BY stock_code
    HAVING MAX(CASE WHEN rn = 1 THEN [close] END) IS NOT NULL
       AND MAX(CASE WHEN rn = 2 THEN [close] END) IS NOT NULL
       AND MAX(CASE WHEN rn = 3 THEN [close] END) IS NOT NULL
       AND MAX(CASE WHEN rn = 4 THEN [close] END) IS NOT NULL
),
price_down AS (
    SELECT stock_code
    FROM price_check
    WHERE c1 < c2 AND c2 < c3 AND c3 < c4
),
fund_seq AS (
    SELECT f.stock_code, f.[date], f.fund_score,
           ROW_NUMBER() OVER (PARTITION BY f.stock_code ORDER BY f.[date] DESC) AS rn
    FROM factor_daily f
    WHERE f.[date] IN (SELECT [date] FROM trade_dates)
),
fund_check AS (
    SELECT stock_code,
           MAX(CASE WHEN rn = 1 THEN fund_score END) AS f1,
           MAX(CASE WHEN rn = 2 THEN fund_score END) AS f2,
           MAX(CASE WHEN rn = 3 THEN fund_score END) AS f3,
           MAX(CASE WHEN rn = 4 THEN fund_score END) AS f4
    FROM fund_seq
    GROUP BY stock_code
    HAVING MAX(CASE WHEN rn = 1 THEN fund_score END) IS NOT NULL
       AND MAX(CASE WHEN rn = 2 THEN fund_score END) IS NOT NULL
       AND MAX(CASE WHEN rn = 3 THEN fund_score END) IS NOT NULL
       AND MAX(CASE WHEN rn = 4 THEN fund_score END) IS NOT NULL
),
fund_up AS (
    SELECT stock_code, f1, f2, f3, f4
    FROM fund_check
    WHERE f1 > f2 AND f2 > f3 AND f3 > f4
)
SELECT 
    p.stock_code,
    sb.code_name,
    bs2.board_name AS 申万二级,
    fd.rank,
    fd.grade,
    fd.core_score,
    fd.industry_score,
    fd.fund_score,
    fd.trend_score,
    fd.sentiment_score,
    fd.market_cap_yi AS 市值亿,
    p.c1 AS 今收,
    p.c2 AS 昨收,
    p.c3 AS 前收,
    p.c4 AS 大前收,
    f.f1 AS 今日资金分,
    f.f2 AS 昨日资金分,
    f.f3 AS 前日资金分,
    f.f4 AS 大前日资金分
FROM price_down pd
JOIN price_check p ON pd.stock_code = p.stock_code
JOIN fund_up f ON pd.stock_code = f.stock_code
LEFT JOIN factor_daily fd ON pd.stock_code = fd.stock_code AND fd.[date] = @eval_date
LEFT JOIN stock_basic sb ON sb.code = pd.stock_code AND sb.type = '1'
LEFT JOIN stock_industry_sw sw2 ON pd.stock_code = sw2.stock_code AND sw2.board_level = 2
LEFT JOIN industry_board_sw bs2 ON sw2.board_code = bs2.board_code
WHERE fd.grade = 'A'
ORDER BY fd.rank;
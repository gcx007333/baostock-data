use BaoStockData
-- ============================================================
-- 参数
-- ============================================================
DECLARE @eval_date DATE = '2026-09-28';    -- 评价日
DECLARE @end_date DATE = '2026-10-28';     -- 收益终点日

-- ============================================================
-- 抽取 core + fund + sentiment 三因子在 N=10 / N=15 窗口内持续为正的股票
-- 输出打分信息 + 从评价日到收益日的累计涨幅
-- ============================================================
WITH trade_dates AS (
    SELECT DISTINCT TOP 20 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date
    ORDER BY [date] DESC
),
date_rank AS (
    SELECT [date], ROW_NUMBER() OVER (ORDER BY [date] DESC) AS rn
    FROM trade_dates
),
total_seq AS (
    SELECT f.stock_code, f.[date], f.fund_score, f.core_score, f.sentiment_score, dr.rn
    FROM factor_daily f
    JOIN date_rank dr ON f.[date] = dr.[date]
),
total_10 AS (
    SELECT stock_code, 'N=10' AS n_type
    FROM total_seq
    WHERE rn <= 10 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 10 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 10
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 10
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 10
),
total_15 AS (
    SELECT stock_code, 'N=15' AS n_type
    FROM total_seq
    WHERE rn <= 15 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 15 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 15
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 15
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 15
),
total_20 AS (
    SELECT stock_code, 'N=20' AS n_type
    FROM total_seq
    WHERE rn <= 20 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 20 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 20
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 20
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 20
),
combined AS (
    SELECT stock_code, n_type FROM total_10
    UNION ALL
    SELECT stock_code, n_type FROM total_15
    UNION ALL
    SELECT stock_code, n_type FROM total_20
)
SELECT 
    c.n_type AS 窗口,
    c.stock_code,
    sb.code_name,
    bs.board_name AS 申万一级,
    bs2.board_name AS 申万二级,
    fd.rank,
    fd.grade,
    fd.core_score,
    fd.industry_score,
    fd.trend_score,
    fd.fund_score,
    fd.sentiment_score,
    fd.total_score,
    -- 市值：优先用factor_daily里的，为空则用收盘价×总股本实时算
    COALESCE(fd.market_cap_yi, k0.[close] * fin.total_shares / 100000000.0) AS 市值亿,
    -- 累计涨幅
    CASE WHEN k1.[close] IS NOT NULL AND k0.[close] > 0 
         THEN (k1.[close] - k0.[close]) / k0.[close] * 100 
         ELSE NULL END AS 涨幅百分比
FROM combined c
LEFT JOIN factor_daily fd ON c.stock_code = fd.stock_code AND fd.[date] = @eval_date
LEFT JOIN stock_basic sb ON sb.code = c.stock_code AND sb.type = '1'
LEFT JOIN stock_industry_sw sw ON c.stock_code = sw.stock_code AND sw.board_level = 1
LEFT JOIN stock_industry_sw sw2 ON c.stock_code = sw2.stock_code AND sw2.board_level = 2
LEFT JOIN industry_board_sw bs ON sw.board_code = bs.board_code
LEFT JOIN industry_board_sw bs2 ON sw2.board_code = bs2.board_code
-- 评价日收盘价
LEFT JOIN kline_daily k0 ON c.stock_code = k0.code AND k0.[date] = @eval_date
-- 收益日收盘价
LEFT JOIN kline_daily k1 ON c.stock_code = k1.code AND k1.[date] = @end_date
-- 总股本（用于算市值）
LEFT JOIN (
    SELECT stock_code, net_profit / NULLIF(eps, 0) AS total_shares,
           ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY report_date DESC) AS rn
    FROM fin_quarterly
    WHERE eps IS NOT NULL AND eps <> 0 AND net_profit IS NOT NULL
) fin ON c.stock_code = fin.stock_code AND fin.rn = 1
ORDER BY 
    CASE c.n_type WHEN 'N=10' THEN 1 WHEN 'N=15' THEN 2 WHEN 'N=20' THEN 3 END,
    fd.rank;


-- ============================================================
-- 参数
-- ============================================================
DECLARE @eval_date2 DATE = '2026-10-09';    -- 评价日
DECLARE @end_date2 DATE = '2026-10-09';     -- 收益终点日

-- ============================================================
-- 抽取 core + fund + sentiment 三因子在 N=10 / N=15 窗口内持续为正的股票
-- 输出打分信息 + 从评价日到收益日的累计涨幅
-- ============================================================
WITH trade_dates AS (
    SELECT DISTINCT TOP 20 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date2
    ORDER BY [date] DESC
),
date_rank AS (
    SELECT [date], ROW_NUMBER() OVER (ORDER BY [date] DESC) AS rn
    FROM trade_dates
),
total_seq AS (
    SELECT f.stock_code, f.[date], f.fund_score, f.core_score, f.sentiment_score, dr.rn
    FROM factor_daily f
    JOIN date_rank dr ON f.[date] = dr.[date]
),
total_10 AS (
    SELECT stock_code, 'N=10' AS n_type
    FROM total_seq
    WHERE rn <= 10 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 10 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 10
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 10
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 10
),
total_15 AS (
    SELECT stock_code, 'N=15' AS n_type
    FROM total_seq
    WHERE rn <= 15 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 15 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 15
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 15
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 15
),
combined AS (
    SELECT stock_code, n_type FROM total_10
    UNION ALL
    SELECT stock_code, n_type FROM total_15
)
SELECT 
    c.n_type AS 窗口,
    c.stock_code,
    sb.code_name,
    bs.board_name AS 申万一级,
    bs2.board_name AS 申万二级,
    fd.rank,
    fd.grade,
    fd.core_score,
    fd.industry_score,
    fd.trend_score,
    fd.fund_score,
    fd.sentiment_score,
    fd.total_score,
    -- 市值：优先用factor_daily里的，为空则用收盘价×总股本实时算
    COALESCE(fd.market_cap_yi, k0.[close] * fin.total_shares / 100000000.0) AS 市值亿,
    -- 累计涨幅
    CASE WHEN k1.[close] IS NOT NULL AND k0.[close] > 0 
         THEN (k1.[close] - k0.[close]) / k0.[close] * 100 
         ELSE NULL END AS 涨幅百分比
FROM combined c
LEFT JOIN factor_daily fd ON c.stock_code = fd.stock_code AND fd.[date] = @eval_date2
LEFT JOIN stock_basic sb ON sb.code = c.stock_code AND sb.type = '1'
LEFT JOIN stock_industry_sw sw ON c.stock_code = sw.stock_code AND sw.board_level = 1
LEFT JOIN stock_industry_sw sw2 ON c.stock_code = sw2.stock_code AND sw2.board_level = 2
LEFT JOIN industry_board_sw bs ON sw.board_code = bs.board_code
LEFT JOIN industry_board_sw bs2 ON sw2.board_code = bs2.board_code
-- 评价日收盘价
LEFT JOIN kline_daily k0 ON c.stock_code = k0.code AND k0.[date] = @eval_date2
-- 收益日收盘价
LEFT JOIN kline_daily k1 ON c.stock_code = k1.code AND k1.[date] = @end_date2
-- 总股本（用于算市值）
LEFT JOIN (
    SELECT stock_code, net_profit / NULLIF(eps, 0) AS total_shares,
           ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY report_date DESC) AS rn
    FROM fin_quarterly
    WHERE eps IS NOT NULL AND eps <> 0 AND net_profit IS NOT NULL
) fin ON c.stock_code = fin.stock_code AND fin.rn = 1
ORDER BY 
    CASE c.n_type WHEN 'N=10' THEN 1 WHEN 'N=15' THEN 2 END,
    fd.rank;



-- ============================================================
-- 追加：第二组(2026-10-09, N=10/15) 有、第一组(2026-10-08, N=10/15/20) 没有的股票
-- ============================================================
DECLARE @eval_date_diff  DATE = '2026-10-08';
DECLARE @eval_date2_diff DATE = '2026-10-09';

;WITH trade_dates_d1 AS (
    SELECT DISTINCT TOP 20 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date_diff
    ORDER BY [date] DESC
),
date_rank_d1 AS (
    SELECT [date], ROW_NUMBER() OVER (ORDER BY [date] DESC) AS rn
    FROM trade_dates_d1
),
total_seq_d1 AS (
    SELECT f.stock_code, f.[date], f.fund_score, f.core_score, f.sentiment_score, dr.rn
    FROM factor_daily f
    JOIN date_rank_d1 dr ON f.[date] = dr.[date]
),
group1_diff AS (
    SELECT stock_code FROM total_seq_d1
    WHERE rn <= 10 AND fund_score IS NOT NULL AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 10
       AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 10
       AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 10
       AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 10
    UNION
    SELECT stock_code FROM total_seq_d1
    WHERE rn <= 15 AND fund_score IS NOT NULL AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 15
       AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 15
       AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 15
       AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 15
    UNION
    SELECT stock_code FROM total_seq_d1
    WHERE rn <= 20 AND fund_score IS NOT NULL AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 20
       AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 20
       AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 20
       AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 20
),
trade_dates_d2 AS (
    SELECT DISTINCT TOP 20 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date2_diff
    ORDER BY [date] DESC
),
date_rank_d2 AS (
    SELECT [date], ROW_NUMBER() OVER (ORDER BY [date] DESC) AS rn
    FROM trade_dates_d2
),
total_seq_d2 AS (
    SELECT f.stock_code, f.[date], f.fund_score, f.core_score, f.sentiment_score, dr.rn
    FROM factor_daily f
    JOIN date_rank_d2 dr ON f.[date] = dr.[date]
),
group2_diff AS (
    SELECT stock_code FROM total_seq_d2
    WHERE rn <= 10 AND fund_score IS NOT NULL AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 10
       AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 10
       AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 10
       AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 10
    UNION
    SELECT stock_code FROM total_seq_d2
    WHERE rn <= 15 AND fund_score IS NOT NULL AND core_score IS NOT NULL AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 15
       AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 15
       AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 15
       AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 15
)
SELECT
    g2.stock_code,
    sb.code_name,
    bs.board_name  AS 申万一级,
    bs2.board_name AS 申万二级,
    fd.rank,
    fd.grade,
    fd.core_score,
    fd.industry_score,
    fd.trend_score,
    fd.fund_score,
    fd.sentiment_score,
    fd.total_score,
    COALESCE(fd.market_cap_yi, k0.[close] * fin.total_shares / 100000000.0) AS 市值亿
FROM group2_diff g2
LEFT JOIN group1_diff g1 ON g1.stock_code = g2.stock_code
LEFT JOIN factor_daily fd ON fd.stock_code = g2.stock_code AND fd.[date] = @eval_date2_diff
LEFT JOIN stock_basic sb ON sb.code = g2.stock_code AND sb.type = '1'
LEFT JOIN stock_industry_sw sw  ON g2.stock_code = sw.stock_code  AND sw.board_level = 1
LEFT JOIN stock_industry_sw sw2 ON g2.stock_code = sw2.stock_code AND sw2.board_level = 2
LEFT JOIN industry_board_sw bs  ON sw.board_code  = bs.board_code
LEFT JOIN industry_board_sw bs2 ON sw2.board_code = bs2.board_code
LEFT JOIN kline_daily k0 ON k0.code = g2.stock_code AND k0.[date] = @eval_date2_diff
LEFT JOIN (
    SELECT stock_code, net_profit / NULLIF(eps, 0) AS total_shares,
           ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY report_date DESC) AS rn
    FROM fin_quarterly
    WHERE eps IS NOT NULL AND eps <> 0 AND net_profit IS NOT NULL
) fin ON fin.stock_code = g2.stock_code AND fin.rn = 1
WHERE g1.stock_code IS NULL
ORDER BY fd.rank;
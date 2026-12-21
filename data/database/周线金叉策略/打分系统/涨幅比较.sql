
use BaoStockData;
-- ============================================================
-- 参数
-- ============================================================
DECLARE @eval_date DATE = '2026-11-17';    -- 评价日
DECLARE @end_date DATE = '2026-11-18';     -- 收益终点日

-- ============================================================
-- 1. 一天涨幅
-- ============================================================
WITH ranked AS (
    SELECT stock_code, rank,
           NTILE(4) OVER (ORDER BY rank) AS quartile
    FROM factor_daily
    WHERE [date] = @eval_date AND pool IS NOT NULL
),
returns AS (
    SELECT r.stock_code, r.quartile,
           (k.[close] - k.preclose) / k.preclose AS ret
    FROM ranked r
    JOIN kline_daily k ON r.stock_code = k.code AND k.[date] = @end_date
)
SELECT 
    CASE quartile
        WHEN 1 THEN '1-50名'
        WHEN 2 THEN '51-100名'
        WHEN 3 THEN '101-150名'
        WHEN 4 THEN '151-200名'
    END AS rank_group,
    COUNT(*) AS cnt,
    AVG(ret) * 100 AS avg_pct_chg,
    SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS up_cnt,
    SUM(CASE WHEN ret < 0 THEN 1 ELSE 0 END) AS down_cnt
FROM returns
GROUP BY quartile
ORDER BY quartile;

-- ============================================================
-- 2. 多天涨幅（前1000名分10组）
-- ============================================================
WITH ranked AS (
    SELECT stock_code, rank, [date] AS rank_date,
           NTILE(10) OVER (ORDER BY rank) AS decile
    FROM factor_daily
    WHERE [date] = @eval_date
      AND rank <= 1000
),
returns AS (
    SELECT r.stock_code, r.decile,
           (k.[close] - k0.[close]) / k0.[close] AS ret
    FROM ranked r
    JOIN kline_daily k0 ON r.stock_code = k0.code AND k0.[date] = r.rank_date
    JOIN kline_daily k ON r.stock_code = k.code AND k.[date] = @end_date
)
SELECT 
    decile AS rank_group,
    COUNT(*) AS cnt,
    AVG(ret) * 100 AS avg_pct_chg,
    SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS up_cnt,
    SUM(CASE WHEN ret < 0 THEN 1 ELSE 0 END) AS down_cnt
FROM returns
GROUP BY decile
ORDER BY decile;

-- ============================================================
-- 3. 连续上涨比较
-- ============================================================
WITH trade_dates AS (
    SELECT DISTINCT TOP 3 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date
    ORDER BY [date] DESC
),
ranked AS (
    SELECT fd.stock_code, fd.[date], fd.rank, fd.grade,
           ROW_NUMBER() OVER (PARTITION BY fd.stock_code ORDER BY fd.[date] DESC) AS rn
    FROM factor_daily fd
    WHERE fd.[date] IN (SELECT [date] FROM trade_dates)
      AND fd.grade = 'A'
),
rank_pivot AS (
    SELECT stock_code,
           MAX(CASE WHEN rn = 1 THEN rank END) AS d1_rank,
           MAX(CASE WHEN rn = 2 THEN rank END) AS d2_rank,
           MAX(CASE WHEN rn = 3 THEN rank END) AS d3_rank
    FROM ranked
    GROUP BY stock_code
    HAVING MAX(CASE WHEN rn = 1 THEN rank END) IS NOT NULL
       AND MAX(CASE WHEN rn = 2 THEN rank END) IS NOT NULL
       AND MAX(CASE WHEN rn = 3 THEN rank END) IS NOT NULL
),
classified AS (
    SELECT stock_code,
           CASE WHEN d1_rank <= d2_rank AND d2_rank <= d3_rank THEN '连续上涨'
                ELSE '非连续上涨' END AS group_type
    FROM rank_pivot
),
returns AS (
    SELECT c.stock_code, c.group_type,
           (k1.[close] - k0.[close]) / k0.[close] AS ret
    FROM classified c
    JOIN kline_daily k0 ON c.stock_code = k0.code AND k0.[date] = @eval_date
    JOIN kline_daily k1 ON c.stock_code = k1.code AND k1.[date] = @end_date
)
SELECT 
    group_type,
    COUNT(*) AS cnt,
    AVG(ret) * 100 AS avg_ret_pct,
    SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS up_cnt,
    SUM(CASE WHEN ret < 0 THEN 1 ELSE 0 END) AS down_cnt
FROM returns
GROUP BY group_type
ORDER BY group_type;

-- ============================================================
-- 4. 资金因子持续为正的分组比较
-- ============================================================
-- 分别统计 N=3/5/10/15/20 个交易日内 fund_score 全部为正的股票
-- 按评价日排名分组，比较它们到终点日的收益
-- ============================================================

WITH trade_dates AS (
    -- 取评价日在内的最近20个交易日（最大窗口）
    SELECT DISTINCT TOP 20 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date
    ORDER BY [date] DESC
),
date_rank AS (
    -- 给每个交易日编号，rn=1 是最新
    SELECT [date], ROW_NUMBER() OVER (ORDER BY [date] DESC) AS rn
    FROM trade_dates
),
fund_seq AS (
    -- 每只股票在各交易日的资金因子
    SELECT f.stock_code, f.[date], f.fund_score, dr.rn
    FROM factor_daily f
    JOIN date_rank dr ON f.[date] = dr.[date]
),
-- N=3：rn<=3 的日期里资金因子全部>0
fund_3 AS (
    SELECT stock_code
    FROM fund_seq
    WHERE rn <= 3 AND fund_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 3 AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 3
),
fund_5 AS (
    SELECT stock_code
    FROM fund_seq
    WHERE rn <= 5 AND fund_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 5 AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 5
),
fund_10 AS (
    SELECT stock_code
    FROM fund_seq
    WHERE rn <= 10 AND fund_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 10 AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 10
),
fund_15 AS (
    SELECT stock_code
    FROM fund_seq
    WHERE rn <= 15 AND fund_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 15 AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 15
),
fund_20 AS (
    SELECT stock_code
    FROM fund_seq
    WHERE rn <= 20 AND fund_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 20 AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 20
),
-- 合并所有标记
combined AS (
    SELECT stock_code, 'N=3' AS n_type FROM fund_3
    UNION ALL
    SELECT stock_code, 'N=5' FROM fund_5
    UNION ALL
    SELECT stock_code, 'N=10' FROM fund_10
    UNION ALL
    SELECT stock_code, 'N=15' FROM fund_15
    UNION ALL
    SELECT stock_code, 'N=20' FROM fund_20
),
returns AS (
    SELECT c.stock_code, c.n_type,
           (k1.[close] - k0.[close]) / k0.[close] AS ret
    FROM combined c
    JOIN kline_daily k0 ON c.stock_code = k0.code AND k0.[date] = @eval_date
    JOIN kline_daily k1 ON c.stock_code = k1.code AND k1.[date] = @end_date
)
SELECT 
    n_type AS 窗口,
    COUNT(*) AS cnt,
    AVG(ret) * 100 AS avg_ret_pct,
    SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS up_cnt,
    SUM(CASE WHEN ret < 0 THEN 1 ELSE 0 END) AS down_cnt,
    CAST(SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(*) AS DECIMAL(5,1)) AS 上涨占比
FROM returns
GROUP BY n_type
ORDER BY 
    CASE n_type 
        WHEN 'N=3' THEN 1 
        WHEN 'N=5' THEN 2 
        WHEN 'N=10' THEN 3 
        WHEN 'N=15' THEN 4 
        WHEN 'N=20' THEN 5 
    END;

-- ============================================================
-- 基准比较：全市场 / A类 / B类 / C类
-- ============================================================
WITH grade_group AS (
    SELECT stock_code, grade,
           CASE grade 
               WHEN 'A' THEN 'A类'
               WHEN 'B' THEN 'B类'
               WHEN 'C' THEN 'C类'
               ELSE '未知'
           END AS grade_name
    FROM factor_daily
    WHERE [date] = @eval_date
),
grade_stats AS (
    SELECT grade_name AS 分组, stock_code
    FROM grade_group
    UNION ALL
    -- 全市场
    SELECT '全市场', stock_code FROM grade_group
),
returns AS (
    SELECT gs.分组, gs.stock_code,
           (k1.[close] - k0.[close]) / k0.[close] AS ret
    FROM grade_stats gs
    JOIN kline_daily k0 ON gs.stock_code = k0.code AND k0.[date] = @eval_date
    JOIN kline_daily k1 ON gs.stock_code = k1.code AND k1.[date] = @end_date
)
SELECT 
    分组,
    COUNT(*) AS cnt,
    AVG(ret) * 100 AS avg_ret_pct,
    SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS up_cnt,
    SUM(CASE WHEN ret < 0 THEN 1 ELSE 0 END) AS down_cnt,
    CAST(SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(*) AS DECIMAL(5,1)) AS 上涨占比
FROM returns
GROUP BY 分组
ORDER BY 
    CASE 分组
        WHEN '全市场' THEN 1
        WHEN 'A类' THEN 2
        WHEN 'B类' THEN 3
        WHEN 'C类' THEN 4
    END;



-- ============================================================
-- 6. 核心资金情绪三因子持续为正的分组比较
-- ============================================================
-- 分别统计 N=3/5/10/15/20 个交易日内 fund_score, core_score, sentiment_score 全部为正的股票
-- 按评价日排名分组，比较它们到终点日的收益
-- ============================================================

WITH trade_dates AS (
    -- 取评价日在内的最近20个交易日（最大窗口）
    SELECT DISTINCT TOP 20 [date]
    FROM factor_daily
    WHERE [date] <= @eval_date
    ORDER BY [date] DESC
),
date_rank AS (
    -- 给每个交易日编号，rn=1 是最新
    SELECT [date], ROW_NUMBER() OVER (ORDER BY [date] DESC) AS rn
    FROM trade_dates
),
total_seq AS (
    -- 每只股票在各交易日的资金因子
    SELECT f.stock_code, f.[date], f.fund_score, f.core_score, f.sentiment_score, dr.rn
    FROM factor_daily f
    JOIN date_rank dr ON f.[date] = dr.[date]
),
-- N=3：rn<=3 的日期里资金因子全部>0
total_3 AS (
    SELECT stock_code
    FROM total_seq
    WHERE rn <= 3 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL
      AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 3 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 3
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 3
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 3
),
total_5 AS (
    SELECT stock_code
    FROM total_seq
    WHERE rn <= 5 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL
      AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 5 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 5
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 5
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 5
),
total_10 AS (
    SELECT stock_code
    FROM total_seq
    WHERE rn <= 10 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL
      AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 10 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 10
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 10
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 10
),
total_15 AS (
    SELECT stock_code
    FROM total_seq
    WHERE rn <= 15 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL
      AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 15 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 15
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 15
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 15
),
total_20 AS (
    SELECT stock_code
    FROM total_seq
    WHERE rn <= 20 AND fund_score IS NOT NULL
      AND core_score IS NOT NULL
      AND sentiment_score IS NOT NULL
    GROUP BY stock_code
    HAVING COUNT(*) = 20 
      AND SUM(CASE WHEN fund_score > 0 THEN 1 ELSE 0 END) = 20
      AND SUM(CASE WHEN core_score > 0 THEN 1 ELSE 0 END) = 20
      AND SUM(CASE WHEN sentiment_score > 0 THEN 1 ELSE 0 END) = 20
),
-- 合并所有标记
combined AS (
    SELECT stock_code, 'N=3' AS n_type FROM total_3
    UNION ALL
    SELECT stock_code, 'N=5' FROM total_5
    UNION ALL
    SELECT stock_code, 'N=10' FROM total_10
    UNION ALL
    SELECT stock_code, 'N=15' FROM total_15
    UNION ALL
    SELECT stock_code, 'N=20' FROM total_20
),
returns AS (
    SELECT c.stock_code, c.n_type,
           (k1.[close] - k0.[close]) / k0.[close] AS ret
    FROM combined c
    JOIN kline_daily k0 ON c.stock_code = k0.code AND k0.[date] = @eval_date
    JOIN kline_daily k1 ON c.stock_code = k1.code AND k1.[date] = @end_date
)
SELECT 
    n_type AS 窗口,
    COUNT(*) AS cnt,
    AVG(ret) * 100 AS avg_ret_pct,
    SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) AS up_cnt,
    SUM(CASE WHEN ret < 0 THEN 1 ELSE 0 END) AS down_cnt,
    CAST(SUM(CASE WHEN ret > 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(*) AS DECIMAL(5,1)) AS 上涨占比
FROM returns
GROUP BY n_type
ORDER BY 
    CASE n_type 
        WHEN 'N=3' THEN 1 
        WHEN 'N=5' THEN 2 
        WHEN 'N=10' THEN 3 
        WHEN 'N=15' THEN 4 
        WHEN 'N=20' THEN 5 
    END;

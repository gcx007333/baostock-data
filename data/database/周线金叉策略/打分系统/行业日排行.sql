use BaoStockData;

-- ============================================================
-- 参数：只需要一个基准日期
-- 其余日期由 kline_daily 中的交易日自动向前推算
-- 交易日历来源：[BaoStockData].[dbo].[kline_daily]
-- 注意：kline_daily 是股票日线表，取按日去重后的 [date] 即为交易日列表
-- 关键：用 CAST([date] AS DATE) + GROUP BY 去重，避免 datetime 时间部分打散编号
-- ============================================================
DECLARE @base_date DATE = '2026-12-21';

-- 前1个交易日（对应原 yesterday）
DECLARE @d1 DATE;
-- 前2个交易日（对应原 yesterday2）
DECLARE @d2 DATE;
-- 20个交易日区间的起点（对应原 board_20d 的 BETWEEN 起始日）
-- 原逻辑：'2026-11-04' ~ '2026-12-01'，是含基准日在内的20个交易日
DECLARE @d20_start DATE;

-- 取基准日之前第1个交易日
SELECT @d1 = MAX(d)
FROM (
    SELECT CAST([date] AS DATE) AS d
    FROM [BaoStockData].[dbo].[kline_daily]
    WHERE CAST([date] AS DATE) < @base_date
    GROUP BY CAST([date] AS DATE)
) t;

-- 取基准日之前第2个交易日
SELECT @d2 = MAX(d)
FROM (
    SELECT CAST([date] AS DATE) AS d
    FROM [BaoStockData].[dbo].[kline_daily]
    WHERE CAST([date] AS DATE) < @d1
    GROUP BY CAST([date] AS DATE)
) t;

-- 取含基准日在内的第20个交易日（即向前数第19个交易日）
-- 按日去重后按日期倒序编号，取 rn = 20
SELECT @d20_start = [date]
FROM (
    SELECT CAST([date] AS DATE) AS [date],
           ROW_NUMBER() OVER (ORDER BY CAST([date] AS DATE) DESC) AS rn
    FROM [BaoStockData].[dbo].[kline_daily]
    WHERE CAST([date] AS DATE) <= @base_date
    GROUP BY CAST([date] AS DATE)
) t
WHERE rn = 20;

-- 调试时可取消注释查看推算出的日期（预期：2026-12-01 / 2026-11-30 / 2026-11-27 / 2026-11-04）
-- SELECT @base_date AS base_date, @d1 AS d1, @d2 AS d2, @d20_start AS d20_start;

WITH today AS (
    SELECT bs2.board_name AS industry, s.board_code,
           AVG(f.industry_score) AS avg_ind,
           COUNT(*) AS a_count,
           AVG(f.total_score) AS avg_total
    FROM factor_daily f
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2
    JOIN industry_board_sw bs2 ON s.board_code = bs2.board_code
    WHERE f.[date] = @base_date --AND f.grade = 'A'
    GROUP BY bs2.board_name, s.board_code
    HAVING COUNT(*) >= 3
),
yesterday AS (
    SELECT bs2.board_name AS industry, s.board_code,
           AVG(f.industry_score) AS avg_ind,
           COUNT(*) AS a_count,
           AVG(f.total_score) AS avg_total
    FROM factor_daily f
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2
    JOIN industry_board_sw bs2 ON s.board_code = bs2.board_code
    WHERE f.[date] = @d1 --AND f.grade = 'A'
    GROUP BY bs2.board_name, s.board_code
    HAVING COUNT(*) >= 3
),
yesterday2 AS (
    SELECT bs2.board_name AS industry, s.board_code,
           AVG(f.industry_score) AS avg_ind,
           COUNT(*) AS a_count,
           AVG(f.total_score) AS avg_total
    FROM factor_daily f
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2
    JOIN industry_board_sw bs2 ON s.board_code = bs2.board_code
    WHERE f.[date] = @d2 --AND f.grade = 'A'
    GROUP BY bs2.board_name, s.board_code
    HAVING COUNT(*) >= 3
),
ranked AS (
    SELECT t.*, y.avg_ind AS y_avg_ind, y.a_count AS y_a_count,y2.avg_ind AS y2_avg_ind,
           RANK() OVER (ORDER BY t.avg_ind DESC) AS t_rank,
           RANK() OVER (ORDER BY y.avg_ind DESC) AS y_rank,
           RANK() OVER (ORDER BY y2.avg_ind DESC) AS y2_rank
    FROM today t
    JOIN yesterday y ON t.board_code = y.board_code
    JOIN yesterday2 y2 ON t.board_code = y2.board_code
),
board_20d AS (
    SELECT bs2.board_name AS industry, s.board_code, AVG(f.industry_score) AS avg_ind_20d
    FROM factor_daily f 
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2 
    JOIN industry_board_sw bs2 ON s.board_code = bs2.board_code
    WHERE f.[date] BETWEEN @d20_start AND @base_date 
    GROUP BY bs2.board_name, s.board_code 
    HAVING COUNT(*) >= 3
),
board_20d_ranked AS (
    SELECT industry, board_code, avg_ind_20d, RANK() OVER (ORDER BY avg_ind_20d DESC) AS rank_20d 
    FROM board_20d
)
SELECT r.industry,r.board_code,r.a_count AS 股票数,
       t_rank-y_rank AS 排名差, y_rank-y2_rank AS 排名差2, y2_rank AS 前排名, y_rank AS 昨排名, t_rank AS 今排名,
       ROUND(y_avg_ind, 3) AS 昨avg_ind, ROUND(avg_ind, 3) AS 今avg_ind,
       y_a_count AS 昨A数, a_count AS 今A数,
       (a_count - y_a_count) AS A数增加,
       ROUND(avg_total, 3) AS 今avg_total
FROM ranked r
JOIN board_20d_ranked b ON r.board_code = b.board_code
--WHERE t_rank-y_rank < -10 and y_rank-y2_rank < -10 and t_rank-y2_rank < -30 and b.rank_20d < 80
WHERE t_rank-y_rank < -10 and t_rank-y2_rank < -30 and r.a_count >= 16
ORDER BY b.rank_20d, t_rank-y_rank, t_rank
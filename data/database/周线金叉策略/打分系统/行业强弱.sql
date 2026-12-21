use BaoStockData;

-- ============================================================
-- 参数
-- ============================================================
DECLARE @end_date DATE = '2026-12-16';
DECLARE @n INT = 20;   -- 回归窗口（交易日数）

-- ============================================================
-- 取截止日及之前的 N 个交易日，拼成日期列表
-- ============================================================
DECLARE @date_list NVARCHAR(MAX) = '';
SELECT @date_list = @date_list + '''' + CONVERT(VARCHAR(10), d, 120) + ''','
FROM (
    SELECT DISTINCT TOP (@n) [date] AS d
    FROM factor_daily
    WHERE [date] <= @end_date
    ORDER BY [date] DESC
) t;
SET @date_list = LEFT(@date_list, LEN(@date_list) - 1);

-- ============================================================
-- 动态 SQL
-- ============================================================
DECLARE @sql NVARCHAR(MAX) = '
WITH board_daily AS (
    -- 每个板块、每天的日均行业得分
    SELECT f.[date],
           s.board_code,
           AVG(f.industry_score * 1.0) AS score
    FROM factor_daily f
    JOIN stock_industry_sw s
      ON f.stock_code = s.stock_code
     AND s.board_level = 2
    WHERE f.[date] IN (' + @date_list + ')
      AND f.industry_score IS NOT NULL
    GROUP BY f.[date], s.board_code
),
board_seq AS (
    -- 给每个板块的日期按升序编号 x = 1..n
    SELECT board_code,
           [date],
           score,
           ROW_NUMBER() OVER (PARTITION BY board_code ORDER BY [date]) AS x
    FROM board_daily
),
board_reg AS (
    -- 回归所需的聚合量
    SELECT board_code,
           COUNT(*)                     AS n,
           SUM(x * 1.0)                 AS sum_x,
           SUM(score)                   AS sum_y,
           SUM(x * score)               AS sum_xy,
           SUM(x * x * 1.0)             AS sum_x2,
           SUM(score * score)           AS sum_y2
    FROM board_seq
    GROUP BY board_code
)
SELECT
    b.board_code,
    b.board_name,
    r.n                                   AS 有效天数,
    CAST(r.sum_y / NULLIF(r.n, 0) AS DECIMAL(18,4)) AS 日均得分,
    -- 回归斜率 beta = (n*sum_xy - sum_x*sum_y) / (n*sum_x2 - sum_x^2)
    CAST(
        (r.n * r.sum_xy - r.sum_x * r.sum_y) * 1.0
        / NULLIF(r.n * r.sum_x2 - r.sum_x * r.sum_x, 0)
    AS DECIMAL(18,6))                     AS 斜率,
    -- R² = (n*sum_xy - sum_x*sum_y)^2 / ((n*sum_x2 - sum_x^2)*(n*sum_y2 - sum_y^2))
    CAST(
        POWER(r.n * r.sum_xy - r.sum_x * r.sum_y, 2) * 1.0
        / NULLIF(
            (r.n * r.sum_x2 - r.sum_x * r.sum_x)
          * (r.n * r.sum_y2 - r.sum_y * r.sum_y), 0)
    AS DECIMAL(10,4))                     AS R2
FROM board_reg r
JOIN industry_board_sw b
  ON r.board_code = b.board_code
WHERE r.n = ' + CAST(@n AS VARCHAR(10)) + '   -- 只保留满 N 天的板块
ORDER BY 斜率 DESC;   -- 斜率越大，得分上升越快（板块越强）
';

EXEC sp_executesql @sql;

/*
输出列说明
列	含义
有效天数	该板块在窗口内有得分的天数，= @n 才保留
日均得分	窗口内得分的平均值，反映绝对水平
斜率	每天得分平均变化量，> 0 走强，< 0 走弱
R²	趋势的线性程度，越接近 1 越稳定；接近 0 说明上蹿下跳
怎么用这个结果
先按斜率排序：斜率 > 0 的板块是近期在走强的。

再用 R² 过滤：比如只看 R2 > 0.5 的，说明上升趋势比较稳，不是随机波动。

结合日均得分：斜率正但日均得分很低，可能是从底部反弹；斜率正且日均得分高，是强者恒强。

回到你的股票池：只在这些板块里，用 core_score / fund_score / sentiment_score 选个股。

几点提醒
窗口长度：@n = 20 是一个月左右。想更灵敏改 10，想更稳改 40 或 60。

满 N 天才保留：WHERE r.n = @n 会过滤掉数据不全的板块。如果你希望不满 N 天也显示，把这一行去掉，改成 WHERE r.n >= 3 之类。

斜率单位：得分的单位/天。因为得分是标准化后的值，斜率通常很小（比如 0.01 级别），这是正常的。

R² 为负：理论上 OLS 的 R² 在 0~1 之间，但用这个简化公式时，如果分母处理不当可能出现异常值。上面用了 NULLIF 防除零，实际跑出来应该在 0~1。
*/

use BaoStockData;

-- ============================================================
-- 参数
-- ============================================================
DECLARE @end_date2 DATE = '2026-08-13';
DECLARE @n2 INT = 20;   -- 回归窗口（交易日数）

-- ============================================================
-- 取截止日及之前的 N 个交易日，拼成日期列表
-- ============================================================
DECLARE @date_list2 NVARCHAR(MAX) = '';
SELECT @date_list2 = @date_list2 + '''' + CONVERT(VARCHAR(10), d, 120) + ''','
FROM (
    SELECT DISTINCT TOP (@n2) [date] AS d
    FROM factor_daily
    WHERE [date] <= @end_date2
    ORDER BY [date] DESC
) t;
SET @date_list2 = LEFT(@date_list2, LEN(@date_list2) - 1);

-- ============================================================
-- 动态 SQL
-- ============================================================
DECLARE @sql2 NVARCHAR(MAX) = '
WITH board_daily AS (
    -- 每个板块、每天的日均行业得分
    SELECT f.[date],
           s.board_code,
           AVG(f.industry_score * 1.0) AS score
    FROM factor_daily f
    JOIN stock_industry_sw s
      ON f.stock_code = s.stock_code
     AND s.board_level = 2
    WHERE f.[date] IN (' + @date_list2 + ')
      AND f.industry_score IS NOT NULL
    GROUP BY f.[date], s.board_code
),
board_seq AS (
    -- 给每个板块的日期按升序编号 x = 1..n
    SELECT board_code,
           [date],
           score,
           ROW_NUMBER() OVER (PARTITION BY board_code ORDER BY [date]) AS x
    FROM board_daily
),
board_reg AS (
    -- 回归所需的聚合量
    SELECT board_code,
           COUNT(*)                     AS n,
           SUM(x * 1.0)                 AS sum_x,
           SUM(score)                   AS sum_y,
           SUM(x * score)               AS sum_xy,
           SUM(x * x * 1.0)             AS sum_x2,
           SUM(score * score)           AS sum_y2
    FROM board_seq
    GROUP BY board_code
)
SELECT
    b.board_code,
    b.board_name,
    r.n                                   AS 有效天数,
    CAST(r.sum_y / NULLIF(r.n, 0) AS DECIMAL(18,4)) AS 日均得分,
    -- 回归斜率 beta = (n*sum_xy - sum_x*sum_y) / (n*sum_x2 - sum_x^2)
    CAST(
        (r.n * r.sum_xy - r.sum_x * r.sum_y) * 1.0
        / NULLIF(r.n * r.sum_x2 - r.sum_x * r.sum_x, 0)
    AS DECIMAL(18,6))                     AS 斜率,
    -- R² = (n*sum_xy - sum_x*sum_y)^2 / ((n*sum_x2 - sum_x^2)*(n*sum_y2 - sum_y^2))
    CAST(
        POWER(r.n * r.sum_xy - r.sum_x * r.sum_y, 2) * 1.0
        / NULLIF(
            (r.n * r.sum_x2 - r.sum_x * r.sum_x)
          * (r.n * r.sum_y2 - r.sum_y * r.sum_y), 0)
    AS DECIMAL(10,4))                     AS R2
FROM board_reg r
JOIN industry_board_sw b
  ON r.board_code = b.board_code
WHERE r.n = ' + CAST(@n2 AS VARCHAR(10)) + '   -- 只保留满 N 天的板块
ORDER BY 斜率 DESC;   -- 斜率越大，得分上升越快（板块越强）
';

EXEC sp_executesql @sql2;
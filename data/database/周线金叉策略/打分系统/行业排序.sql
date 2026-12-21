use BaoStockData;

-- ============================================================
-- 参数：截止日 + 天数
-- ============================================================
DECLARE @end_date DATE = '2026-12-21';
DECLARE @n INT = 20;

-- ============================================================
-- 取截止日及之前的 N 个交易日，直接拼成 '2026-09-11','2026-09-12',...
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
-- 拼每天的列
-- ============================================================
DECLARE @cols NVARCHAR(MAX) = '';

SELECT @cols = @cols +
    'MAX(CASE WHEN d.[date] = ''' + CONVERT(VARCHAR(10), d, 120) + ''' THEN d.ind_rank END) AS [' +
    CONVERT(VARCHAR(10), d, 120) + '],'
FROM (
    SELECT DISTINCT TOP (@n) [date] AS d
    FROM factor_daily
    WHERE [date] <= @end_date
    ORDER BY [date] DESC
) t
ORDER BY d;

SET @cols = LEFT(@cols, LEN(@cols) - 1);

-- ============================================================
-- 动态 SQL：日期列表直接内联，不再传表变量
-- ============================================================
DECLARE @sql NVARCHAR(MAX) = '
WITH daily_rank AS (
    SELECT [date], board_code,
           RANK() OVER (PARTITION BY [date] ORDER BY AVG(industry_score) DESC) AS ind_rank
    FROM factor_daily f
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2
    WHERE f.[date] IN (' + @date_list + ')
      AND f.industry_score IS NOT NULL
    GROUP BY [date], board_code
)
SELECT b.board_code, b.board_name, ' + @cols + ',
       CAST(AVG(d.ind_rank * 1.0) AS DECIMAL(10,2)) AS [' + CAST(@n AS VARCHAR(10)) + '日均排名]
FROM daily_rank d
JOIN industry_board_sw b ON d.board_code = b.board_code
GROUP BY b.board_code, b.board_name
ORDER BY [' + CAST(@n AS VARCHAR(10)) + '日均排名];';

EXEC sp_executesql @sql;
use BaoStockData;
WITH today AS (
    SELECT bs2.board_name AS industry, s.board_code,
           COUNT(*) AS a_count,
           AVG(f.industry_score) AS avg_ind
    FROM factor_daily f
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2
    JOIN industry_board_sw bs2 ON s.board_code = bs2.board_code
    WHERE f.[date] = '2026-10-09' AND f.grade = 'A'
    GROUP BY bs2.board_name, s.board_code
    HAVING COUNT(*) >= 2
),
yesterday AS (
    SELECT bs2.board_name AS industry, s.board_code,
           COUNT(*) AS a_count,
           AVG(f.industry_score) AS avg_ind
    FROM factor_daily f
    JOIN stock_industry_sw s ON f.stock_code = s.stock_code AND s.board_level = 2
    JOIN industry_board_sw bs2 ON s.board_code = bs2.board_code
    WHERE f.[date] = '2026-10-08' AND f.grade = 'A'
    GROUP BY bs2.board_name, s.board_code
    HAVING COUNT(*) >= 2
)
SELECT t.industry,
       y.a_count AS 昨A数, t.a_count AS 今A数,
       t.a_count - y.a_count AS A数变化,
       ROUND(y.avg_ind, 3) AS 昨avg_ind, ROUND(t.avg_ind, 3) AS 今avg_ind
FROM today t
JOIN yesterday y ON t.board_code = y.board_code
--WHERE t.a_count >= y.a_count
ORDER BY t.avg_ind DESC
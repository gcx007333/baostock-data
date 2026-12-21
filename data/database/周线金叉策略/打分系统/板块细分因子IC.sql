use BaoStockData
SELECT sub_factor,
       AVG(ic_5d) AS avg_ic5,
       AVG(ic_10d) AS avg_ic10,
       COUNT(ic_5d) AS days_5d,
       COUNT(ic_10d) AS days_10d,
       SUM(CASE WHEN ic_5d > 0 THEN 1 ELSE 0 END) * 1.0 / NULLIF(COUNT(ic_5d), 0) AS pos_ratio_5d,
       SUM(CASE WHEN ic_10d > 0 THEN 1 ELSE 0 END) * 1.0 / NULLIF(COUNT(ic_10d), 0) AS pos_ratio_10d,
       STDEV(ic_5d) AS std_ic5,
       CASE WHEN STDEV(ic_5d) > 0 THEN AVG(ic_5d) / STDEV(ic_5d) ELSE NULL END AS icir_5d,
       AVG(sample_count) AS avg_boards
FROM board_ic_scan_daily
WHERE [date] BETWEEN '2026-08-12' AND '2026-12-18'
GROUP BY sub_factor
ORDER BY icir_5d DESC;
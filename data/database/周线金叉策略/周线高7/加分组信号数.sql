-- 统计每周加分信号数量
WITH weekly_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close], dif, dea,
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_weekly WHERE is_temporary = 0 AND CAST([date] AS DATE) BETWEEN '2023-09-01' AND '2026-04-30'
),
td_raw AS (SELECT *, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up_flag FROM weekly_base),
td_reset AS (SELECT *, CASE WHEN up_flag = 1 THEN 0 ELSE 1 END AS reset_flag FROM td_raw),
td_seq AS (SELECT *, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS seq_id FROM td_reset),
td_final AS (SELECT *, SUM(up_flag) OVER (PARTITION BY code, seq_id ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_count FROM td_seq),
daily_up_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, '2023-09-01') AND CAST([date] AS DATE) <= '2026-04-30'
),
daily_up_seq AS (SELECT code, trade_date, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up, CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag FROM daily_up_base),
daily_up_grouped AS (SELECT code, trade_date, up, reset_flag, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id FROM daily_up_seq),
daily_up_count AS (SELECT code, trade_date, SUM(up) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_up_count FROM daily_up_grouped),
daily_down_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, '2023-09-01') AND CAST([date] AS DATE) <= '2026-04-30'
),
daily_down_seq AS (SELECT code, trade_date, CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS down, CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag FROM daily_down_base),
daily_down_grouped AS (SELECT code, trade_date, down, reset_flag, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id FROM daily_down_seq),
daily_down_count AS (SELECT code, trade_date, SUM(down) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_down_count FROM daily_down_grouped),
base_signals AS (
    SELECT t.code, t.trade_date, u.daily_up_count, d.daily_down_count
    FROM td_final t
    LEFT JOIN daily_up_count u ON t.code = u.code AND t.trade_date = u.trade_date
    LEFT JOIN daily_down_count d ON t.code = d.code AND t.trade_date = d.trade_date
    WHERE t.td_count = 6 AND t.dif > t.dea AND t.dif > 0
),
plus_signals AS (
    SELECT trade_date, code
    FROM base_signals
    WHERE (daily_down_count IN (4,6,8)) OR (daily_up_count = 9)
)
SELECT trade_date, COUNT(*) AS plus_count
FROM plus_signals
GROUP BY trade_date
ORDER BY trade_date;
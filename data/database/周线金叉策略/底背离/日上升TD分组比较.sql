USE HistoryData
GO

-- ============================================================
-- 底背离后第一个向上TD序列 × 日线TD分组 收益统计
-- 信号：底背离后首次出现各TD值(1~9)的日期
-- 买入：信号日下一个交易日开盘
-- 卖出：5个交易日后收盘
-- ============================================================
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
DECLARE @hold_days  INT  = 5;
DECLARE @eff_date   DATE = DATEADD(DAY, -120, @start_date);
DECLARE @max_date   DATE = DATEADD(DAY, @hold_days + 10, @end_date);

WITH
-- 1. 所有底背离事件，附带下一个底背离日期（区间终点）
divergence_events AS (
    SELECT 
        code,
        low_date_2nd,
        LEAD(low_date_2nd) OVER (PARTITION BY code ORDER BY low_date_2nd) AS next_low_date
    FROM (
        SELECT DISTINCT code, low_date_2nd
        FROM dbo.divergence_signal_history_v2
        WHERE low_date_2nd IS NOT NULL
    ) t
),

-- 2. 日线数据 + 全局向上TD序列
daily_td AS (
    SELECT 
        code, date, [open], [close],
        LAG([close], 4) OVER (PARTITION BY code ORDER BY date) AS prev4_close
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND @max_date
),
td_step1 AS (
    SELECT *,
        CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS is_up,
        CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM daily_td
),
td_step2 AS (
    SELECT *,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY date 
                              ROWS UNBOUNDED PRECEDING) AS td_seq_group
    FROM td_step1
),
td_final AS (
    SELECT 
        code, date, [open], [close],
        SUM(is_up) OVER (PARTITION BY code, td_seq_group ORDER BY date) AS td_up_count
    FROM td_step2
),

-- 3. 每个底背离事件区间内，各TD值首次出现的日期
signal_candidates AS (
    SELECT 
        de.code,
        de.low_date_2nd,
        de.next_low_date,
        td.date,
        td.td_up_count,
        td.[open],
        td.[close]
    FROM divergence_events de
    JOIN td_final td 
        ON de.code = td.code 
        AND td.date > de.low_date_2nd                          -- 底背离日之后
        AND (de.next_low_date IS NULL OR td.date < de.next_low_date)  -- 下一个底背离之前
        AND td.td_up_count BETWEEN 1 AND 9                     -- 只取TD1~9
),

-- 4. 每个(底背离事件, TD值)取最早日期
first_td_signal AS (
    SELECT 
        code, low_date_2nd, td_up_count,
        MIN(date) AS signal_date
    FROM signal_candidates
    GROUP BY code, low_date_2nd, td_up_count
),

-- 5. 关联信号日数据 + 买入卖出价
signal_prices AS (
    SELECT 
        fts.code,
        fts.low_date_2nd,
        fts.td_up_count,
        fts.signal_date,
        k_next.[open] AS buy_price,
        k_sell.[close] AS sell_price
    FROM first_td_signal fts
    OUTER APPLY (
        SELECT TOP 1 [open] 
        FROM kline_daily 
        WHERE code = fts.code AND date > fts.signal_date 
        ORDER BY date
    ) k_next
    OUTER APPLY (
        SELECT [close] FROM (
            SELECT [close], ROW_NUMBER() OVER (ORDER BY date) AS rn
            FROM kline_daily 
            WHERE code = fts.code AND date > fts.signal_date
        ) sub WHERE rn = @hold_days
    ) k_sell
    WHERE fts.signal_date BETWEEN @start_date AND @end_date
),

-- 6. 计算收益
signal_with_return AS (
    SELECT 
        code, low_date_2nd, td_up_count, signal_date,
        buy_price, sell_price,
        CASE 
            WHEN sell_price IS NOT NULL AND buy_price IS NOT NULL AND buy_price != 0
            THEN (sell_price - buy_price) / buy_price
            ELSE NULL 
        END AS return_5d
    FROM signal_prices
),

-- 7. 分组 + 整体
grouped AS (
    SELECT CONCAT('TD', td_up_count) AS td_group, code, signal_date, return_5d
    FROM signal_with_return
    UNION ALL
    SELECT '整体（不限日线）' AS td_group, code, signal_date, return_5d
    FROM signal_with_return
)

-- ============================================================
-- 输出
-- ============================================================
SELECT 
    td_group AS 日线序列组,
    COUNT(*) AS 总信号数,
    COUNT(return_5d) AS 有效样本,
    COUNT(*) - COUNT(return_5d) AS 缺失样本,
    SUM(CASE WHEN return_5d > 0 THEN 1 ELSE 0 END) AS 盈利次数,
    SUM(CASE WHEN return_5d <= 0 THEN 1 ELSE 0 END) AS 亏损次数,
    ROUND(
        CAST(SUM(CASE WHEN return_5d > 0 THEN 1 ELSE 0 END) AS FLOAT) 
        / NULLIF(COUNT(return_5d), 0), 
        4
    ) AS 胜率,
    ROUND(AVG(return_5d), 4) AS 平均收益率,
    ROUND(STDEV(return_5d), 4) AS 收益率标准差,
    ROUND(SUM(return_5d), 4) AS 累计收益率,
    @hold_days AS 持有天数,
    '底背离后向上TD' AS 信号类型
FROM grouped
GROUP BY td_group
ORDER BY 
    CASE td_group
        WHEN 'TD1' THEN 1 WHEN 'TD2' THEN 2 WHEN 'TD3' THEN 3
        WHEN 'TD4' THEN 4 WHEN 'TD5' THEN 5 WHEN 'TD6' THEN 6
        WHEN 'TD7' THEN 7 WHEN 'TD8' THEN 8 WHEN 'TD9' THEN 9
        WHEN '整体（不限日线）' THEN 10
    END;
USE HistoryData
GO

-- ============================================================
-- 底背离站上MA5信号 × 日线向下TD序列 分组收益统计（修正版）
-- 买入：信号日下一个交易日开盘
-- 卖出：5个交易日后收盘
-- ============================================================
DECLARE @start_date DATE = '2023-01-01';
DECLARE @end_date   DATE = '2026-04-30';
DECLARE @hold_days  INT  = 5;
DECLARE @eff_date   DATE = DATEADD(DAY, -120, @start_date);
DECLARE @max_date   DATE = DATEADD(DAY, @hold_days + 10, @end_date);

WITH
-- 1. 底背离信号
divergence AS (
    SELECT DISTINCT code, low_date_2nd
    FROM dbo.divergence_signal_history_v2
    WHERE low_date_2nd IS NOT NULL
),

-- 2. 日线数据（只带 prev4_close，不提前算 future_close）
kline_base AS (
    SELECT 
        code, date, [open], [close],
        LAG([close], 4) OVER (PARTITION BY code ORDER BY date) AS prev4_close
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND @max_date
),

-- 3. 向下TD序列
td_step1 AS (
    SELECT *,
        CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS is_down,
        CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM kline_base
),
td_step2 AS (
    SELECT *,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY date 
                              ROWS UNBOUNDED PRECEDING) AS td_group
    FROM td_step1
),
td_final AS (
    SELECT 
        code, date, [open], [close],
        SUM(is_down) OVER (PARTITION BY code, td_group ORDER BY date) AS td_down_count
    FROM td_step2
),

-- 4. MA5
daily_data AS (
    SELECT 
        code, date, [open], [close], td_down_count,
        AVG([close]) OVER (PARTITION BY code ORDER BY date 
                           ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS ma5
    FROM td_final
),

-- 5. 底背离日K线
divergence_day_kline AS (
    SELECT d.code, d.low_date_2nd,
           k.[close] AS divergence_close, k.ma5 AS divergence_ma5
    FROM divergence d
    JOIN daily_data k ON d.code = k.code AND d.low_date_2nd = k.date
),

-- 6. 站上MA5事件
break_events AS (
    SELECT k.code, dk.low_date_2nd, k.date,
           k.[open], k.[close], k.td_down_count
    FROM divergence_day_kline dk
    JOIN daily_data k ON dk.code = k.code AND k.date > dk.low_date_2nd
    WHERE k.[close] > k.ma5
      AND dk.divergence_close <= dk.divergence_ma5
),

-- 7. 首次站上
first_break AS (
    SELECT code, low_date_2nd, date AS signal_date, td_down_count
    FROM (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY code, low_date_2nd ORDER BY date) AS rn
        FROM break_events
    ) t WHERE rn = 1 AND date BETWEEN @start_date AND @end_date
),

-- 8. 统一的买入/卖出价格查询（一次性 LEAD，参照系一致）
signal_prices AS (
    SELECT 
        fb.code, fb.signal_date, fb.td_down_count,
        k_next.[open] AS buy_price,          -- 信号日下一交易日开盘
        k_sell.[close] AS sell_price          -- 信号日后第5个交易日收盘
    FROM first_break fb
    OUTER APPLY (
        SELECT TOP 1 [open] FROM kline_daily 
        WHERE code = fb.code AND date > fb.signal_date 
        ORDER BY date
    ) k_next
    OUTER APPLY (
        SELECT [close] FROM (
            SELECT [close], ROW_NUMBER() OVER (ORDER BY date) AS rn
            FROM kline_daily 
            WHERE code = fb.code AND date > fb.signal_date
        ) sub WHERE rn = @hold_days
    ) k_sell
),

-- 9. 计算收益
signal_with_return AS (
    SELECT 
        code, signal_date, td_down_count, buy_price, sell_price,
        CASE 
            WHEN sell_price IS NOT NULL AND buy_price IS NOT NULL AND buy_price != 0
            THEN (sell_price - buy_price) / buy_price
            ELSE NULL 
        END AS return_5d,
        CASE
            WHEN td_down_count BETWEEN 4 AND 9 
            THEN CONCAT('TD', td_down_count)
            ELSE '其他序列'
        END AS td_group
    FROM signal_prices
),

-- 10. 汇总
grouped AS (
    SELECT td_group, code, signal_date, return_5d FROM signal_with_return
    UNION ALL
    SELECT '整体（不限日线）', code, signal_date, return_5d FROM signal_with_return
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
    '底背离站上MA5' AS 信号类型
FROM grouped
GROUP BY td_group
ORDER BY 
    CASE td_group
        WHEN 'TD4' THEN 1 WHEN 'TD5' THEN 2 WHEN 'TD6' THEN 3
        WHEN 'TD7' THEN 4 WHEN 'TD8' THEN 5 WHEN 'TD9' THEN 6
        WHEN '其他序列' THEN 7 WHEN '整体（不限日线）' THEN 8
    END;
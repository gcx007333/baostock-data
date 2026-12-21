USE HistoryData
GO

-- ============================================================
-- 底背离站上MA5 × 最近周线向下TD序列 分组收益统计
-- 信号：底背离后首次站上MA5
-- 分组：信号日前最近一条周线向下TD序列的计数值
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

-- 2. 日线数据 + MA5 + 未来价格
daily_kline AS (
    SELECT 
        code, date, [open], [close],
        AVG([close]) OVER (PARTITION BY code ORDER BY date 
                           ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS ma5,
        LEAD([open], 1) OVER (PARTITION BY code ORDER BY date) AS next_open,
        LEAD([close], @hold_days) OVER (PARTITION BY code ORDER BY date) AS future_close
    FROM kline_daily
    WHERE date BETWEEN @eff_date AND @max_date
),

-- 3. 底背离日K线
divergence_day_kline AS (
    SELECT d.code, d.low_date_2nd,
           k.[close] AS divergence_close, k.ma5 AS divergence_ma5
    FROM divergence d
    JOIN daily_kline k ON d.code = k.code AND d.low_date_2nd = k.date
),

-- 4. 站上MA5事件（取首次，保留 next_open 和 future_close）
first_break AS (
    SELECT code, low_date_2nd, break_date, next_open, future_close
    FROM (
        SELECT 
            k.code, dk.low_date_2nd, k.date AS break_date,
            k.next_open, k.future_close,
            ROW_NUMBER() OVER (PARTITION BY k.code, dk.low_date_2nd ORDER BY k.date) AS rn
        FROM divergence_day_kline dk
        JOIN daily_kline k ON dk.code = k.code AND k.date > dk.low_date_2nd
        WHERE k.[close] > k.ma5
          AND dk.divergence_close <= dk.divergence_ma5
    ) t
    WHERE rn = 1 
      AND break_date BETWEEN @start_date AND @end_date
),

-- 5. 周线向下TD序列
weekly_raw AS (
    SELECT 
        code, date, [close],
        LAG([close], 4) OVER (PARTITION BY code ORDER BY date) AS prev4_close
    FROM kline_weekly
    WHERE is_temporary = 0
),
weekly_td_step1 AS (
    SELECT *,
        CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS is_down,
        CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag
    FROM weekly_raw
),
weekly_td_step2 AS (
    SELECT *,
        SUM(reset_flag) OVER (PARTITION BY code ORDER BY date 
                              ROWS UNBOUNDED PRECEDING) AS td_seq_group
    FROM weekly_td_step1
),
weekly_td_final AS (
    SELECT 
        code, date,
        SUM(is_down) OVER (PARTITION BY code, td_seq_group ORDER BY date) AS td_down_count
    FROM weekly_td_step2
),

-- 6. 每个信号日找最近一条周线向下序列
signal_weekly_match AS (
    SELECT 
        fb.code,
        fb.low_date_2nd,
        fb.break_date,
        fb.next_open,
        fb.future_close,
        ISNULL(wt.td_down_count, 0) AS weekly_td_down,
        ROW_NUMBER() OVER (
            PARTITION BY fb.code, fb.low_date_2nd 
            ORDER BY wt.date DESC
        ) AS rn
    FROM first_break fb
    LEFT JOIN weekly_td_final wt 
        ON fb.code = wt.code 
        AND wt.date <= fb.break_date
        AND wt.td_down_count > 0
),

-- 7. 取最近一条 + 计算收益
signal_with_return AS (
    SELECT 
        code, break_date, weekly_td_down,
        next_open AS buy_price,
        future_close AS sell_price,
        CASE 
            WHEN future_close IS NOT NULL AND next_open IS NOT NULL AND next_open != 0
            THEN (future_close - next_open) / next_open
            ELSE NULL 
        END AS return_5d,
        CASE 
            WHEN weekly_td_down = 0 THEN '无向下序列'
            WHEN weekly_td_down = 1 THEN '周线向下TD1'
            WHEN weekly_td_down = 2 THEN '周线向下TD2'
            WHEN weekly_td_down = 3 THEN '周线向下TD3'
            WHEN weekly_td_down = 4 THEN '周线向下TD4'
            WHEN weekly_td_down = 5 THEN '周线向下TD5'
            WHEN weekly_td_down = 6 THEN '周线向下TD6'
            WHEN weekly_td_down = 7 THEN '周线向下TD7'
            WHEN weekly_td_down = 8 THEN '周线向下TD8'
            WHEN weekly_td_down = 9 THEN '周线向下TD9'
            ELSE '周线向下TD9+'
        END AS weekly_td_group
    FROM signal_weekly_match
    WHERE rn = 1
),

-- 8. 分组 + 整体
grouped AS (
    SELECT weekly_td_group AS td_group, code, break_date, return_5d
    FROM signal_with_return
    UNION ALL
    SELECT '整体' AS td_group, code, break_date, return_5d
    FROM signal_with_return
)

-- ============================================================
-- 输出
-- ============================================================
SELECT 
    td_group AS 周线向下序列组,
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
    '底背离站上MA5x周线向下TD' AS 信号类型
FROM grouped
GROUP BY td_group
ORDER BY 
    CASE td_group
        WHEN '无向下序列' THEN 0
        WHEN '周线向下TD1' THEN 1 WHEN '周线向下TD2' THEN 2
        WHEN '周线向下TD3' THEN 3 WHEN '周线向下TD4' THEN 4
        WHEN '周线向下TD5' THEN 5 WHEN '周线向下TD6' THEN 6
        WHEN '周线向下TD7' THEN 7 WHEN '周线向下TD8' THEN 8
        WHEN '周线向下TD9' THEN 9 WHEN '周线向下TD9+' THEN 10
        WHEN '整体' THEN 99
    END;
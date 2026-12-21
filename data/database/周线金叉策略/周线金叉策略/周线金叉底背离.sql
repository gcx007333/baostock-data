USE BaostockData;
GO

-- =====================================================
-- 参数：分析日期区间（修改这里即可）
-- =====================================================
DECLARE @start_date DATE = '2026-05-28';
DECLARE @end_date   DATE = '2026-05-28';  -- 单日就填同一天，区间就填范围

-- =====================================================
-- 1. 周线LAG（用于周线金叉判断）
-- =====================================================
WITH week_with_lag AS (
    SELECT 
        code,
        date,
        ma5,
        ma10,
        [open],
        [close],
        high,
        low,
        volume,
        LAG(ma5)  OVER (PARTITION BY code ORDER BY date) AS prev_ma5,
        LAG(ma10) OVER (PARTITION BY code ORDER BY date) AS prev_ma10
    FROM kline_weekly
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),

-- =====================================================
-- 2. 周线即将金叉判断
-- =====================================================
weekly_golden_cross_signal AS (
    SELECT 
        code,
        date,
        ma5,
        ma10,
        prev_ma5,
        prev_ma10,
        [close],
        low,
        high,
        volume,
        -- 即将金叉：当前MA5接近或超过MA10，且上一周MA5还在MA10下方
        CASE 
            WHEN ma5 >= ma10 * 0.99 
             AND prev_ma5 < prev_ma10 * 0.99
            THEN 1 
            ELSE 0 
        END AS is_before_cross,
        ROUND((ma5 - ma10) / ma10 * 100, 3) AS ma_diff_percent
    FROM week_with_lag
    WHERE date BETWEEN @start_date AND @end_date
),

-- =====================================================
-- 3. 底背离信号筛选（第二低点日与分析日不超过20个交易日）
-- =====================================================
divergence_filtered AS (
    SELECT 
        analysis_date,
        code,
        code_name,
        sector_name,
        curr_price,
        low_date_2nd,        -- 第二低点日期
        low_price_2nd,       -- 第二低点价格
        low_dif_2nd,         -- 第二低点DIF
        low_date_1st,        -- 第一低点日期
        low_price_1st,       -- 第一低点价格
        low_dif_1st,         -- 第一低点DIF
        total_score_core,
        quality_grade,
        DATEDIFF(DAY, low_date_2nd, analysis_date) AS days_from_2nd_low
    FROM divergence_signal_history_v2
    WHERE analysis_date BETWEEN @start_date AND @end_date
      AND low_date_2nd IS NOT NULL
      -- 第二低点日与分析日不超过20个交易日
      AND DATEDIFF(DAY, low_date_2nd, analysis_date) BETWEEN 0 AND 20
),

-- =====================================================
-- 4. 合并：周线即将金叉 + 底背离
-- =====================================================
final_result AS (
    SELECT 
        w.date AS analysis_date,
        w.code,
        d.code_name,
        d.sector_name,
        -- 周线信息
        w.ma5,
        w.ma10,
        w.[close] AS weekly_close,
        w.ma_diff_percent,
        -- 底背离信息
        d.curr_price,
        d.low_date_2nd,
        d.low_price_2nd,
        d.low_dif_2nd,
        d.low_date_1st,
        d.low_price_1st,
        d.low_dif_1st,
        d.days_from_2nd_low,
        d.total_score_core,
        d.quality_grade
    FROM weekly_golden_cross_signal w
    INNER JOIN divergence_filtered d 
        ON w.code = d.code 
        AND w.date = d.analysis_date
    WHERE w.is_before_cross = 1  -- 只取即将金叉的
)

-- =====================================================
-- 最终输出
-- =====================================================
SELECT 
    analysis_date,
    code,
    code_name,
    sector_name,
    -- 周线金叉指标
    ma5,
    ma10,
    weekly_close,
    ma_diff_percent AS ma5_vs_ma10_pct,
    -- 底背离指标
    curr_price,
    low_date_2nd,
    low_price_2nd,
    low_dif_2nd,
    low_date_1st,
    low_price_1st,
    low_dif_1st,
    days_from_2nd_low,
    -- 底背离质量
    total_score_core,
    quality_grade,
    -- 信号描述
    '周线即将金叉+底背离(20日内)' AS signal_combo
FROM final_result
ORDER BY analysis_date, total_score_core DESC;
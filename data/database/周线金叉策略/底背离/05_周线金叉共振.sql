USE BaoStockData;
GO

-- =====================================================
-- 共振观察池查询（新版：直接读取预计算字段）
-- 说明：所有指标均由存储过程 usp_Divergence_Signal_Update_V3 预计算完成
-- =====================================================
DECLARE @analysis_date DATE = '2026-04-17';  -- 信号日期（T-1）

WITH latest_unique AS (
    SELECT 
        code,
        analysis_date,
        signal_phase,
        total_score_core,
        quality_grade,
        risk_count,
        curr_price,
        curr_dif,
        curr_dea,
        last_golden_date,
        days_since_golden,
        rise_since_golden_pct,
        ma_position,
        net_inflow_5d_wan,
        -- 新增预计算字段
        gain_3d,
        gain_5d,
        dist_20d_high,
        rsi6,
        weekly_golden_strict,
        weekly_golden_loose,
        top_div_days_since,
        top_div_cooling_penalty,
        prev_daily_gain,
        is_daily_macd_death_cross,
        ROW_NUMBER() OVER (
            PARTITION BY code 
            ORDER BY 
                CASE signal_phase 
                    WHEN '已金叉' THEN 1 
                    WHEN '即将金叉' THEN 2 
                    ELSE 3 
                END,
                total_score_core DESC
        ) AS rn
    FROM dbo.divergence_signal_history_v2
    WHERE analysis_date = @analysis_date
),
latest_record AS (
    SELECT * FROM latest_unique WHERE rn = 1
),
prev_record AS (
    SELECT 
        code,
        MAX(total_score_core) AS prev_score
    FROM dbo.divergence_signal_history_v2
    WHERE analysis_date = DATEADD(day, -1, @analysis_date)
      AND signal_phase IN ('即将金叉', '已金叉', '等待金叉')
    GROUP BY code
),
daily_improving AS (
    SELECT 
        l.*,
        p.prev_score,
        l.total_score_core - ISNULL(p.prev_score, l.total_score_core) AS score_change,
        CASE 
            WHEN l.total_score_core > p.prev_score THEN '上升'
            WHEN l.total_score_core < p.prev_score THEN '下降'
            ELSE '平稳'
        END AS trend
    FROM latest_record l
    LEFT JOIN prev_record p ON l.code = p.code
    WHERE l.signal_phase IN ('即将金叉', '已金叉')
      --AND (l.total_score_core > p.prev_score OR p.prev_score IS NULL)
      AND l.risk_count <= 1
)

-- =====================================================
-- 最终输出：所有字段直接取自表，无需额外计算
-- =====================================================
SELECT 
    di.code,
    sb.code_name,
    di.signal_phase,
    di.total_score_core,
    di.quality_grade,
    di.risk_count,
    di.curr_price,
    di.curr_dif,
    di.curr_dea,
    di.last_golden_date,
    di.days_since_golden,
    di.rise_since_golden_pct,
    di.ma_position,
    di.net_inflow_5d_wan,
    di.prev_score,
    di.score_change,
    di.trend,
    -- 追高过滤指标
    di.gain_3d,
    di.gain_5d,
    di.dist_20d_high,
    di.rsi6,
    di.prev_daily_gain,
    -- 周线共振（直接读取预计算标志）
    ISNULL(di.weekly_golden_strict, 0) AS weekly_golden_strict,
    ISNULL(di.weekly_golden_loose, 0) AS weekly_golden_loose,
    CASE 
        WHEN di.weekly_golden_strict = 1 THEN '★ 严格共振'
        WHEN di.weekly_golden_loose = 1 THEN '★ 宽松共振'
        ELSE ''
    END AS resonance_level,
    -- 顶背离冷却信息
    di.top_div_days_since,
    di.top_div_cooling_penalty,
    -- 日线MACD死叉标志（可用于卖出判断）
    di.is_daily_macd_death_cross
FROM daily_improving di
LEFT JOIN stock_basic sb ON sb.code = di.code
ORDER BY 
    resonance_level DESC,
    di.score_change DESC,
    di.total_score_core DESC;
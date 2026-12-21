USE BaostockData;
GO

-- =====================================================
-- 观察池查询：发现信号正在改善且未持仓的标的（去重版）
-- =====================================================
DECLARE @latest_date DATE = '2026-04-13';  -- 最近的分析日期

WITH latest_unique AS (
    -- 为每只股票在最新日期选择唯一一条记录（优先级：已金叉 > 即将金叉 > 等待金叉，评分高者优先）
    SELECT 
        code,
        analysis_date,
        signal_phase,
        total_score_core,
        quality_grade,
        risk_count,
        curr_dif,
        curr_dea,
        last_golden_date,
        days_since_golden,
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
    WHERE analysis_date = @latest_date
),
latest_record AS (
    SELECT * FROM latest_unique WHERE rn = 1
),
prev_record AS (
    -- 获取前一交易日的评分（注意也要去重，但简化处理：取同一code在前一日评分最高的记录）
    SELECT 
        code,
        MAX(total_score_core) AS prev_score
    FROM dbo.divergence_signal_history_v2
    WHERE analysis_date = DATEADD(day, -1, @latest_date)
      AND signal_phase IN ('即将金叉', '已金叉', '等待金叉')
    GROUP BY code
),
score_trend AS (
    SELECT 
        l.code,
        l.analysis_date,
        l.signal_phase,
        l.total_score_core AS latest_score,
        p.prev_score,
        l.total_score_core - ISNULL(p.prev_score, l.total_score_core) AS score_change,
        CASE 
            WHEN l.total_score_core > p.prev_score THEN '上升'
            WHEN l.total_score_core < p.prev_score THEN '下降'
            ELSE '平稳'
        END AS trend,
        l.quality_grade,
        l.risk_count,
        l.curr_dif,
        l.curr_dea,
        l.last_golden_date,
        l.days_since_golden
    FROM latest_record l
    LEFT JOIN prev_record p ON l.code = p.code
    WHERE l.signal_phase IN ('即将金叉', '已金叉', '等待金叉')
)
SELECT 
    st.code,
    sb.code_name,
    st.signal_phase,
    st.latest_score,
    st.prev_score,
    st.score_change,
    st.trend,
    st.quality_grade,
    st.risk_count,
    st.last_golden_date,
    st.days_since_golden,
    -- 附加判断：是否为“强烈关注”信号
    CASE 
        WHEN st.signal_phase = '即将金叉' AND st.trend = '上升' AND st.risk_count = 0 
            THEN '★ 重点观察'
        WHEN st.signal_phase = '已金叉' AND st.trend = '上升' AND st.days_since_golden <= 3 AND st.risk_count <= 1 
            THEN '★ 回踩确认'
        ELSE ''
    END AS attention_flag
FROM score_trend st
LEFT JOIN stock_basic sb ON sb.code = st.code
WHERE 1=1
  -- 只保留评分上升或首次出现的股票
  AND (st.trend = '上升' OR st.prev_score IS NULL)
  -- 风险个数不超过1（可根据需要调整）
  AND st.risk_count <= 1
  -- 排除您已经持仓的股票（请在此处手动添加持仓代码）
  -- AND st.code NOT IN ('sz.301189', 'sh.600127')
ORDER BY 
    st.signal_phase ASC,              -- 即将金叉优先
    st.score_change DESC,             -- 评分上升幅度大的优先
    st.latest_score DESC;
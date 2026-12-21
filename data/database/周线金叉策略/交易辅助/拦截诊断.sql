SELECT 
    code, code_name,
    signal_phase,
    total_score_core,
    quality_grade,
    risk_count,
    weekly_golden_strict,
    weekly_golden_loose,
    gain_3d,
    gain_5d,
    dist_20d_high,
    rsi6,
    prev_daily_gain,
    top_div_cooling_penalty,
    CASE WHEN risk_count > 0 THEN '风险计数超标' ELSE '' END AS fail_risk,
    CASE WHEN gain_3d >= 0.08 OR gain_5d >= 0.10 THEN '涨幅超标' ELSE '' END AS fail_gain,
    CASE WHEN dist_20d_high < 0.03 THEN '距高点太近' ELSE '' END AS fail_dist,
    CASE WHEN rsi6 >= 70 THEN 'RSI超买' ELSE '' END AS fail_rsi,
    CASE WHEN prev_daily_gain > 0.04 THEN '单日涨幅超标' ELSE '' END AS fail_daily,
    CASE WHEN top_div_cooling_penalty <= -99999 THEN '顶背离冷却期' ELSE '' END AS fail_cooling
FROM dbo.divergence_signal_history_v2
WHERE analysis_date = '2026-04-24'
  --AND signal_phase IN ('即将金叉', '已金叉')
  and code_name ='华海药业'
  --AND (weekly_golden_strict=1 or weekly_golden_loose=1)
ORDER BY 
    (CASE WHEN weekly_golden_strict=1 THEN 120 WHEN weekly_golden_loose=1 THEN 80 ELSE 0 END) +
    total_score_core * 0.5 +
    (CASE WHEN signal_phase='已金叉' THEN 20 ELSE 10 END) +
    ISNULL(top_div_cooling_penalty, 0) DESC;


SELECT TOP 20
    code, code_name,
    total_score_core,
    weekly_golden_strict,
    weekly_golden_loose,
    signal_phase,
    top_div_cooling_penalty,
    -- 计算与脚本完全一致的排序分
    (CASE WHEN weekly_golden_strict=1 THEN 120 
          WHEN weekly_golden_loose=1 THEN 80 
          ELSE 0 END) 
    + total_score_core * 0.5 
    + (CASE WHEN signal_phase='已金叉' THEN 20 ELSE 10 END) 
    + ISNULL(top_div_cooling_penalty, 0) AS rank_score
FROM dbo.divergence_signal_history_v2
WHERE analysis_date = '2026-04-17'   -- 替换为您的信号日期
  AND signal_phase IN ('即将金叉', '已金叉')
  AND risk_count <= 0
  AND gain_3d IS NOT NULL AND gain_3d < 0.08
  AND gain_5d IS NOT NULL AND gain_5d < 0.10
  AND dist_20d_high IS NOT NULL AND dist_20d_high >= 0.03
  AND rsi6 IS NOT NULL AND rsi6 < 70
  AND prev_daily_gain IS NOT NULL AND prev_daily_gain <= 0.04
  AND (top_div_cooling_penalty IS NULL OR top_div_cooling_penalty > -99999)
ORDER BY rank_score DESC;

DECLARE @code VARCHAR(20) = 'sh.603683';
DECLARE @date DATE = '2026-04-17';  -- 替换为您的信号日期

SELECT 
    code,
    code_name,
    signal_phase,
    risk_count,
    gain_3d,
    gain_5d,
    dist_20d_high,
    rsi6,
    prev_daily_gain,
    top_div_cooling_penalty,
    -- 逐项判断
    CASE WHEN signal_phase IN ('即将金叉', '已金叉') THEN '?' ELSE '?' END AS phase_ok,
    CASE WHEN risk_count <= 0 THEN '?' ELSE '?' END AS risk_ok,
    CASE WHEN gain_3d IS NOT NULL AND gain_3d < 0.08 THEN '?' ELSE '?' END AS gain3d_ok,
    CASE WHEN gain_5d IS NOT NULL AND gain_5d < 0.10 THEN '?' ELSE '?' END AS gain5d_ok,
    CASE WHEN dist_20d_high IS NOT NULL AND dist_20d_high >= 0.03 THEN '?' ELSE '?' END AS dist_ok,
    CASE WHEN rsi6 IS NOT NULL AND rsi6 < 70 THEN '?' ELSE '?' END AS rsi_ok,
    CASE WHEN prev_daily_gain IS NOT NULL AND prev_daily_gain <= 0.04 THEN '?' ELSE '?' END AS daily_ok,
    CASE WHEN top_div_cooling_penalty IS NULL OR top_div_cooling_penalty > -99999 THEN '?' ELSE '?' END AS cooling_ok
FROM dbo.divergence_signal_history_v2
WHERE analysis_date = @date AND code = @code;

SELECT * 
FROM dbo.divergence_signal_history_v2 
WHERE code = 'sh.603683' 
ORDER BY analysis_date DESC;


SELECT COLUMN_NAME, DATA_TYPE, COLLATION_NAME 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'divergence_signal_history_v2' 
  AND COLUMN_NAME IN ('signal_phase', 'quality_grade');

  ALTER TABLE dbo.divergence_signal_history_v2
ALTER COLUMN signal_phase NVARCHAR(20);

ALTER TABLE dbo.divergence_signal_history_v2
ALTER COLUMN quality_grade NVARCHAR(20);
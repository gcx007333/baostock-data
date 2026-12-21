USE BaostockData;
GO

--追踪一只股票从等待到金叉的全过程
SELECT 
    analysis_date,
    dsh.code,
	sb.code_name,
	ssm.sector_name,
    signal_phase,
    total_score_core,
    quality_grade,
    LAG(total_score_core) OVER (PARTITION BY dsh.code, signal_phase ORDER BY analysis_date) AS prev_score,
    total_score_core - LAG(total_score_core) OVER (PARTITION BY dsh.code, signal_phase ORDER BY analysis_date) AS score_change,
	dsh.*
FROM dbo.divergence_signal_history_v2 dsh
LEFT JOIN stock_basic sb ON sb.code = dsh.code
LEFT JOIN stock_sector_mapping ssm ON ssm.code = SUBSTRING(dsh.code, 4, 6) and sector_type = 'industry'
WHERE dsh.code in (
'sz.001215',
'sh.600794',
'sz.000049',
'sz.002755',
'sz.002419',
'sz.301345',
'sh.600521',
'sz.000977'
)
ORDER BY dsh.code, dsh.analysis_date;

--===============================================================================================================
--仓位管理：单只标的初始仓位不超过总资金的10%，共振信号特别强的（A级+严格共振+风险0）可放宽至15%。--
--持有周期：周线金叉的波段通常持续2-6周，除非出现评分连续下降、主力资金持续流出或跌破关键均线，否则不宜频繁操作。
--退出条件：
--日线底背离评分连续3日下降且跌破40分。
--周线MACD出现死叉或DIF下穿DEA。
--主力资金连续5日净流出且融资余额同步下降。
--复盘节点：每两周统计一次共振策略的胜率、平均盈亏比，评估是否需要微调评分权重或过滤条件。
--===============================================================================================================

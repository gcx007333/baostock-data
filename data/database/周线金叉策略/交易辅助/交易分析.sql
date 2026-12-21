USE baostockdata
GO

WITH backtest_trading AS (
    SELECT * FROM backtest_trade_records
    WHERE backtest_id LIKE '%20260521_09%'
),
history AS (
    SELECT * FROM divergence_signal_history_v2 dsh
	--SELECT * FROM weekly_divergence_signal dsh
    WHERE EXISTS (
        SELECT code_name FROM backtest_trading bt
        WHERE bt.code_name = dsh.code_name
    )
),

trade As (
	SELECT
		COALESCE(h.code, bt.code) AS code,
		COALESCE(h.code_name, bt.code_name) AS code_name,
		h.signal_phase,
		h.rise_since_golden_pct AS rise_pct,
		h.total_score_core AS score,
		COALESCE(h.curr_price, bt.trade_price) AS curr_price,
		bt.trade_type,
		bt.sell_reason,
		bt.profit_loss_pct,
		bt.resonance_level,
		h.weekly_golden_strict AS strick,
		h.weekly_golden_loose AS loose,
		h.top_div_days_since AS top_div,
		-- 如果还需要其他字段，请明确列出，避免用 * 产生重复列
		h.analysis_date,
		bt.trade_date,
		h.risk_count,
		h.days_since_golden,
		h.low_date_1st,
		h.low_date_2nd
	FROM history h
	FULL OUTER JOIN backtest_trading bt
		ON bt.code_name = h.code_name
	   AND bt.trade_date = h.analysis_date
)

SELECT  t.*,
		mf.net_inflow_instant AS oneD,
		mf.net_inflow_3d AS threeD,
		mf.net_inflow_5d AS fiveD,
		mf.net_inflow_10d AS tenD
FROM trade t
LEFT JOIN daily_money_flow mf on mf.code =t.code and mf.date =t.analysis_date
ORDER BY
    t.code_name,
    COALESCE(t.analysis_date, t.trade_date);

SELECT
    CASE 
        WHEN resonance_level LIKE '5MA_NONE%' THEN '底背离5日线'
        WHEN resonance_level LIKE '%共振%' THEN '金叉共振'
        ELSE '无共振'
    END AS strategy,
    COUNT(*) AS total_trades,
    SUM(CASE WHEN profit_loss > 0 THEN 1 ELSE 0 END) AS win_count,
    SUM(CASE WHEN profit_loss <= 0 THEN 1 ELSE 0 END) AS loss_count,
    AVG(CASE WHEN profit_loss > 0 THEN profit_loss END) AS avg_win_amount,
    SUM(profit_loss) AS net_profit,           -- 净盈利（总盈利 - 总亏损）
    SUM(CASE WHEN profit_loss > 0 THEN profit_loss ELSE 0 END) AS total_win,
    SUM(CASE WHEN profit_loss < 0 THEN profit_loss ELSE 0 END) AS total_loss
FROM backtest_trade_records
WHERE trade_type = 'SELL'
  AND profit_loss IS NOT NULL
  AND backtest_id LIKE '%20260506%'
GROUP BY 
    CASE 
        WHEN resonance_level LIKE '5MA_NONE%' THEN '底背离5日线'
        WHEN resonance_level LIKE '%共振%' THEN '金叉共振'
        ELSE '无共振'
    END;


		select * from divergence_signal_history_v2 where analysis_date = '2026-03-09'  code like '%sh.600521'order by analysis_date

	select * from kline_weekly where code like '%600521'and date >= '2026-03-02' order by date
	select * from kline_daily where code like '%600521' and date >= '2026-03-02' order by date 
WITH backtest_trading AS (
    SELECT * FROM backtest_trade_records
    WHERE backtest_id LIKE '%20260429_2354%'
),
history AS (
    --SELECT * FROM divergence_signal_history_v2 dsh
	SELECT * FROM weekly_divergence_signal dsh
    WHERE EXISTS (
        SELECT code_name FROM backtest_trading bt
        WHERE bt.code_name = dsh.code_name
    )
)
SELECT
    COALESCE(h.code_name, bt.code_name) AS code_name,
    h.signal_phase,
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
	--h.days_since_golden,
	h.low_date_2nd
FROM history h
FULL OUTER JOIN backtest_trading bt
    ON bt.code_name = h.code_name
   AND bt.trade_date = h.analysis_date
ORDER BY
    COALESCE(h.code_name, bt.code_name),
    COALESCE(h.analysis_date, bt.trade_date);

use BaostockData
go
WITH trade_info AS (
    SELECT 
        trade_id,
        trade_date,
        code,
        -- 标准化代码为 sh.xxxxxx 或 sz.xxxxxx
        CASE 
            WHEN code LIKE '%.XSHG' THEN 'sh.' + LEFT(code, 6)
            WHEN code LIKE '%.XSHE' THEN 'sz.' + LEFT(code, 6)
            ELSE code  -- 若已经是 sh.xxxxxx 格式则保持
        END AS std_code,
        trade_type,
        CASE WHEN trade_type = 'buy' THEN 1 ELSE 0 END AS is_buy
    FROM dbo.backtest_trade_records
    WHERE backtest_id LIKE '%20260521_09%'
),

weekly_returns AS (
    SELECT 
        code,
        date,
        [close],
        -- 计算涨跌幅
        CASE 
            WHEN LAG([close]) OVER (PARTITION BY code ORDER BY date) IS NOT NULL 
                 AND LAG([close]) OVER (PARTITION BY code ORDER BY date) != 0
            THEN ([close] - LAG([close]) OVER (PARTITION BY code ORDER BY date)) 
                 * 100.0 / LAG([close]) OVER (PARTITION BY code ORDER BY date)
            ELSE NULL 
        END AS pct_change
    FROM dbo.kline_weekly
    -- 如果周线表中有无效数据可以过滤，如 WHERE volume > 0
),

recent_weekly AS (
    SELECT 
        t.trade_id,
        w.date,
        w.pct_change,
        ROW_NUMBER() OVER (PARTITION BY t.trade_id ORDER BY w.date DESC) AS rn
    FROM trade_info t
    INNER JOIN weekly_returns w 
        ON t.std_code = w.code   -- 使用标准化后的代码
        AND w.date < t.trade_date
    WHERE t.is_buy = 1
),

pivoted AS (
    SELECT 
        trade_id,
        MAX(CASE WHEN rn = 1 THEN pct_change END) AS week1_return,
        MAX(CASE WHEN rn = 2 THEN pct_change END) AS week2_return,
        MAX(CASE WHEN rn = 3 THEN pct_change END) AS week3_return,
        SUM(pct_change) AS total_3week_return
    FROM recent_weekly
    WHERE rn <= 3
    GROUP BY trade_id
)

SELECT 
    b.trade_date,
	b.code,
	b.code_name,
	b.trade_type,
	b.total_score_core,
	b.profit_loss,
	b.profit_loss_pct,
	p.week1_return,
    p.week2_return,
    p.week3_return,
    p.total_3week_return,
	b.sell_reason,
    b.*
FROM dbo.backtest_trade_records b
LEFT JOIN pivoted p ON b.trade_id = p.trade_id
WHERE b.backtest_id LIKE '%20260521_09%'
ORDER BY b.trade_id;
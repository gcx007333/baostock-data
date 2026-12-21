use BaostockData
go

WITH 
-- 0. 定义周起始边界（以周一为一周开始，可根据需要改为周日）
trade_week_range AS (
    SELECT 
        trade_id,
        trade_date,
        -- 计算交易日期所在周的周一日期
        DATEADD(day, - (DATEPART(weekday, trade_date) + @@DATEFIRST - 2) % 7, trade_date) AS week_start,
        -- 所在周的周日日期
        DATEADD(day, 6 - (DATEPART(weekday, trade_date) + @@DATEFIRST - 2) % 7, trade_date) AS week_end
    FROM dbo.backtest_trade_records
    WHERE backtest_id LIKE '%20260515_113%'
),

-- 1. 交易信息 + 代码标准化
trade_info AS (
    SELECT 
        b.trade_id,
        b.trade_date,
        b.code,
        -- 标准化代码为 sh.xxxxxx 或 sz.xxxxxx
        CASE 
            WHEN b.code LIKE '%.XSHG' THEN 'sh.' + LEFT(b.code, 6)
            WHEN b.code LIKE '%.XSHE' THEN 'sz.' + LEFT(b.code, 6)
            ELSE b.code
        END AS std_code,
        b.trade_type,
        b.code_name,
        b.profit_loss,
        b.profit_loss_pct,
        b.backtest_id,
        -- 其他需要的字段可以继续添加，最终输出用 b.* 会全部列出
        CASE WHEN b.trade_type = 'buy' THEN 1 ELSE 0 END AS is_buy
    FROM dbo.backtest_trade_records b
    WHERE b.backtest_id LIKE '%20260515_113%'
),

-- 4. 计算每个交易所在周的信号总数
weekly_signal_count AS (
    SELECT 
        s.analysis_date,
        COUNT(s.analysis_date) AS weekly_signal_cnt
    FROM weekly_high7_signal s
    GROUP BY s.analysis_date
)

-- 5. 最终结果
SELECT 
    t.trade_date,
    t.std_code,
    t.code_name,
	s.sector_name,
	k.peTTM,
    t.profit_loss,
    t.profit_loss_pct,
    w.week1_return,
    w.week2_return,
    w.week3_return,
    w.total_3week_return,
    wsc.weekly_signal_cnt,
    t.*   -- 包含所有原始字段（注意会重复上述已列字段，可自行调整）
FROM trade_info t
LEFT JOIN weekly_signal_count wsc ON t.trade_date = wsc.analysis_date
LEFT JOIN kline_daily k ON t.trade_date = k.date and k.code = t.std_code
LEFT JOIN stock_sector_mapping s ON s.stock_name = t.code_name and s.sector_type = 'industry'
LEFT JOIN weekly_high7_signal w on w.analysis_date < t.trade_date and w.code =t.std_code
--where week1_return <0 and week2_return<0 and week3_return<0
--where profit_loss > 0
where profit_loss <> 0
ORDER BY t.trade_id;

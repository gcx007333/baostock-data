USE BaoStockData;
GO

INSERT INTO dbo.my_positions (code, code_name, buy_date, cost_price, hold_volume, position_pct, entry_signal_date, remarks)
VALUES 
    ('sh.600519', '贵州茅台', '2026-04-10', 1680.50, 100, 10.00, '2026-04-09', '初始建仓'),
    ('sz.000858', '五粮液', '2026-04-08', 152.30, 500, 10.00, '2026-04-07', '信号买入'),
    -- 继续添加其他持仓...
;



INSERT INTO dbo.my_positions (code, code_name, buy_date, cost_price, hold_volume)
VALUES 
    ('sz.000048', '京基智农', '2026-04-19', 19.19, 1400),
    ('sz.001215', '千味央厨', '2026-02-27', 41.29, 300),
    ('sz.002419', '天虹股份', '2026-04-09', 5.68, 1800),
	('sz.002755', '奥赛康', '2026-04-07', 16.09, 1300),
	('sh.600521', '华海药业', '2026-04-07', 16.88, 700);
	update my_positions set cost_price = '14.86' where code = 'sz.000048'


	select * from top_divergence_snapshot where days_since_top = '20' order by analysis_date desc

	select * from my_positions
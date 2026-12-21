USE BaostockData;
GO
UPDATE [daily_market_snapshot] SET DATE = '2026-03-13' WHERE DATE = '2026-03-14'
UPDATE [daily_money_flow] SET DATE = '2026-03-13' WHERE DATE = '2026-03-14'
-- =====================================================
-- 策略名称：综合防御策略（大盘不好时的首选）
-- =====================================================
-- 核心逻辑：资金流入 + 高股息 + 技术面健康
-- 适用环境：大盘下跌、震荡市、熊市
-- 数据来源：daily_money_flow, dividend_fhps, daily_market_snapshot, kline_daily
-- 
-- 权重分配：
--   - 资金流向（40%）：5日净流入越大越好
--   - 股息率（30%）：高股息提供安全垫
--   - 技术面（30%）：均线多头排列+乖离率小
-- 
-- 仓位建议：30-50%
-- 更新频率：每日收盘后运行
-- =====================================================

DECLARE @analysis_date DATE = '2026-03-13';  -- 当前日期，可修改

WITH 
-- =====================================================
-- 1. 基础股票池：排除垃圾股和风险板块
-- =====================================================
base_stocks AS (
    SELECT 
        [code]
    FROM [daily_market_snapshot]
    WHERE [date] = @analysis_date
      AND [code] NOT LIKE 'sh.688%'  -- 排除科创板（波动大）
      AND [code] NOT LIKE 'sz.300%'  -- 排除创业板（波动大）
      AND [code] NOT LIKE 'sz.399%'  -- 排除指数基金
      AND [name] NOT LIKE '%ST%'     -- 排除ST股（退市风险）
      AND [name] NOT LIKE '%退%'     -- 排除退市股
),

-- =====================================================
-- 2. 股息率因子：从历史分红表取最新数据
-- =====================================================
-- 说明：dividend_fhps 表包含历次分红记录
--       我们只取最新的、已实施的现金分红
-- 单位：dividend_yield 是小数，0.05 = 5%
-- =====================================================
latest_dividend AS (
    SELECT 
        [code],
        [dividend_yield],      -- 股息率（小数）
        [cash_per_share],      -- 每股派息（元）
        [report_date],         -- 报告期
        -- 按报告期倒序排序，最新的排第一
        ROW_NUMBER() OVER (PARTITION BY [code] ORDER BY [report_date] DESC) as rn
    FROM [dividend_fhps]
    WHERE [cash_per_share] > 0  -- 只取有现金分红的
      -- 可根据实际数据调整进度条件，比如只取已实施的
      -- AND [progress] LIKE '%实施%'
),
current_dividend AS (
    SELECT 
        [code],
        [dividend_yield],
        [cash_per_share]
    FROM [latest_dividend]
    WHERE rn = 1  -- 取最新的一条记录
),

-- =====================================================
-- 3. 资金流向因子：5日净流入（权重40%）
-- =====================================================
-- 说明：资金是推动股价的直接动力
--       5日净流入越大，说明主力越看好
-- 评分公式：LOG(净流入+1) * 10，防止个别大额流入导致分数畸高
-- =====================================================
money_flow_factor AS (
    SELECT 
        [code],
        [net_inflow_5d],  -- 5日净流入(万元)
        CASE 
            WHEN [net_inflow_5d] > 0 
            THEN LOG([net_inflow_5d] + 1) * 10  -- 对数转换，平滑分数
            ELSE 0 
        END as [flow_score]  -- 资金得分（满分40左右）
    FROM [daily_money_flow]
    WHERE [date] = @analysis_date
      AND [code] IN (SELECT [code] FROM [base_stocks])
),

-- =====================================================
-- 4. 股息率因子：高股息提供安全垫（权重30%）
-- =====================================================
-- 说明：熊市中高股息股票最抗跌
-- 评分标准：
--   - ≥5%  : 40分（满分）
--   - 3-5% : 30分
--   - 1-3% : 20分
--   - <1%  : 0分
-- =====================================================
dividend_factor AS (
    SELECT 
        cd.[code],
        cd.[dividend_yield],
        cd.[cash_per_share],
        CASE 
            WHEN cd.[dividend_yield] >= 0.05 THEN 40   -- 5%以上：满分
            WHEN cd.[dividend_yield] >= 0.03 THEN 30   -- 3%-5%：高分
            WHEN cd.[dividend_yield] >= 0.01 THEN 20   -- 1%-3%：及格
            ELSE 0                                      -- 低于1%：无分
        END as [dividend_score]  -- 股息得分（满分40）
    FROM [current_dividend] cd
    WHERE cd.[code] IN (SELECT [code] FROM [base_stocks])
),

-- =====================================================
-- 5. 技术面因子：均线状态 + 乖离率（权重30%）
-- =====================================================
-- 说明：技术面健康的股票更容易走出独立行情
-- 评分标准（满分30）：
--   - MA5 > MA10        : +10分（短期强势）
--   - 收盘价 > MA20     : +10分（中期健康）
--   - 收盘价 > MA60     : +5分（长期向上）
--   - 乖离率 < 5%       : +5分（离均线近，不易追高）
--   - 乖离率 5%-10%     : +3分
-- =====================================================

-- 5.1 获取日线技术指标
daily_data AS (
    SELECT 
        [code],
        [close],
        [ma5],
        [ma10],
        [ma20],
        [ma60],
        -- 短期均线是否多头
        CASE WHEN [ma5] > [ma10] THEN 1 ELSE 0 END as [ma5_above_ma10],
        -- 是否在20日线上方（中期趋势健康）
        CASE WHEN [close] > [ma20] THEN 1 ELSE 0 END as [above_ma20],
        -- 是否在60日线上方（长期趋势健康）
        CASE WHEN [close] > [ma60] THEN 1 ELSE 0 END as [above_ma60],
        -- 乖离率：离20日线的距离百分比
        ABS(([close] - [ma20]) / NULLIF([ma20], 0) * 100) as [deviation_ma20]
    FROM [kline_daily]
    WHERE [date] = @analysis_date
      AND [code] IN (SELECT [code] FROM [base_stocks])
),

-- 5.2 计算技术得分
technical_factor AS (
    SELECT 
        [code],
        [above_ma20],  -- 传给外面用于选股理由
        ROUND(
            -- 短期强势 +10
            CASE WHEN [ma5_above_ma10] = 1 THEN 10 ELSE 0 END
            -- 中期健康 +10
            + CASE WHEN [above_ma20] = 1 THEN 10 ELSE 0 END
            -- 长期向上 +5
            + CASE WHEN [above_ma60] = 1 THEN 5 ELSE 0 END
            -- 乖离率小 +5 或 +3
            + CASE 
                WHEN [deviation_ma20] < 5 THEN 5
                WHEN [deviation_ma20] < 10 THEN 3
                ELSE 0
              END,
        2) as [tech_score]  -- 技术得分（满分30）
    FROM [daily_data]
),

-- =====================================================
-- 6. 估值因子：辅助过滤高估值风险股
-- =====================================================
-- 说明：熊市中高PE/PB股票风险最大
-- 过滤标准：
--   - PE > 0 且 < 50（剔除亏损和超高估）
--   - PB > 0 且 < 5（剔除破净和超高估）
-- =====================================================
valuation_filter AS (
    SELECT 
        [code],
        [pe_ttm],
        [pb],
        CASE 
            WHEN [pe_ttm] > 0 AND [pe_ttm] < 50 
             AND [pb] > 0 AND [pb] < 5 
            THEN 1 
            ELSE 0 
        END as [valuation_ok]  -- 1表示估值合理
    FROM [daily_market_snapshot]
    WHERE [date] = @analysis_date
      AND [code] IN (SELECT [code] FROM [base_stocks])
),

-- =====================================================
-- 7. 综合评分：合并所有因子，计算总分
-- =====================================================
-- 权重分配：
--   资金得分 * 0.4 + 股息得分 * 0.3 + 技术得分 * 0.3
-- 满分：40*0.4 + 40*0.3 + 30*0.3 = 16 + 12 + 9 = 37分
-- 所以总分超过30分就是很优秀的标的
-- =====================================================
final_scores AS (
    SELECT 
        b.[code],
        ms.[name],
        ms.[latest_price],
        ms.[volume_ratio],      -- 量比
        ms.[turnover_rate],     -- 换手率
        mf.[net_inflow_5d],     -- 5日净流入
        df.[dividend_yield],    -- 股息率（小数）
        df.[cash_per_share],    -- 每股分红
        -- 各项得分（用ISNULL处理缺失数据）
        ROUND(ISNULL(mf.[flow_score], 0), 2) as [flow_score],
        ROUND(ISNULL(df.[dividend_score], 0), 2) as [dividend_score],
        ROUND(ISNULL(tf.[tech_score], 0), 2) as [tech_score],
        -- 综合总分
        ROUND(
            ISNULL(mf.[flow_score], 0) * 0.4   -- 资金权重40%
            + ISNULL(df.[dividend_score], 0) * 0.3  -- 股息权重30%
            + ISNULL(tf.[tech_score], 0) * 0.3,     -- 技术权重30%
        2) as [total_score],
        
        -- =============================================
        -- 选股理由：根据数据特征生成易读的说明
        -- =============================================
        CASE 
            -- 主力抢筹的高股息股（资金大 + 股息中等以上）
            WHEN ISNULL(mf.[net_inflow_5d], 0) > 5000 
                 AND ISNULL(df.[dividend_yield], 0) >= 0.03 
            THEN '主力抢筹的高股息股'
            
            -- 资金流入的技术强势股（资金大 + 技术分高）
            WHEN ISNULL(mf.[net_inflow_5d], 0) > 3000 
                 AND ISNULL(tf.[tech_score], 0) >= 20 
            THEN '资金流入的技术强势股'
            
            -- 高股息且趋势健康（股息高 + 在20日线上）
            WHEN ISNULL(df.[dividend_yield], 0) >= 0.05 
                 AND ISNULL(tf.[above_ma20], 0) = 1 
            THEN '高股息且趋势健康'
            
            -- 放量资金流入（资金中 + 量比大）
            WHEN ISNULL(mf.[net_inflow_5d], 0) > 2000 
                 AND ISNULL(ms.[volume_ratio], 0) >= 1.5 
            THEN '放量资金流入'
            
            -- 高股息+资金流入（股息中 + 资金中）
            WHEN ISNULL(df.[dividend_yield], 0) >= 0.03 
                 AND ISNULL(mf.[net_inflow_5d], 0) > 1000 
            THEN '高股息+资金流入'
            
            -- 其他符合标准的
            ELSE '综合防御品种'
        END as [reason]
        
    FROM [base_stocks] b
    LEFT JOIN [daily_market_snapshot] ms 
        ON b.[code] = ms.[code] AND ms.[date] = @analysis_date
    LEFT JOIN [money_flow_factor] mf 
        ON b.[code] = mf.[code]
    LEFT JOIN [dividend_factor] df 
        ON b.[code] = df.[code]
    LEFT JOIN [technical_factor] tf 
        ON b.[code] = tf.[code]
    LEFT JOIN [valuation_filter] vf 
        ON b.[code] = vf.[code]
    WHERE 1=1
      -- 估值合理的才考虑（没有估值数据的也放行）
      AND ISNULL(vf.[valuation_ok], 1) = 1
      -- 剔除极度缩量的僵尸股
      AND ISNULL(ms.[volume_ratio], 0) >= 0.3
      -- 至少有一个因子有数据，避免空行
      AND (
          mf.[net_inflow_5d] IS NOT NULL
          OR df.[dividend_yield] IS NOT NULL
          OR tf.[tech_score] IS NOT NULL
      )
)

-- =====================================================
-- 8. 最终输出：取总分前30名
-- =====================================================
-- 字段说明：
--   - net_inflow_5d_亿：转为亿元，更直观
--   - dividend_yield_%：转为百分比显示
--   - cash_per_share：每股分红（元）
-- =====================================================
SELECT 
    [code],
    [name],
    ROUND([latest_price], 2) as [price],
    ROUND([volume_ratio], 2) as [vol_ratio],
    ROUND([turnover_rate], 2) as [turnover_rate],
    -- 资金流入转为亿元
    ROUND(ISNULL([net_inflow_5d], 0) / 10000.0, 2) as [net_inflow_5d_亿],
    -- 股息率转为百分比
    ROUND(ISNULL([dividend_yield], 0) * 100, 2) as [dividend_yield_%],
    -- 每股分红
    ROUND(ISNULL([cash_per_share], 0), 3) as [cash_per_share],
    -- 各项得分
    [flow_score],
    [dividend_score],
    [tech_score],
    [total_score],
    [reason],
	CASE 
	    WHEN exists(select * from [final_scores] where fc.code in('sz.002725',
		'sz.000915',
		'sh.601012',
		'sh.600011',
		'sz.002294',
		'sh.603610',
		'sz.301389',
		'sh.601816',
		'sh.600057',
		'sz.301292'))
		THEN 1
	END  AS [recomment]
FROM [final_scores] fc
WHERE [total_score] >= 30  -- 只显示30分以上的优质标的
ORDER BY 
    [total_score] DESC,        -- 总分高的优先
    [net_inflow_5d] DESC;      -- 资金流入多的优先
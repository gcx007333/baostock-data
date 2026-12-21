-- =====================================================
-- 底背离核心因子存储过程 V2（精简版）
-- 名称：usp_Divergence_Core_Update_V2
-- 输出表：dbo.divergence_core_snapshot
-- 仅计算底背离结构相关因子，全局因子移至主存储过程
-- =====================================================
USE BaoStockData;
GO

CREATE OR ALTER PROCEDURE usp_Divergence_Core_Update_V2
    @analysis_date DATE
AS
BEGIN
    SET NOCOUNT ON;

    -- 确保输出表存在（精简版字段）
    IF OBJECT_ID('dbo.divergence_core_snapshot', 'U') IS NULL
    BEGIN
        CREATE TABLE dbo.divergence_core_snapshot (
            analysis_date DATE NOT NULL,
            code NVARCHAR(20) NOT NULL,
            code_name NVARCHAR(50) NULL,
            curr_price DECIMAL(10,3) NULL,
            signal_phase NVARCHAR(20) NULL,                 -- '已金叉', '即将金叉', '等待金叉'
            divergence_structure_score INT NULL,            -- 底背离结构得分（0-30）
            risk_count INT NULL,                            -- 风险个数（0-5）
            last_golden_date DATE NULL,                     -- 最近一次日线金叉日期
            days_since_golden INT NULL,                     -- 距离最近金叉天数
            PRIMARY KEY (analysis_date, code)
        );
        CREATE INDEX IX_div_core_date ON dbo.divergence_core_snapshot(analysis_date);
    END

    DELETE FROM dbo.divergence_core_snapshot WHERE analysis_date = @analysis_date;

    -- =====================================================
    -- CTE 1: daily_macd（计算日线MACD及辅助指标）
    -- =====================================================
    WITH 
    daily_macd AS (
        SELECT 
            code,
            date,
            [close],
            [open],
            high,
            low,
            volume,
            dif,
            dea,
            macd,
            ma20,
            ma60,
            CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull,
            LAG(CASE WHEN dif > dea THEN 1 ELSE 0 END, 1) OVER (PARTITION BY code ORDER BY date) AS prev_is_bull,
            LAG(dif, 1) OVER (PARTITION BY code ORDER BY date) AS prev_dif,
            LAG(dif, 2) OVER (PARTITION BY code ORDER BY date) AS prev_dif_2,
            LAG(volume, 5) OVER (PARTITION BY code ORDER BY date) AS volume_5d_ago
        FROM kline_daily
        WHERE dif IS NOT NULL AND dea IS NOT NULL
    ),
    
    -- CTE 2: cross_points（标记死叉和金叉点）
    cross_points AS (
        SELECT 
            code,
            date,
            [close],
            [open],
            high,
            low,
            volume,
            volume_5d_ago,
            dif,
            dea,
            macd,
            ma20,
            ma60,
            prev_dif,
            prev_dif_2,
            CASE WHEN prev_is_bull = 1 AND is_bull = 0 THEN 1 ELSE 0 END AS is_death_cross,
            CASE WHEN prev_is_bull = 0 AND is_bull = 1 THEN 1 ELSE 0 END AS is_golden_cross
        FROM daily_macd
    ),
    
    -- CTE 3: death_crosses（提取所有死叉点）
    death_crosses AS (
        SELECT 
            code,
            date AS death_date,
            [close] AS death_close,
            dif AS death_dif,
            ROW_NUMBER() OVER (PARTITION BY code ORDER BY date) AS death_seq
        FROM cross_points
        WHERE is_death_cross = 1
    ),
    
    -- CTE 4: death_pairs（配对相邻死叉，计算区间）
    death_pairs AS (
        SELECT 
            a.code,
            a.death_date AS current_death_date,
            a.death_close AS current_death_close,
            a.death_dif AS current_death_dif,
            a.death_seq AS current_seq,
            b.death_date AS next_death_date,
            b.death_close AS next_death_close,
            b.death_dif AS next_death_dif,
            b.death_seq AS next_seq,
            DATEDIFF(day, a.death_date, ISNULL(b.death_date, GETDATE())) AS band_days
        FROM death_crosses a
        LEFT JOIN death_crosses b ON a.code = b.code AND a.death_seq = b.death_seq - 1
    ),
    
    -- CTE 5: band_low_info（找出每个死叉区间内的最低收盘价）
    band_low_info AS (
        SELECT 
            p.code,
            p.current_death_date,
            p.next_death_date,
            k.date AS low_date,
            k.[close] AS band_low_close,
            k.dif AS band_low_dif,
            ROW_NUMBER() OVER (PARTITION BY p.code, p.current_death_date ORDER BY k.[close] ASC, k.date DESC) AS rn
        FROM death_pairs p
        INNER JOIN kline_daily k 
            ON k.code = p.code
            AND k.date >= p.current_death_date
            AND (p.next_death_date IS NULL OR k.date < p.next_death_date)
    ),
    
    -- CTE 6: band_lows（每个区间的最低点）
    band_lows AS (
        SELECT 
            code,
            current_death_date,
            low_date,
            band_low_close,
            band_low_dif
        FROM band_low_info
        WHERE rn = 1
    ),
    
    -- CTE 7: latest_two_bands（最近两个死叉区间）
    latest_two_bands AS (
        SELECT 
            code,
            current_death_date,
            low_date,
            band_low_close,
            band_low_dif,
            ROW_NUMBER() OVER (PARTITION BY code ORDER BY current_death_date DESC) AS band_rank
        FROM band_lows
    ),
    
    latest_band AS (
        SELECT * FROM latest_two_bands WHERE band_rank = 1
    ),
    
    prev_band AS (
        SELECT * FROM latest_two_bands WHERE band_rank = 2
    ),
    
    -- CTE 8: divergence_candidates（识别底背离候选）
    divergence_candidates AS (
        SELECT 
            l.code,
            l.current_death_date AS latest_death_date,
            l.low_date AS second_low_date,
            l.band_low_close AS latest_low_close,
            l.band_low_dif AS latest_low_dif,
            p.current_death_date AS prev_death_date,
            p.low_date AS first_low_date,
            p.band_low_close AS prev_low_close,
            p.band_low_dif AS prev_low_dif,
            DATEDIFF(day, p.current_death_date, l.current_death_date) AS death_interval_days,
            ROUND(l.band_low_dif - p.band_low_dif, 4) AS dif_rise_amount,
            CASE 
                WHEN p.band_low_dif < 0 THEN ROUND((l.band_low_dif - p.band_low_dif) / ABS(p.band_low_dif) * 100, 2)
                ELSE 0 
            END AS dif_rise_pct
        FROM latest_band l
        INNER JOIN prev_band p ON l.code = p.code
        WHERE l.band_low_close < p.band_low_close      -- 价格新低
          AND l.band_low_dif > p.band_low_dif          -- DIF未新低（背离）
    ),
    
    -- CTE 9: latest_daily（当日最新数据）
    latest_daily AS (
        SELECT 
            cp.code,
            cp.date AS curr_date,
            cp.[close] AS curr_close,
            cp.[open] AS curr_open,
            cp.high AS curr_high,
            cp.low AS curr_low,
            cp.volume AS curr_volume,
            cp.volume_5d_ago,
            cp.dif AS curr_dif,
            cp.dea AS curr_dea,
            cp.macd AS curr_macd,
            cp.prev_dif,
            cp.prev_dif_2,
            cp.ma20,
            cp.ma60,
            CASE WHEN cp.dif > cp.dea THEN 1 ELSE 0 END AS is_golden_now,
            CASE 
                WHEN cp.volume_5d_ago IS NOT NULL AND cp.volume_5d_ago > 0 
                THEN ROUND(cp.volume * 1.0 / cp.volume_5d_ago, 2)
                ELSE 1.0
            END AS volume_ratio,
            CASE WHEN cp.[close] > cp.[open] THEN 1 ELSE 0 END AS is_positive_line,
            CASE 
                WHEN cp.high > cp.low 
                THEN ROUND((cp.[close] - cp.low) * 1.0 / (cp.high - cp.low), 2)
                ELSE 0.5
            END AS lower_shadow_ratio
        FROM cross_points cp
        WHERE cp.date = @analysis_date
    ),
    
    -- CTE 10: latest_golden_cross（最近一次金叉日期）
    latest_golden_cross AS (
        SELECT 
            code,
            MAX(date) AS last_golden_date
        FROM cross_points
        WHERE is_golden_cross = 1 AND date <= @analysis_date
        GROUP BY code
    ),
    
    -- CTE 11: money_flow（资金流向）
    money_flow AS (
        SELECT 
            code,
            net_inflow_5d
        FROM daily_money_flow
        WHERE date = @analysis_date
    ),
    
    -- CTE 12: stock_info（股票名称）
    stock_info AS (
        SELECT 
            sb.code AS code_with_prefix,
            sb.code_name
        FROM stock_basic sb
    )

    -- =====================================================
    -- 最终插入
    -- =====================================================
    INSERT INTO dbo.divergence_core_snapshot (
        analysis_date, code, code_name, curr_price, signal_phase,
        divergence_structure_score, risk_count, last_golden_date, days_since_golden
    )
    SELECT 
        @analysis_date,
        d.code,
        si.code_name,
        ROUND(ld.curr_close, 2),
        CASE 
            WHEN ld.is_golden_now = 1 THEN '已金叉'
            WHEN ld.curr_dif > ld.curr_dea * 0.95 AND ld.curr_dif > ld.prev_dif THEN '即将金叉'
            ELSE '等待金叉'
        END,
        -- 底背离结构得分
        (CASE WHEN d.death_interval_days >= 40 THEN 10 WHEN d.death_interval_days >= 25 THEN 8 WHEN d.death_interval_days >= 15 THEN 6 WHEN d.death_interval_days >= 8 THEN 3 ELSE 1 END
         + CASE WHEN d.dif_rise_pct >= 50 THEN 10 WHEN d.dif_rise_pct >= 30 THEN 8 WHEN d.dif_rise_pct >= 15 THEN 6 WHEN d.dif_rise_pct >= 5 THEN 4 ELSE 2 END
         + CASE WHEN ld.curr_dif > ld.prev_dif AND ld.prev_dif > ld.prev_dif_2 THEN 10 WHEN ld.curr_dif > ld.prev_dif THEN 5 ELSE 0 END),
        -- 风险个数
        (CASE WHEN ld.curr_dif < -0.50 THEN 1 ELSE 0 END 
         + CASE WHEN ld.curr_close < ld.ma60 THEN 1 ELSE 0 END 
         + CASE WHEN ld.is_golden_now = 0 AND ld.curr_dif < ld.curr_dea THEN 1 ELSE 0 END 
         + CASE WHEN ld.volume_ratio < 0.5 AND ld.is_positive_line = 0 THEN 1 ELSE 0 END 
         + CASE WHEN ISNULL(mf.net_inflow_5d, 0) < -20000000 THEN 1 ELSE 0 END),
        lg.last_golden_date,
        DATEDIFF(day, lg.last_golden_date, @analysis_date)
    FROM divergence_candidates d
    INNER JOIN latest_daily ld ON d.code = ld.code
    LEFT JOIN latest_golden_cross lg ON d.code = lg.code
    LEFT JOIN money_flow mf ON d.code = mf.code
    LEFT JOIN stock_info si ON si.code_with_prefix = d.code
    WHERE (si.code_name IS NULL OR si.code_name NOT LIKE '%ST%')
      AND d.code NOT LIKE 'sh.688%' AND d.code NOT LIKE 'sz.300%' AND d.code NOT LIKE 'sz.399%';

END
GO
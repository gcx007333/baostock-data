-- =====================================================
-- 第一步：修改表结构，增加关键日期字段
-- =====================================================
USE BaoStockData;
GO

-- 检查并添加新字段
IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.top_divergence_snapshot') AND name = 'latest_golden_date')
    ALTER TABLE dbo.top_divergence_snapshot ADD latest_golden_date DATE NULL;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.top_divergence_snapshot') AND name = 'prev_golden_date')
    ALTER TABLE dbo.top_divergence_snapshot ADD prev_golden_date DATE NULL;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.top_divergence_snapshot') AND name = 'second_high_date')
    ALTER TABLE dbo.top_divergence_snapshot ADD second_high_date DATE NULL;

IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.top_divergence_snapshot') AND name = 'first_high_date')
    ALTER TABLE dbo.top_divergence_snapshot ADD first_high_date DATE NULL;
GO

-- =====================================================
-- 第二步：创建存储过程 V6（含关键日期字段）
-- =====================================================
CREATE OR ALTER PROCEDURE usp_TopDivergence_Update_V6
    @analysis_date DATE
AS
BEGIN
    SET NOCOUNT ON;

    DELETE FROM dbo.top_divergence_snapshot WHERE analysis_date = @analysis_date;

    WITH 
    daily_macd AS (
        SELECT 
            code, date, [close], [open], high, low, volume,
            dif, dea, macd,
            CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull,
            LAG(CASE WHEN dif > dea THEN 1 ELSE 0 END, 1) OVER (PARTITION BY code ORDER BY date) AS prev_is_bull
        FROM kline_daily
        WHERE dif IS NOT NULL AND dea IS NOT NULL
          AND date <= @analysis_date
    ),
    cross_points AS (
        SELECT 
            code, date, [close], high, dif, dea,
            CASE WHEN prev_is_bull = 1 AND is_bull = 0 THEN 1 ELSE 0 END AS is_death_cross,
            CASE WHEN prev_is_bull = 0 AND is_bull = 1 THEN 1 ELSE 0 END AS is_golden_cross
        FROM daily_macd
    ),
    golden_crosses AS (
        SELECT 
            code, date AS golden_date,
            ROW_NUMBER() OVER (PARTITION BY code ORDER BY date) AS golden_seq
        FROM cross_points
        WHERE is_golden_cross = 1
    ),
    golden_pairs AS (
        SELECT 
            a.code,
            a.golden_date AS current_golden_date,
            a.golden_seq AS current_seq,
            b.golden_date AS next_golden_date
        FROM golden_crosses a
        LEFT JOIN golden_crosses b ON a.code = b.code AND a.golden_seq = b.golden_seq - 1
    ),
    band_high_info AS (
        SELECT 
            p.code,
            p.current_golden_date,
            p.next_golden_date,
            k.date AS high_date,
            k.high AS band_high_price,
            k.dif AS band_high_dif,
            ROW_NUMBER() OVER (PARTITION BY p.code, p.current_golden_date ORDER BY k.high DESC, k.date DESC) AS rn
        FROM golden_pairs p
        INNER JOIN kline_daily k ON k.code = p.code
        WHERE k.date >= p.current_golden_date
          AND (p.next_golden_date IS NULL OR k.date < p.next_golden_date)
          AND k.date <= @analysis_date
    ),
    band_highs AS (
        SELECT code, current_golden_date, high_date, band_high_price, band_high_dif
        FROM band_high_info WHERE rn = 1
    ),
    recent_bands AS (
        SELECT 
            code, current_golden_date, high_date, band_high_price, band_high_dif,
            ROW_NUMBER() OVER (PARTITION BY code ORDER BY current_golden_date DESC) AS band_rank
        FROM band_highs
    ),
    top_candidates AS (
        SELECT 
            r1.code,
            r1.current_golden_date AS latest_golden_date,
            r1.high_date AS second_high_date,
            r1.band_high_price AS latest_high_price,
            r1.band_high_dif AS latest_high_dif,
            r2.current_golden_date AS prev_golden_date,
            r2.high_date AS first_high_date,
            r2.band_high_price AS prev_high_price,
            r2.band_high_dif AS prev_high_dif,
            DATEDIFF(day, r2.current_golden_date, r1.current_golden_date) AS golden_interval_days,
            ROUND(r1.band_high_price - r2.band_high_price, 2) AS price_rise,
            CASE WHEN r2.band_high_price > 0 
                 THEN ROUND((r1.band_high_price - r2.band_high_price) / r2.band_high_price * 100, 2)
                 ELSE 0 END AS price_rise_pct,
            ROW_NUMBER() OVER (PARTITION BY r1.code ORDER BY r2.band_rank) AS comp_rank
        FROM recent_bands r1
        INNER JOIN recent_bands r2 ON r1.code = r2.code
        WHERE r1.band_rank = 1
          AND r2.band_rank IN (2, 3)
          AND r1.band_high_price > r2.band_high_price
          AND r1.band_high_dif < r2.band_high_dif
    ),
    top_divergence_candidates AS (
        SELECT * FROM top_candidates WHERE comp_rank = 1
    ),
    latest_daily AS (
        SELECT 
            cp.code,
            cp.date AS curr_date,
            cp.[close] AS curr_close,
            cp.dif AS curr_dif,
            cp.dea AS curr_dea,
            LAG(cp.dif, 1) OVER (PARTITION BY cp.code ORDER BY cp.date) AS prev_dif,
            LAG(cp.dif, 2) OVER (PARTITION BY cp.code ORDER BY cp.date) AS prev_dif_2
        FROM cross_points cp
        WHERE cp.date = @analysis_date
    ),
    stock_info AS (
        SELECT code AS code_with_prefix, code_name FROM stock_basic
    )
    INSERT INTO dbo.top_divergence_snapshot (
        analysis_date, code, code_name, curr_price,
        has_top_divergence, top_divergence_score, days_since_top, is_new_top_divergence,
        latest_golden_date, prev_golden_date, second_high_date, first_high_date
    )
    SELECT 
        @analysis_date,
        td.code,
        si.code_name,
        ld.curr_close,
        1 AS has_top_divergence,
        (CASE 
            WHEN td.golden_interval_days >= 40 THEN 10 
            WHEN td.golden_interval_days >= 25 THEN 8 
            WHEN td.golden_interval_days >= 15 THEN 6 
            WHEN td.golden_interval_days >= 8 THEN 3 
            ELSE 1 
         END
         + CASE 
            WHEN td.price_rise_pct >= 50 THEN 10 
            WHEN td.price_rise_pct >= 30 THEN 8 
            WHEN td.price_rise_pct >= 15 THEN 6 
            WHEN td.price_rise_pct >= 5 THEN 4 
            ELSE 2 
         END
         + CASE 
            WHEN ld.curr_dif < ld.prev_dif AND ld.prev_dif < ld.prev_dif_2 THEN 10 
            WHEN ld.curr_dif < ld.prev_dif THEN 5 
            ELSE 0 
         END) AS top_divergence_score,
        DATEDIFF(day, td.second_high_date, @analysis_date) AS days_since_top,
        CASE WHEN td.second_high_date = @analysis_date THEN 1 ELSE 0 END AS is_new_top_divergence,
        td.latest_golden_date,
        td.prev_golden_date,
        td.second_high_date,
        td.first_high_date
    FROM top_divergence_candidates td
    INNER JOIN latest_daily ld ON td.code = ld.code
    LEFT JOIN stock_info si ON si.code_with_prefix = td.code
    WHERE td.code NOT LIKE 'sh.688%' 
      AND td.code NOT LIKE 'sz.300%' 
      AND td.code NOT LIKE 'sz.399%';

END
GO
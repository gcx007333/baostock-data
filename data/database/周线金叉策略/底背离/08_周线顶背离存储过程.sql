-- =====================================================
-- 周线顶背离核心因子存储过程 V4（复用日线逻辑）
-- 名称：usp_TopDivergence_Weekly_Update_V4
-- 改动：完全复用日线顶背离逻辑，仅将表替换为周线表
-- =====================================================
USE BaoStockData;
GO

CREATE OR ALTER PROCEDURE usp_TopDivergence_Weekly_Update_V2
    @analysis_date DATE
AS
BEGIN
    SET NOCOUNT ON;

    -- 确保输出表存在
    IF OBJECT_ID('dbo.top_divergence_weekly_snapshot', 'U') IS NULL
    BEGIN
        CREATE TABLE dbo.top_divergence_weekly_snapshot (
            analysis_date DATE NOT NULL,
            code NVARCHAR(20) NOT NULL,
            code_name NVARCHAR(50) NULL,
            curr_price DECIMAL(10,3) NULL,
            has_top_divergence BIT DEFAULT 0,
            top_divergence_score INT DEFAULT 0,
            days_since_top INT NULL,
            PRIMARY KEY (analysis_date, code)
        );
        CREATE INDEX IX_top_div_weekly_date ON dbo.top_divergence_weekly_snapshot(analysis_date);
    END

    DELETE FROM dbo.top_divergence_weekly_snapshot WHERE analysis_date = @analysis_date;

    WITH 
    weekly_macd AS (
        SELECT 
            code, date, [close], [open], high, low, volume,
            dif, dea, macd,
            CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull,
            LAG(CASE WHEN dif > dea THEN 1 ELSE 0 END, 1) OVER (PARTITION BY code ORDER BY date) AS prev_is_bull
        FROM kline_weekly
        WHERE dif IS NOT NULL AND dea IS NOT NULL
    ),
    cross_points AS (
        SELECT 
            code, date, [close], high, dif, dea,
            CASE WHEN prev_is_bull = 1 AND is_bull = 0 THEN 1 ELSE 0 END AS is_death_cross,
            CASE WHEN prev_is_bull = 0 AND is_bull = 1 THEN 1 ELSE 0 END AS is_golden_cross
        FROM weekly_macd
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
        INNER JOIN kline_weekly k ON k.code = p.code
            AND k.date >= p.current_golden_date
            AND (p.next_golden_date IS NULL OR k.date < p.next_golden_date)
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
            DATEDIFF(week, r2.current_golden_date, r1.current_golden_date) AS golden_interval_weeks,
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
    latest_week AS (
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
    INSERT INTO dbo.top_divergence_weekly_snapshot (
        analysis_date, code, code_name, curr_price,
        has_top_divergence, top_divergence_score, days_since_top
    )
    SELECT 
        @analysis_date,
        td.code,
        si.code_name,
        lw.curr_close,
        1 AS has_top_divergence,
        (CASE 
            WHEN td.golden_interval_weeks >= 8 THEN 10 
            WHEN td.golden_interval_weeks >= 5 THEN 8 
            WHEN td.golden_interval_weeks >= 3 THEN 6 
            WHEN td.golden_interval_weeks >= 2 THEN 3 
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
            WHEN lw.curr_dif < lw.prev_dif AND lw.prev_dif < lw.prev_dif_2 THEN 10 
            WHEN lw.curr_dif < lw.prev_dif THEN 5 
            ELSE 0 
         END) AS top_divergence_score,
        DATEDIFF(day, td.second_high_date, @analysis_date) AS days_since_top
    FROM top_divergence_candidates td
    INNER JOIN latest_week lw ON td.code = lw.code
    LEFT JOIN stock_info si ON si.code_with_prefix = td.code
    WHERE td.code NOT LIKE 'sh.688%' 
      AND td.code NOT LIKE 'sz.300%' 
      AND td.code NOT LIKE 'sz.399%';

END
GO
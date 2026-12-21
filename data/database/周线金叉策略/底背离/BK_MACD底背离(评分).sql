-- =====================================================
-- 存储过程：usp_Divergence_Signal_Update_V2
-- 功能：底背离选股 + 质量评分 + 多阶段信号输出 + 历史追踪
-- 参数：
--   @analysis_date DATE  - 分析日期
--   @signal_filter VARCHAR(20) = 'GOLDEN'  - 信号过滤
--         'ALL'    : 输出所有底背离股票（等待金叉、即将金叉、已金叉）
--         'NEAR'   : 输出已金叉 + 即将金叉
--         'GOLDEN' : 仅输出已金叉（默认）
-- =====================================================

CREATE PROCEDURE usp_Divergence_Signal_Update_V2
    @analysis_date DATE,
    @signal_filter VARCHAR(20) = 'GOLDEN'
AS
BEGIN
    SET NOCOUNT ON;

    -- =====================================================
    -- 第一部分：底背离质量评分（结果存入临时表）
    -- =====================================================
    DROP TABLE IF EXISTS #today_divergence;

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
            LAG(dif, 2) OVER (PARTITION BY code ORDER BY date) AS prev_dif_2,   -- 用于判断DIF拐头
            LAG(volume, 5) OVER (PARTITION BY code ORDER BY date) AS volume_5d_ago
        FROM kline_daily
        WHERE dif IS NOT NULL AND dea IS NOT NULL
    ),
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
    band_low_info AS (
        SELECT 
            p.code,
            p.current_death_date,
            p.next_death_date,
            k.date AS low_date,
            k.[close] AS band_low_close,
            k.dif AS band_low_dif,
            ROW_NUMBER() OVER (
                PARTITION BY p.code, p.current_death_date 
                ORDER BY k.[close] ASC, k.date DESC
            ) AS rn
        FROM death_pairs p
        INNER JOIN kline_daily k 
            ON k.code = p.code
            AND k.date >= p.current_death_date
            AND (p.next_death_date IS NULL OR k.date < p.next_death_date)
    ),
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
        WHERE l.band_low_close < p.band_low_close
          AND l.band_low_dif > p.band_low_dif
    ),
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
    latest_golden_cross AS (
        SELECT 
            code,
            MAX(date) AS last_golden_date
        FROM cross_points
        WHERE is_golden_cross = 1 AND date <= @analysis_date
        GROUP BY code
    ),
    golden_close AS (
        SELECT 
            cp.code,
            cp.[close] AS golden_close
        FROM cross_points cp
        INNER JOIN latest_golden_cross lg ON cp.code = lg.code AND cp.date = lg.last_golden_date
    ),
    money_flow AS (
        SELECT 
            code,
            net_inflow_5d
        FROM daily_money_flow
        WHERE date = @analysis_date
    ),
    stock_info AS (
        SELECT 
            sb.code AS code_with_prefix,
            sb.code_name,
            ssm.sector_name
        FROM stock_basic sb
        LEFT JOIN stock_sector_mapping ssm 
            ON ssm.code = SUBSTRING(sb.code, 4, 6)
            AND ssm.sector_type = 'industry'
    )
    SELECT 
        d.code,
        si.code_name,
        si.sector_name,
        d.latest_death_date AS death_date_2nd,
        d.second_low_date AS low_date_2nd,
        ROUND(d.latest_low_close, 2) AS low_price_2nd,
        ROUND(d.latest_low_dif, 4) AS low_dif_2nd,
        d.prev_death_date AS death_date_1st,
        d.first_low_date AS low_date_1st,
        ROUND(d.prev_low_close, 2) AS low_price_1st,
        ROUND(d.prev_low_dif, 4) AS low_dif_1st,
        d.death_interval_days AS band_interval_days,
        d.dif_rise_amount AS dif_rise,
        d.dif_rise_pct AS dif_rise_pct,
        ld.curr_date,
        ROUND(ld.curr_close, 2) AS curr_price,
        ROUND(ld.curr_dif, 4) AS curr_dif,
        ROUND(ld.curr_dea, 4) AS curr_dea,
        ROUND(ld.curr_macd, 4) AS curr_macd,
        ld.is_golden_now,
        lg.last_golden_date,
        DATEDIFF(day, lg.last_golden_date, @analysis_date) AS days_since_golden,
        ROUND((ld.curr_close - gc.golden_close) / NULLIF(gc.golden_close, 0) * 100, 2) AS rise_since_golden_pct,
        ld.volume_ratio,
        ld.is_positive_line,
        ld.lower_shadow_ratio,
        ROUND(ld.ma20, 2) AS ma20,
        ROUND(ld.ma60, 2) AS ma60,
        CASE 
            WHEN ld.curr_close > ld.ma20 AND ld.ma20 > ld.ma60 THEN '多头排列'
            WHEN ld.curr_close > ld.ma20 THEN '站上MA20'
            WHEN ld.curr_close > ld.ma60 THEN '站上MA60'
            ELSE '均线下方'
        END AS ma_position,
        ROUND(ISNULL(mf.net_inflow_5d, 0) / 10000.0, 2) AS net_inflow_5d_wan,
        
        -- ========== 信号阶段（新增） ==========
        CASE 
            WHEN ld.is_golden_now = 1 THEN '已金叉'
            WHEN ld.curr_dif > ld.curr_dea * 0.95 AND ld.curr_dif > ld.prev_dif THEN '即将金叉'
            ELSE '等待金叉'
        END AS signal_phase,
        
        -- ========== 质量评分 ==========
        CASE 
            WHEN ld.curr_dif >= 0 THEN 15
            WHEN ld.curr_dif >= -0.15 THEN 12
            WHEN ld.curr_dif >= -0.30 THEN 9
            WHEN ld.curr_dif >= -0.50 THEN 5
            ELSE 0
        END AS score_dif_position,
        CASE 
            WHEN ld.is_golden_now = 1 AND (ld.curr_dif - ld.prev_dif) > 0.05 THEN 10
            WHEN ld.is_golden_now = 1 AND (ld.curr_dif - ld.prev_dif) > 0.02 THEN 7
            WHEN ld.is_golden_now = 1 AND (ld.curr_dif - ld.prev_dif) > 0 THEN 4
            WHEN ld.is_golden_now = 0 THEN 5
            ELSE 0
        END AS score_golden_strength,
        CASE 
            WHEN ld.is_golden_now = 1 AND ld.volume_ratio > 1.5 AND ld.is_positive_line = 1 THEN 10
            WHEN ld.is_golden_now = 1 AND ld.volume_ratio > 1.2 THEN 7
            WHEN ld.volume_ratio > 0.8 AND ld.lower_shadow_ratio > 0.5 THEN 6
            WHEN ld.volume_ratio < 0.6 AND ld.is_positive_line = 1 THEN 5
            ELSE 2
        END AS score_volume,
        CASE 
            WHEN d.death_interval_days >= 40 THEN 10
            WHEN d.death_interval_days >= 25 THEN 8
            WHEN d.death_interval_days >= 15 THEN 6
            WHEN d.death_interval_days >= 8 THEN 3
            ELSE 1
        END AS score_band_interval,
        CASE 
            WHEN ld.curr_close > ld.ma20 AND ld.ma20 > ld.ma60 THEN 5
            WHEN ld.curr_close > ld.ma20 THEN 4
            WHEN ld.curr_close > ld.ma60 THEN 2
            ELSE 0
        END AS score_ma_position,
        CASE 
            WHEN d.dif_rise_pct >= 50 THEN 10
            WHEN d.dif_rise_pct >= 30 THEN 8
            WHEN d.dif_rise_pct >= 15 THEN 6
            WHEN d.dif_rise_pct >= 5 THEN 4
            ELSE 2
        END AS score_divergence_amplitude,
        CASE 
            WHEN ISNULL(mf.net_inflow_5d, 0) > 50000000 THEN 10
            WHEN ISNULL(mf.net_inflow_5d, 0) > 20000000 THEN 7
            WHEN ISNULL(mf.net_inflow_5d, 0) > 0 THEN 4
            WHEN ISNULL(mf.net_inflow_5d, 0) > -10000000 THEN 2
            ELSE 0
        END AS score_money_flow,
        -- 新增：DIF拐头因子
        CASE 
            WHEN ld.curr_dif > ld.prev_dif AND ld.prev_dif > ld.prev_dif_2 THEN 10
            WHEN ld.curr_dif > ld.prev_dif THEN 5
            ELSE 0
        END AS score_dif_turning,
        
        -- 核心总分（含拐头因子，满分80）
        (CASE WHEN ld.curr_dif >= 0 THEN 15 WHEN ld.curr_dif >= -0.15 THEN 12 WHEN ld.curr_dif >= -0.30 THEN 9 WHEN ld.curr_dif >= -0.50 THEN 5 ELSE 0 END
         + CASE WHEN ld.is_golden_now = 1 AND (ld.curr_dif - ld.prev_dif) > 0.05 THEN 10 WHEN ld.is_golden_now = 1 AND (ld.curr_dif - ld.prev_dif) > 0.02 THEN 7 WHEN ld.is_golden_now = 1 AND (ld.curr_dif - ld.prev_dif) > 0 THEN 4 WHEN ld.is_golden_now = 0 THEN 5 ELSE 0 END
         + CASE WHEN ld.is_golden_now = 1 AND ld.volume_ratio > 1.5 AND ld.is_positive_line = 1 THEN 10 WHEN ld.is_golden_now = 1 AND ld.volume_ratio > 1.2 THEN 7 WHEN ld.volume_ratio > 0.8 AND ld.lower_shadow_ratio > 0.5 THEN 6 WHEN ld.volume_ratio < 0.6 AND ld.is_positive_line = 1 THEN 5 ELSE 2 END
         + CASE WHEN d.death_interval_days >= 40 THEN 10 WHEN d.death_interval_days >= 25 THEN 8 WHEN d.death_interval_days >= 15 THEN 6 WHEN d.death_interval_days >= 8 THEN 3 ELSE 1 END
         + CASE WHEN ld.curr_close > ld.ma20 AND ld.ma20 > ld.ma60 THEN 5 WHEN ld.curr_close > ld.ma20 THEN 4 WHEN ld.curr_close > ld.ma60 THEN 2 ELSE 0 END
         + CASE WHEN d.dif_rise_pct >= 50 THEN 10 WHEN d.dif_rise_pct >= 30 THEN 8 WHEN d.dif_rise_pct >= 15 THEN 6 WHEN d.dif_rise_pct >= 5 THEN 4 ELSE 2 END
         + CASE WHEN ld.curr_dif > ld.prev_dif AND ld.prev_dif > ld.prev_dif_2 THEN 10 WHEN ld.curr_dif > ld.prev_dif THEN 5 ELSE 0 END) AS total_score_core,
         
        -- 风险列
        CASE WHEN ld.curr_dif < -0.50 THEN '是' ELSE '' END AS risk_dif_deep,
        CASE WHEN ld.curr_close < ld.ma60 THEN '是' ELSE '' END AS risk_below_ma60,
        CASE WHEN ld.is_golden_now = 0 AND ld.curr_dif < ld.curr_dea THEN '是' ELSE '' END AS risk_no_golden,
        CASE WHEN ld.volume_ratio < 0.5 AND ld.is_positive_line = 0 THEN '是' ELSE '' END AS risk_volume_shrink,
        CASE WHEN ISNULL(mf.net_inflow_5d, 0) < -20000000 THEN '是' ELSE '' END AS risk_money_outflow,
        (CASE WHEN ld.curr_dif < -0.50 THEN 1 ELSE 0 END + CASE WHEN ld.curr_close < ld.ma60 THEN 1 ELSE 0 END + CASE WHEN ld.is_golden_now = 0 AND ld.curr_dif < ld.curr_dea THEN 1 ELSE 0 END + CASE WHEN ld.volume_ratio < 0.5 AND ld.is_positive_line = 0 THEN 1 ELSE 0 END + CASE WHEN ISNULL(mf.net_inflow_5d, 0) < -20000000 THEN 1 ELSE 0 END) AS risk_count
    INTO #today_divergence
    FROM divergence_candidates d
    INNER JOIN latest_daily ld ON d.code = ld.code
    LEFT JOIN latest_golden_cross lg ON d.code = lg.code
    LEFT JOIN golden_close gc ON d.code = gc.code
    LEFT JOIN money_flow mf ON d.code = mf.code
    LEFT JOIN stock_info si ON si.code_with_prefix = d.code
    WHERE (si.code_name IS NULL OR si.code_name NOT LIKE '%ST%')
      AND d.code NOT LIKE 'sh.688%'
      AND d.code NOT LIKE 'sz.300%'
      AND d.code NOT LIKE 'sz.399%';

    -- =====================================================
    -- 第二部分：更新历史信号表（仅记录已金叉的）
    -- =====================================================
    IF OBJECT_ID('dbo.divergence_signal_history', 'U') IS NULL
    BEGIN
        CREATE TABLE dbo.divergence_signal_history (
            id INT IDENTITY(1,1) PRIMARY KEY,
            code VARCHAR(20) NOT NULL,
            signal_date DATE,
            first_golden_date DATE,
            first_score INT,
            latest_score INT,
            score_trend VARCHAR(10),
            update_date DATE,
            is_active TINYINT DEFAULT 1,
            CONSTRAINT UQ_div_code_active UNIQUE (code, is_active)
        );
    END

    MERGE INTO dbo.divergence_signal_history AS target
    USING (SELECT code, total_score_core, last_golden_date, curr_date FROM #today_divergence WHERE is_golden_now = 1) AS source
    ON target.code = source.code AND target.is_active = 1
    WHEN MATCHED THEN
        UPDATE SET 
            latest_score = source.total_score_core,
            score_trend = CASE 
                            WHEN source.total_score_core > target.latest_score THEN '上升'
                            WHEN source.total_score_core < target.latest_score THEN '下降'
                            ELSE '平稳'
                          END,
            update_date = source.curr_date
    WHEN NOT MATCHED THEN
        INSERT (code, signal_date, first_golden_date, first_score, latest_score, score_trend, update_date, is_active)
        VALUES (source.code, source.curr_date, source.last_golden_date, source.total_score_core, source.total_score_core, '平稳', source.curr_date, 1);

    UPDATE dbo.divergence_signal_history
    SET is_active = 0,
        update_date = @analysis_date
    WHERE is_active = 1
      AND code NOT IN (SELECT code FROM #today_divergence WHERE is_golden_now = 1);

    -- =====================================================
    -- 第三部分：根据信号过滤参数返回结果
    -- =====================================================
    SELECT 
        *,
        CASE 
            WHEN total_score_core >= 55 THEN 'A级-高质量'
            WHEN total_score_core >= 40 THEN 'B级-中等质量'
            WHEN total_score_core >= 25 THEN 'C级-低质量'
            ELSE 'D级-劣质'
        END AS quality_grade
    FROM #today_divergence
    WHERE 
        CASE UPPER(@signal_filter)
            WHEN 'ALL' THEN 1
            WHEN 'NEAR' THEN 
                CASE WHEN signal_phase IN ('已金叉', '即将金叉') THEN 1 ELSE 0 END
            ELSE   -- 默认 'GOLDEN'
                CASE WHEN is_golden_now = 1 THEN 1 ELSE 0 END
        END = 1
    ORDER BY 
        total_score_core DESC,
        CASE signal_phase 
            WHEN '已金叉' THEN 1 
            WHEN '即将金叉' THEN 2 
            WHEN '等待金叉' THEN 3 
        END,
        last_golden_date DESC,
        curr_dif DESC;

    DROP TABLE IF EXISTS #today_divergence;
END
GO
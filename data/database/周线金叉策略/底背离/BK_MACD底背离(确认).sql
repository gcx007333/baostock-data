USE [BaostockData];
GO

WITH 
-- 1. 计算每个交易日的DIF与DEA关系
daily_macd AS (
    SELECT 
        code,
        date,
        [close],
        dif,
        dea,
        CASE WHEN dif > dea THEN 1 ELSE 0 END AS is_bull,
        LAG(CASE WHEN dif > dea THEN 1 ELSE 0 END, 1) OVER (PARTITION BY code ORDER BY date) AS prev_is_bull
    FROM kline_daily
    WHERE dif IS NOT NULL AND dea IS NOT NULL
),

-- 2. 找出死叉点（dif下穿dea）和金叉点（dif上穿dea）
cross_points AS (
    SELECT 
        code,
        date,
        [close],
        dif,
        dea,
        CASE WHEN prev_is_bull = 1 AND is_bull = 0 THEN 1 ELSE 0 END AS is_death_cross,
        CASE WHEN prev_is_bull = 0 AND is_bull = 1 THEN 1 ELSE 0 END AS is_golden_cross
    FROM daily_macd
),

-- 3. 获取所有死叉点及其序号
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

-- 4. 配对相邻死叉点（当前死叉点与下一个死叉点）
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
        b.death_seq AS next_seq
    FROM death_crosses a
    LEFT JOIN death_crosses b ON a.code = b.code AND a.death_seq = b.death_seq - 1
),

-- 5. 计算每个下跌波段内的最低收盘价及对应DIF（使用ROW_NUMBER）
band_lows AS (
    SELECT 
        code,
        current_death_date,
        next_death_date,
        band_low_close,
        band_low_dif
    FROM (
        SELECT 
            p.code,
            p.current_death_date,
            p.next_death_date,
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
    ) t
    WHERE rn = 1
),

-- 6. 获取最近两个下跌波段的低点信息（最新波段和上一个波段）
latest_two_bands AS (
    SELECT 
        code,
        current_death_date,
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

-- 7. 底背离判断：股价创新低，但DIF未创新低
divergence_candidates AS (
    SELECT 
        l.code,
        l.current_death_date AS latest_death_date,
        l.band_low_close AS latest_low_close,
        l.band_low_dif AS latest_low_dif,
        p.current_death_date AS prev_death_date,
        p.band_low_close AS prev_low_close,
        p.band_low_dif AS prev_low_dif
    FROM latest_band l
    INNER JOIN prev_band p ON l.code = p.code
    WHERE l.band_low_close < p.band_low_close   -- 股价创新低
      AND l.band_low_dif > p.band_low_dif       -- DIF未创新低（底背离）
),

-- 8. 当前最新交易日数据
latest_daily AS (
    SELECT 
        code,
        date AS curr_date,
        [close] AS curr_close,
        dif AS curr_dif,
        dea AS curr_dea
    FROM kline_daily kd1
    WHERE date = (SELECT MAX(date) FROM kline_daily kd2 WHERE kd2.code = kd1.code)
),

-- 9. 最新金叉日期
latest_golden_cross AS (
    SELECT 
        code,
        MAX(date) AS last_golden_date
    FROM cross_points
    WHERE is_golden_cross = 1
    GROUP BY code
)

-- 10. 最终输出
SELECT 
    d.code,
    sb.code_name AS name,
	ssm.sector_name,
    d.latest_death_date,
    d.latest_low_close,
    ROUND(d.latest_low_dif, 4) AS latest_low_dif,
    d.prev_death_date,
    d.prev_low_close,
    ROUND(d.prev_low_dif, 4) AS prev_low_dif,
    l.curr_date,
    l.curr_close,
    ROUND(l.curr_dif, 4) AS curr_dif,
    ROUND(l.curr_dea, 4) AS curr_dea,
    CASE WHEN l.curr_dif > l.curr_dea THEN 1 ELSE 0 END AS is_golden_now,
    g.last_golden_date,
    CASE 
        WHEN l.curr_dif > l.curr_dea THEN '底背离+金叉（买入信号）'
        ELSE '底背离已出现，等待金叉'
    END AS signal
FROM divergence_candidates d
INNER JOIN latest_daily l ON d.code = l.code
LEFT JOIN latest_golden_cross g ON d.code = g.code
LEFT JOIN stock_basic sb ON d.code = sb.code
LEFT JOIN stock_sector_mapping ssm ON ssm.code = SUBSTRING(d.code, 4, 6) and sector_type = 'industry'
ORDER BY 
    latest_death_date DESC,
    CASE WHEN l.curr_dif > l.curr_dea THEN 1 ELSE 0 END DESC,
    (d.prev_low_dif - d.latest_low_dif) DESC;
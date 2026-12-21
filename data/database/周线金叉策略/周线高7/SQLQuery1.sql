USE BaostockData
GO

;WITH weekly_next AS (

    ------------------------------------------------------------
    -- 下一周收益
    ------------------------------------------------------------
    SELECT
        code,
        [date],
        pctChg,

        LEAD(pctChg) OVER (
            PARTITION BY code
            ORDER BY [date]
        ) AS next_week_return

    FROM dbo.kline_weekly
    WHERE is_temporary = 0
),

/*==============================================================
    日线 TD 序列
==============================================================*/

daily_ordered AS (

    SELECT
        d.code,
        d.[date],
        d.[close],

        LAG(d.[close], 4) OVER (
            PARTITION BY d.code
            ORDER BY d.[date]
        ) AS prev4_close

    FROM dbo.kline_daily d
),

daily_step1 AS (

    SELECT
        *,

        CASE
            WHEN [close] > prev4_close THEN 1
            ELSE 0
        END AS up_flag,

        CASE
            WHEN [close] > prev4_close THEN 0
            ELSE 1
        END AS reset_flag

    FROM daily_ordered
),

daily_step2 AS (

    SELECT
        *,

        SUM(reset_flag) OVER (
            PARTITION BY code
            ORDER BY [date]
            ROWS UNBOUNDED PRECEDING
        ) AS td_group

    FROM daily_step1
),

daily_td AS (

    SELECT
        code,
        [date],

        SUM(up_flag) OVER (
            PARTITION BY code, td_group
            ORDER BY [date]
            ROWS UNBOUNDED PRECEDING
        ) AS td_count

    FROM daily_step2
),

/*==============================================================
    主信号
==============================================================*/

signals AS (

    SELECT

        s.analysis_date,
        s.code,
        s.code_name,

        dt.td_count AS daily_td_count,

        n.next_week_return,

        --------------------------------------------------------
        -- TD分组
        --------------------------------------------------------
        CASE
            WHEN dt.td_count = 5 THEN 'TD5'
            WHEN dt.td_count = 6 THEN 'TD6'
            WHEN dt.td_count = 7 THEN 'TD7'
            WHEN dt.td_count = 8 THEN 'TD8'
            WHEN dt.td_count = 9 THEN 'TD9'
            ELSE 'OTHER'
        END AS td_group

    FROM dbo.weekly_high7_signal s

    LEFT JOIN weekly_next n
        ON n.code = s.code
       AND n.[date] = CONVERT(varchar(10), s.analysis_date, 120)

    LEFT JOIN daily_td dt
        ON dt.code = s.code
       AND dt.[date] = CONVERT(varchar(10), s.analysis_date, 120)

    WHERE n.next_week_return IS NOT NULL
)

/*==============================================================
    最终统计
==============================================================*/

SELECT

    td_group,

    ------------------------------------------------------------
    -- 样本数
    ------------------------------------------------------------
    COUNT(*) AS signal_cnt,

    ------------------------------------------------------------
    -- 平均收益
    ------------------------------------------------------------
    ROUND(
        AVG(next_week_return),
        2
    ) AS avg_return,

    ------------------------------------------------------------
    -- 胜率
    ------------------------------------------------------------
    ROUND(
        SUM(
            CASE
                WHEN next_week_return >= 0 THEN 1
                ELSE 0
            END
        ) * 1.0
        /
        COUNT(*),
        2
    ) AS win_rate,

    ------------------------------------------------------------
    -- 平均盈利
    ------------------------------------------------------------
    ROUND(
        AVG(
            CASE
                WHEN next_week_return > 0
                THEN next_week_return
            END
        ),
        2
    ) AS avg_profit,

    ------------------------------------------------------------
    -- 平均亏损
    ------------------------------------------------------------
    ROUND(
        AVG(
            CASE
                WHEN next_week_return < 0
                THEN ABS(next_week_return)
            END
        ),
        2
    ) AS avg_loss,

    ------------------------------------------------------------
    -- 盈亏比
    ------------------------------------------------------------
    ROUND(
        AVG(
            CASE
                WHEN next_week_return > 0
                THEN next_week_return
            END
        )
        /
        NULLIF(
            AVG(
                CASE
                    WHEN next_week_return < 0
                    THEN ABS(next_week_return)
                END
            ),
            0
        ),
        2
    ) AS profit_loss_ratio,

    ------------------------------------------------------------
    -- 大肉率（>=5%）
    ------------------------------------------------------------
    ROUND(
        SUM(
            CASE
                WHEN next_week_return >= 5
                THEN 1
                ELSE 0
            END
        ) * 1.0
        /
        COUNT(*),
        2
    ) AS big_win_rate,

    ------------------------------------------------------------
    -- 大面率（<= -5%）
    ------------------------------------------------------------
    ROUND(
        SUM(
            CASE
                WHEN next_week_return <= -5
                THEN 1
                ELSE 0
            END
        ) * 1.0
        /
        COUNT(*),
        2
    ) AS big_loss_rate,

    ------------------------------------------------------------
    -- 最大盈利
    ------------------------------------------------------------
    ROUND(
        MAX(next_week_return),
        2
    ) AS max_profit,

    ------------------------------------------------------------
    -- 最大亏损
    ------------------------------------------------------------
    ROUND(
        MIN(next_week_return),
        2
    ) AS max_loss,

    ------------------------------------------------------------
    -- 期望收益
    ------------------------------------------------------------
    ROUND(
        AVG(next_week_return),
        2
    ) AS expectancy,

    ------------------------------------------------------------
    -- 平均 TD Count
    ------------------------------------------------------------
    ROUND(
        AVG(daily_td_count * 1.0),
        2
    ) AS avg_td_count

FROM signals

GROUP BY td_group

ORDER BY

    CASE td_group
        WHEN 'TD5' THEN 5
        WHEN 'TD6' THEN 6
        WHEN 'TD7' THEN 7
        WHEN 'TD8' THEN 8
        WHEN 'TD9' THEN 9
        ELSE 999
    END;
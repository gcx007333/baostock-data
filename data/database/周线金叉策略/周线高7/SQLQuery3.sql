USE HistoryData
GO

;WITH weekly_ordered AS (

    ------------------------------------------------------------
    -- 周线基础数据
    ------------------------------------------------------------
    SELECT
        w.code,
        w.[date],
        w.[close],
        w.dif,
        w.dea,
        w.pctChg,

        YEAR(CONVERT(date, w.[date])) AS trade_year,

        LAG(w.[close], 4) OVER (
            PARTITION BY w.code
            ORDER BY w.[date]
        ) AS prev4_close

    FROM dbo.kline_weekly w

    WHERE w.is_temporary = 0
),

/*==============================================================
    周线 TD 序列
==============================================================*/

weekly_step1 AS (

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

    FROM weekly_ordered
),

weekly_step2 AS (

    SELECT
        *,

        SUM(reset_flag) OVER (
            PARTITION BY code
            ORDER BY [date]
            ROWS UNBOUNDED PRECEDING
        ) AS td_seq

    FROM weekly_step1
),

weekly_td AS (

    SELECT
        code,
        [date],
        trade_year,
        dif,
        dea,

        SUM(up_flag) OVER (
            PARTITION BY code, td_seq
            ORDER BY [date]
            ROWS UNBOUNDED PRECEDING
        ) AS td_count

    FROM weekly_step2
),

/*==============================================================
    下一周收益
==============================================================*/

weekly_next AS (

    SELECT
        code,
        [date],

        LEAD(pctChg) OVER (
            PARTITION BY code
            ORDER BY [date]
        ) AS next_week_return

    FROM dbo.kline_weekly

    WHERE is_temporary = 0
),

/*==============================================================
    主样本
==============================================================*/

signals AS (

    SELECT

        t.trade_year,
        t.code,
        t.[date],
        t.td_count,

        n.next_week_return,

        --------------------------------------------------------
        -- TD分组
        --------------------------------------------------------
        CASE
            WHEN t.td_count = 5 THEN 'TD5'
            WHEN t.td_count = 6 THEN 'TD6'
            WHEN t.td_count = 7 THEN 'TD7'
            WHEN t.td_count = 8 THEN 'TD8'
            WHEN t.td_count = 9 THEN 'TD9'
            ELSE 'OTHER'
        END AS td_group

    FROM weekly_td t

    LEFT JOIN weekly_next n
        ON n.code = t.code
       AND n.[date] = t.[date]

    WHERE n.next_week_return IS NOT NULL

      ----------------------------------------------------------
      -- 核心过滤
      ----------------------------------------------------------
      AND t.dif > t.dea
)

/*==============================================================
    最终统计
==============================================================*/

SELECT

    trade_year,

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
                WHEN next_week_return >= 0
                THEN 1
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
    -- 大肉率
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
    -- 大面率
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
    ) AS max_loss

FROM signals

GROUP BY
    trade_year,
    td_group

ORDER BY
    trade_year,

    CASE td_group
        WHEN 'TD5' THEN 5
        WHEN 'TD6' THEN 6
        WHEN 'TD7' THEN 7
        WHEN 'TD8' THEN 8
        WHEN 'TD9' THEN 9
        ELSE 999
    END;
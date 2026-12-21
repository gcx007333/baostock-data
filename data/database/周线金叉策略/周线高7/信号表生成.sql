CREATE TABLE [dbo].[weekly_high7_signal](
    [id] [int] IDENTITY(1,1) NOT NULL,
    [analysis_date] [date] NOT NULL,
    [code] [varchar](20) NOT NULL,
    [code_name] [nvarchar](50) NULL,
    [sector_name] [nvarchar](50) NULL,
    [signal_phase] [nvarchar](20) NULL,
    [total_score_core] [int] NULL,
    [quality_grade] [nvarchar](20) NULL,
    [risk_count] [int] NULL,
    [curr_price] [decimal](10, 2) NULL,
    [curr_dif_daily] [decimal](10, 4) NULL,
    [curr_dea_daily] [decimal](10, 4) NULL,
    [curr_dif_weekly] [decimal](10, 4) NULL,
    [curr_dea_weekly] [decimal](10, 4) NULL,
    [last_golden_date] [date] NULL,
    [days_since_golden] [int] NULL,
    [rise_since_golden_pct] [decimal](10, 2) NULL,
    [ma_position] [varchar](20) NULL,
    [net_inflow_5d_wan] [decimal](18, 2) NULL,
    [rsi6] [decimal](10, 4) NULL,
    [weekly_golden_strict] [bit] NULL,
    [weekly_golden_loose] [bit] NULL,
    [top_div_days_since] [int] NULL,
    [top_div_cooling_penalty] [decimal](10, 2) NULL,
    [is_daily_macd_death_cross] [bit] NULL,
    [prev_daily_gain] [decimal](10, 4) NULL,
    [gain_3d] [decimal](10, 4) NULL,
    [gain_5d] [decimal](10, 4) NULL,
    [risk_dif_deep] [bit] NULL,
    [risk_below_ma60] [bit] NULL,
    [risk_no_golden] [bit] NULL,
    [risk_volume_shrink] [bit] NULL,
    [risk_money_outflow] [bit] NULL,
    [weekly_golden_bonus] [int] NULL,
    [total_score_weekly] [int] NULL,
    [prev_weekly_gain] [decimal](10, 4) NULL,
    [created_at] [datetime] NULL,
    PRIMARY KEY CLUSTERED ([id] ASC)
) ON [PRIMARY]
GO


CREATE TABLE [dbo].[weekly_high7_rank](
    [id] [int] IDENTITY(1,1) NOT NULL,
    [backtest_id] [nvarchar](50) NULL,
    [analysis_date] [date] NOT NULL,          -- 信号周一日期
    [trade_date] [date] NULL,                 -- 买入日期（实际成交日）
    [code] [varchar](20) NOT NULL,
    [code_name] [nvarchar](50) NULL,
    [rank_score] [decimal](10,2) NULL,        -- 综合排序分
    [total_score_weekly] [int] NULL,          -- 周线综合评分
    [weekly_golden_bonus] [int] NULL,         -- 周线金叉周期加分
    [top_div_cooling_penalty] [decimal](10,2) NULL, -- 日线顶背离扣分
    [ma5_bonus] [int] NULL,                   -- 站上5日线加分
    [daily_score_bonus] [int] NULL,           -- 日线底背离评分加分
    [curr_price] [decimal](10,2) NULL,
    [position_pct] [decimal](10,4) NULL,
    [bull_market] [bit] NULL,                 -- 大盘状态（好=1）
    [created_at] [datetime] NULL,
    PRIMARY KEY CLUSTERED ([id] ASC)
) ON [PRIMARY]
GO
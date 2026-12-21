# analysis/analyze_td_weekly.py
# -*- coding: utf-8 -*-

"""
周线 TD5~TD9 下一周收益分析（真实可交易版）

核心逻辑：
--------------------------------------------------------
TD6：
    统计的是：
    “本周收盘确认 TD6 后，
     下一周（TD7周）的收益”

即：

    signal_week  -> TD Count 所在周
    return_week  -> 下一周收益

避免：
    1. 未来函数
    2. 幸存者偏差
    3. 使用当周收益作弊

用法：
--------------------------------------------------------
python analyze_td_weekly.py --start 2023-01-01 --end 2026-12-31 --period Y

python analyze_td_weekly.py --start 2024-01-01 --end 2026-12-31 --period M
"""

import argparse
import configparser
import os
from datetime import datetime, timedelta

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

from sqlalchemy import create_engine, text
from dateutil.relativedelta import relativedelta


# =====================================================
# 配置读取
# =====================================================

def load_config():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(script_dir, '..', 'src', 'config.ini')

    if not os.path.exists(config_path):
        raise FileNotFoundError(f"配置文件不存在: {config_path}")

    config = configparser.ConfigParser()
    config.read(config_path, encoding='utf-8')

    return {
        'host': config.get('sqlserver', 'server'),
        'port': 1433,
        'database': config.get('sqlserver', 'database'),
        'user': config.get('sqlserver', 'username'),
        'password': config.get('sqlserver', 'password')
    }


def get_engine():
    cfg = load_config()

    return create_engine(
        f"mssql+pymssql://{cfg['user']}:{cfg['password']}@{cfg['host']}:{cfg['port']}/{cfg['database']}",
        connect_args={'autocommit': True}
    )


# =====================================================
# SQL 查询
# =====================================================

def query_td_stats(engine, start_date, end_date):

    print(f"查询 TD 数据: {start_date} ~ {end_date}")

    sql = """
    ;WITH weekly_ordered AS (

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
          AND w.[date] BETWEEN :start AND :end
    ),

    td_step1 AS (

        SELECT
            *,

            CASE
                WHEN [close] > prev4_close
                THEN 1
                ELSE 0
            END AS up_flag,

            CASE
                WHEN [close] > prev4_close
                THEN 0
                ELSE 1
            END AS reset_flag

        FROM weekly_ordered
    ),

    td_step2 AS (

        SELECT
            *,

            SUM(reset_flag) OVER (
                PARTITION BY code
                ORDER BY [date]
                ROWS UNBOUNDED PRECEDING
            ) AS td_seq

        FROM td_step1
    ),

    td_final AS (

        SELECT
            code,
            [date],
            trade_year,
            [close],
            dif,
            dea,
            pctChg,

            SUM(up_flag) OVER (
                PARTITION BY code, td_seq
                ORDER BY [date]
                ROWS UNBOUNDED PRECEDING
            ) AS td_count

        FROM td_step2
    ),

    next_week AS (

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

    signals AS (

        SELECT

            t.trade_year,
            t.code,
            t.[date] AS signal_week,
            t.td_count,

            n.next_week_return,

            CASE
                WHEN t.td_count = 5 THEN 'TD5'
                WHEN t.td_count = 6 THEN 'TD6'
                WHEN t.td_count = 7 THEN 'TD7'
                WHEN t.td_count = 8 THEN 'TD8'
                WHEN t.td_count = 9 THEN 'TD9'
                ELSE 'OTHER'
            END AS td_group

        FROM td_final t

        LEFT JOIN next_week n
            ON t.code = n.code
           AND t.[date] = n.[date]

        WHERE n.next_week_return IS NOT NULL
          AND t.dif > t.dea
    )

    SELECT

        trade_year,

        td_group,

        COUNT(*) AS signal_cnt,

        AVG(next_week_return) AS avg_return,

        SUM(
            CASE
                WHEN next_week_return > 0
                THEN 1 ELSE 0
            END
        ) * 1.0 / COUNT(*) AS win_rate,

        AVG(
            CASE
                WHEN next_week_return > 0
                THEN next_week_return
            END
        ) AS avg_profit,

        AVG(
            CASE
                WHEN next_week_return < 0
                THEN ABS(next_week_return)
            END
        ) AS avg_loss,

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
        ) AS profit_loss_ratio,

        SUM(
            CASE
                WHEN next_week_return >= 5
                THEN 1 ELSE 0
            END
        ) * 1.0 / COUNT(*) AS big_win_rate,

        SUM(
            CASE
                WHEN next_week_return <= -5
                THEN 1 ELSE 0
            END
        ) * 1.0 / COUNT(*) AS big_loss_rate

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
        END
    """

    with engine.connect() as conn:
        df = pd.read_sql(
            text(sql),
            conn,
            params={
                "start": start_date,
                "end": end_date
            }
        )

    return df


# =====================================================
# 主分析
# =====================================================

def analyze(start_str, end_str):

    engine = get_engine()

    df = query_td_stats(engine, start_str, end_str)

    if df.empty:
        print("没有数据")
        return

    print(df)

    # =================================================
    # 绘图
    # =================================================

    plt.rcParams['font.sans-serif'] = [
        'SimHei',
        'Microsoft YaHei',
        'DejaVu Sans'
    ]

    plt.rcParams['axes.unicode_minus'] = False

    fig, ax1 = plt.subplots(figsize=(18, 9))

    td_groups = ['TD5', 'TD6', 'TD7', 'TD8', 'TD9', 'OTHER']

    years = sorted(df['trade_year'].unique())

    x = np.arange(len(years))

    width = 0.12

    colors = [
        '#1f77b4',
        '#ff7f0e',
        '#2ca02c',
        '#d62728',
        '#9467bd',
        '#7f7f7f'
    ]

    # =================================================
    # 柱状图：平均收益
    # =================================================

    for i, td in enumerate(td_groups):

        subset = df[df['td_group'] == td]

        values = []

        for y in years:

            row = subset[subset['trade_year'] == y]

            if not row.empty:
                values.append(row.iloc[0]['avg_return'])
            else:
                values.append(0)

        ax1.bar(
            x + i * width,
            values,
            width,
            label=f'{td} 平均收益',
            color=colors[i],
            alpha=0.75
        )

    # =================================================
    # 左轴
    # =================================================

    ax1.set_xlabel('年份')

    ax1.set_ylabel('下一周平均收益率 (%)')

    ax1.set_xticks(x + width * 2.5)

    ax1.set_xticklabels(years)

    ax1.axhline(
        y=0,
        color='gray',
        linestyle='--',
        linewidth=0.8
    )

    # =================================================
    # 右轴：胜率
    # =================================================

    ax2 = ax1.twinx()

    for i, td in enumerate(td_groups):

        subset = df[df['td_group'] == td]

        win_rates = []

        for y in years:

            row = subset[subset['trade_year'] == y]

            if not row.empty:
                win_rates.append(row.iloc[0]['win_rate'])
            else:
                win_rates.append(None)

        ax2.plot(
            x + i * width,
            win_rates,
            marker='o',
            linewidth=2,
            linestyle=':',
            color=colors[i],
            label=f'{td} 胜率'
        )

    ax2.set_ylabel('胜率')

    ax2.set_ylim(0, 1)

    # =================================================
    # 样本数注释
    # =================================================

    y_min, y_max = ax1.get_ylim()

    offset = (y_max - y_min) * 0.06

    for i, year in enumerate(years):

        year_df = df[df['trade_year'] == year]

        total_signals = year_df['signal_cnt'].sum()

        ax1.text(
            x[i] + width * 2.5,
            y_min - offset,
            f'样本{total_signals:,}',
            ha='center',
            va='bottom',
            fontsize=8,
            color='gray'
        )

    # =================================================
    # 图例
    # =================================================

    lines1, labels1 = ax1.get_legend_handles_labels()

    lines2, labels2 = ax2.get_legend_handles_labels()

    ax1.legend(
        lines1 + lines2,
        labels1 + labels2,
        loc='upper left',
        fontsize=8,
        ncol=2
    )

    # =================================================
    # 标题
    # =================================================

    plt.title(
        '周线 TD5~TD9 下一周收益分析（DIF > DEA）'
    )

    plt.tight_layout()

    # =================================================
    # 保存图片
    # =================================================

    save_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        '..',
        'results',
        'image'
    )

    os.makedirs(save_dir, exist_ok=True)

    filename = f"td_weekly_{start_str.replace('-', '')}_{end_str.replace('-', '')}.png"

    save_path = os.path.join(save_dir, filename)

    plt.savefig(
        save_path,
        dpi=150,
        bbox_inches='tight'
    )

    print(f"图片已保存到: {save_path}")

    plt.show()


# =====================================================
# 命令行入口
# =====================================================

if __name__ == '__main__':

    parser = argparse.ArgumentParser()

    parser.add_argument(
        '--start',
        type=str,
        required=True,
        help='开始日期 YYYY-MM-DD'
    )

    parser.add_argument(
        '--end',
        type=str,
        required=True,
        help='结束日期 YYYY-MM-DD'
    )

    args = parser.parse_args()

    analyze(args.start, args.end)
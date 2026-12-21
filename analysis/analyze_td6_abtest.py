# analyze_td6_abtest.py
# -*- coding: utf-8 -*-
"""
周线 TD6 次周收益 AB Test 图表分析

用法：
python analyze_td6_abtest.py --start 2023-01-01 --end 2026-04-30
"""

import argparse
import configparser
import os
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from sqlalchemy import create_engine, text


# =====================================================
# 配置读取
# =====================================================
def load_config():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(script_dir, '..', 'src', 'config.ini')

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
def query_td6_abtest(engine, start_date, end_date):

    sql = """
    WITH weekly_base AS (
        SELECT
            w.code,
            CONVERT(date, w.[date]) AS trade_date,
            w.[close],
            w.dif,
            w.dea,

            LAG(w.[close], 4) OVER (
                PARTITION BY w.code
                ORDER BY CONVERT(date, w.[date])
            ) AS prev4_close

        FROM kline_weekly w
        WHERE w.is_temporary = 0
          AND w.[date] BETWEEN :start_date AND :end_date
    ),

    weekly_td_step1 AS (
        SELECT *,
            CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up,
            CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
        FROM weekly_base
    ),

    weekly_td_step2 AS (
        SELECT *,
            SUM(reset_flag) OVER (
                PARTITION BY code
                ORDER BY trade_date
                ROWS UNBOUNDED PRECEDING
            ) AS td_seq
        FROM weekly_td_step1
    ),

    weekly_td_final AS (
        SELECT *,
            SUM(up) OVER (
                PARTITION BY code, td_seq
                ORDER BY trade_date
                ROWS UNBOUNDED PRECEDING
            ) AS td_count
        FROM weekly_td_step2
    ),

    daily_base AS (
        SELECT
            d.code,
            CONVERT(date, d.[date]) AS trade_date,
            d.[close],

            LAG(d.[close], 4) OVER (
                PARTITION BY d.code
                ORDER BY CONVERT(date, d.[date])
            ) AS prev4_close

        FROM kline_daily d
        WHERE d.[date] BETWEEN :start_date AND :end_date
    ),

    daily_td_step1 AS (
        SELECT *,
            CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up,
            CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
        FROM daily_base
    ),

    daily_td_step2 AS (
        SELECT *,
            SUM(reset_flag) OVER (
                PARTITION BY code
                ORDER BY trade_date
                ROWS UNBOUNDED PRECEDING
            ) AS td_seq
        FROM daily_td_step1
    ),

    daily_td_final AS (
        SELECT *,
            SUM(up) OVER (
                PARTITION BY code, td_seq
                ORDER BY trade_date
                ROWS UNBOUNDED PRECEDING
            ) AS td_count
        FROM daily_td_step2
    ),

    weekly_next_return AS (
        SELECT
            code,
            CONVERT(date, [date]) AS trade_date,

            LEAD(pctChg) OVER (
                PARTITION BY code
                ORDER BY CONVERT(date, [date])
            ) AS next_week_return

        FROM kline_weekly
        WHERE is_temporary = 0
    ),

    signals AS (
        SELECT
            w.code,
            w.trade_date,
            YEAR(w.trade_date) AS trade_year,
            n.next_week_return,

            CASE WHEN w.dif > w.dea THEN 1 ELSE 0 END AS cond_dif_gt_dea,
            CASE WHEN w.dif > 0 THEN 1 ELSE 0 END AS cond_dif_gt_zero,
            CASE WHEN d.td_count IN (6,7) THEN 1 ELSE 0 END AS cond_daily_td67

        FROM weekly_td_final w

        LEFT JOIN daily_td_final d
               ON d.code = w.code
              AND d.trade_date = w.trade_date

        LEFT JOIN weekly_next_return n
               ON n.code = w.code
              AND n.trade_date = w.trade_date

        WHERE w.td_count = 6
          AND w.up = 1
          AND n.next_week_return IS NOT NULL
    ),

    final_tagged AS (
        SELECT *,
            CAST(cond_dif_gt_dea AS varchar(1))
            + CAST(cond_dif_gt_zero AS varchar(1))
            + CAST(cond_daily_td67 AS varchar(1))
            AS cond_group
        FROM signals
    )

    SELECT
        trade_year,
        cond_group,
        COUNT(*) AS signal_cnt,
        AVG(next_week_return) AS avg_return,

        AVG(
            CASE
                WHEN next_week_return > 0 THEN 1.0
                ELSE 0
            END
        ) AS win_rate,

        AVG(
            CASE
                WHEN next_week_return > 0
                THEN next_week_return
            END
        ) AS avg_profit,

        ABS(AVG(
            CASE
                WHEN next_week_return < 0
                THEN next_week_return
            END
        )) AS avg_loss

    FROM final_tagged

    GROUP BY trade_year, cond_group

    ORDER BY trade_year, cond_group
    """

    with engine.connect() as conn:
        df = pd.read_sql(
            text(sql),
            conn,
            params={
                'start_date': start_date,
                'end_date': end_date
            }
        )

    return df


# =====================================================
# 绘图
# =====================================================
def draw_chart(df, save_path):

    plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False

    years = sorted(df['trade_year'].unique())

    focus_groups = ['110', '111', '100', '010']

    labels_map = {
        '110': 'DIF>DEA + DIF>0',
        '111': '110 + 日TD6/7',
        '100': '仅 DIF>DEA',
        '010': '仅 DIF>0'
    }

    fig, ax1 = plt.subplots(figsize=(16, 8))

    x = np.arange(len(years))
    width = 0.18

    colors = {
        '110': '#d62728',
        '111': '#1f77b4',
        '100': '#2ca02c',
        '010': '#ff7f0e'
    }

    # 平均收益柱状图
    for i, group in enumerate(focus_groups):

        subset = df[df['cond_group'] == group]

        values = []

        for y in years:
            row = subset[subset['trade_year'] == y]
            values.append(row['avg_return'].values[0] if not row.empty else 0)

        ax1.bar(
            x + i * width,
            values,
            width,
            label=f"{labels_map[group]} 收益",
            color=colors[group],
            alpha=0.75
        )

    ax1.axhline(y=0, color='gray', linestyle='--')

    ax1.set_xticks(x + width * 1.5)
    ax1.set_xticklabels(years)

    ax1.set_ylabel('次周平均收益 (%)')
    ax1.set_xlabel('年份')

    # 胜率曲线
    ax2 = ax1.twinx()

    for group in focus_groups:

        subset = df[df['cond_group'] == group]

        win_rates = []

        for y in years:
            row = subset[subset['trade_year'] == y]
            win_rates.append(row['win_rate'].values[0] if not row.empty else np.nan)

        ax2.plot(
            x + width * 1.5,
            win_rates,
            marker='o',
            linewidth=2,
            linestyle='--',
            color=colors[group],
            label=f"{labels_map[group]} 胜率"
        )

    ax2.set_ylabel('胜率')
    ax2.set_ylim(0, 1)

    # 图例
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()

    ax1.legend(
        lines1 + lines2,
        labels1 + labels2,
        loc='upper left',
        fontsize=9
    )

    plt.title('周线 TD6 次周收益 AB Test')

    plt.tight_layout()

    os.makedirs(os.path.dirname(save_path), exist_ok=True)

    plt.savefig(save_path, dpi=150, bbox_inches='tight')

    print(f'图表已保存: {save_path}')

    plt.show()


# =====================================================
# 主程序
# =====================================================
def analyze(start_date, end_date):

    engine = get_engine()

    print('开始查询 TD6 AB Test 数据...')

    df = query_td6_abtest(engine, start_date, end_date)

    print(df)

    save_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        '..',
        'results',
        'image'
    )

    filename = f'td6_abtest_{start_date}_{end_date}.png'

    save_path = os.path.join(save_dir, filename)

    draw_chart(df, save_path)


# =====================================================
# 命令行入口
# =====================================================
if __name__ == '__main__':

    parser = argparse.ArgumentParser()

    parser.add_argument('--start', type=str, required=True)
    parser.add_argument('--end', type=str, required=True)

    args = parser.parse_args()

    analyze(args.start, args.end)

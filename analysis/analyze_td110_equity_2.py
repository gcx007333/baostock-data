# analysis/analyze_td110_equity_2.py
# -*- coding: utf-8 -*-
"""
TD6 信号分组资金效率分析（v2 增加110 without dif>0组）
用法：
    python analysis\analyze_td110_equity_2.py --start 2023-01-01 --end 2026-04-30
输出：
    - 资金曲线图（110 / 110_without_dif0 / OTHER / 上证指数）
    - 统计指标
    - CSV 文件
"""

import argparse
import os
import configparser
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from sqlalchemy import create_engine, text

# =====================================================
# 配置
# =====================================================
def load_config():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(script_dir, '..', 'src', 'config.ini')
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"配置文件不存在 {config_path}")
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
# SQL：信号分组（v2）
# =====================================================
SIGNAL_SQL = """
WITH weekly_base AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        [close],
        dif,
        dea,
        LAG([close], 4) OVER (
            PARTITION BY code ORDER BY CAST([date] AS DATE)
        ) AS prev4_close
    FROM kline_weekly
    WHERE is_temporary = 0
      AND CAST([date] AS DATE) BETWEEN :start_date AND :end_date
),
td_raw AS (
    SELECT *,
        CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up_flag
    FROM weekly_base
),
td_reset AS (
    SELECT *,
        CASE WHEN up_flag = 1 THEN 0 ELSE 1 END AS reset_flag
    FROM td_raw
),
td_seq AS (
    SELECT *,
        SUM(reset_flag) OVER (
            PARTITION BY code ORDER BY trade_date ROWS UNBOUNDED PRECEDING
        ) AS seq_id
    FROM td_reset
),
td_final AS (
    SELECT *,
        SUM(up_flag) OVER (
            PARTITION BY code, seq_id ORDER BY trade_date ROWS UNBOUNDED PRECEDING
        ) AS td_count
    FROM td_seq
),
future_returns AS (
    SELECT
        code,
        CAST([date] AS DATE) AS trade_date,
        LEAD([close], 1) OVER (
            PARTITION BY code ORDER BY CAST([date] AS DATE)
        ) AS next_close,
        [close] AS curr_close
    FROM kline_weekly
    WHERE is_temporary = 0
),
signals AS (
    SELECT
        t.trade_date,
        CASE
            WHEN t.dif > t.dea AND t.dif > 0 THEN '110'
            WHEN t.dif > t.dea THEN '110_without_dif0'
            ELSE 'OTHER'
        END AS signal_group,
        (f.next_close - f.curr_close) / NULLIF(f.curr_close, 0) AS next_week_return
    FROM td_final t
    LEFT JOIN future_returns f
        ON t.code = f.code AND t.trade_date = f.trade_date
    WHERE t.td_count = 6
      AND f.next_close IS NOT NULL
)
SELECT
    trade_date,
    signal_group,
    next_week_return AS weekly_return
FROM signals
ORDER BY trade_date, signal_group
"""

# =====================================================
# SQL：上证指数周收益率
# =====================================================
INDEX_SQL = """
WITH idx AS (
    SELECT
        CAST([date] AS DATE) AS trade_date,
        [close],
        LEAD([close], 1) OVER (ORDER BY CAST([date] AS DATE)) AS next_close
    FROM kline_weekly
    WHERE code = 'sh.000001'
      AND is_temporary = 0
      AND CAST([date] AS DATE) BETWEEN :start_date AND :end_date
)
SELECT
    trade_date,
    (next_close - [close]) / NULLIF([close], 0) AS weekly_return
FROM idx
WHERE next_close IS NOT NULL
ORDER BY trade_date
"""

# =====================================================
# 统计指标计算
# =====================================================
def calc_stats(weekly_returns, rf=0.02):
    if len(weekly_returns) == 0:
        return {'年化收益率': 0, '年化波动率': 0, '夏普比率': 0, '最大回撤': 0}
    total_return = np.prod(1 + weekly_returns) - 1
    n_weeks = len(weekly_returns)
    annual_return = (1 + total_return) ** (50 / n_weeks) - 1
    weekly_vol = np.std(weekly_returns, ddof=1)
    annual_vol = weekly_vol * np.sqrt(50)
    sharpe = (annual_return - rf) / annual_vol if annual_vol > 0 else 0
    equity = (1 + weekly_returns).cumprod()
    peak = equity.cummax()
    drawdown = (equity - peak) / peak
    max_dd = drawdown.min()
    return {
        '年化收益率': round(annual_return, 4),
        '年化波动率': round(annual_vol, 4),
        '夏普比率': round(sharpe, 4),
        '最大回撤': round(max_dd, 4)
    }

def calc_info_ratio(portfolio_returns, benchmark_returns):
    excess = portfolio_returns.values - benchmark_returns.values
    if len(excess) == 0 or np.std(excess, ddof=1) == 0:
        return 0
    return round(np.mean(excess) / np.std(excess, ddof=1), 4)

# =====================================================
# 主分析函数
# =====================================================
def analyze(start_date, end_date):
    print(f"📅 回测区间: {start_date} ~ {end_date}")
    engine = get_engine()

    with engine.connect() as conn:
        df_signal = pd.read_sql(text(SIGNAL_SQL), conn, params={"start_date": start_date, "end_date": end_date})
        df_index = pd.read_sql(text(INDEX_SQL), conn, params={"start_date": start_date, "end_date": end_date})

    df_weekly = df_signal.groupby(['trade_date', 'signal_group'])['weekly_return'].mean().reset_index()

    pivot = df_weekly.pivot(index='trade_date', columns='signal_group', values='weekly_return').fillna(0)
    pivot = pivot.merge(df_index.set_index('trade_date'), left_index=True, right_index=True, how='left')
    pivot.rename(columns={'weekly_return': 'INDEX'}, inplace=True)
    pivot.fillna(0, inplace=True)

    groups = ['110', '110_without_dif0', 'OTHER', 'INDEX']
    for col in groups:
        if col not in pivot.columns:
            pivot[col] = 0
        pivot[f'{col}_equity'] = (1 + pivot[col]).cumprod()

    stats = {}
    for col in groups:
        if col in pivot.columns:
            stats[col] = calc_stats(pivot[col])
    stats['110']['信息比率'] = calc_info_ratio(pivot['110'], pivot['INDEX'])
    stats['110_without_dif0']['信息比率'] = calc_info_ratio(pivot['110_without_dif0'], pivot['INDEX'])
    stats['OTHER']['信息比率'] = calc_info_ratio(pivot['OTHER'], pivot['INDEX'])

    print("\n📊 统计指标:")
    header = f"{'指标':<14}"
    for g in groups:
        header += f" {g:<14}"
    print(header)
    print("-" * (14 + 14 * len(groups)))
    for metric in ['年化收益率', '年化波动率', '夏普比率', '最大回撤', '信息比率']:
        row = f"{metric:<14}"
        for g in groups:
            val = stats[g].get(metric, 0) if g != 'INDEX' or metric != '信息比率' else 0
            row += f" {val:<14.4f}"
        print(row)

    save_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'results')
    os.makedirs(save_dir, exist_ok=True)
    csv_path = os.path.join(save_dir, f'td110_equity_2_{start_date}_{end_date}.csv')
    pivot.to_csv(csv_path, index=True, encoding='utf-8-sig')
    print(f"\n✅ CSV已保存: {csv_path}")

    plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax1 = plt.subplots(figsize=(16, 8))

    colors = {'110': '#1f77b4', '110_without_dif0': '#2ca02c', 'OTHER': '#ff7f0e', 'INDEX': '#000000'}
    styles = {'110': '-', '110_without_dif0': '-', 'OTHER': '-', 'INDEX': '--'}
    for col in groups:
        if f'{col}_equity' in pivot.columns:
            ax1.plot(pivot.index, pivot[f'{col}_equity'], label=col, color=colors[col], linestyle=styles[col], linewidth=2)

    ax1.set_xlabel('日期')
    ax1.set_ylabel('净值', color='black')
    ax1.tick_params(axis='y', labelcolor='black')
    ax1.legend(loc='upper left')
    ax1.grid(True, alpha=0.3)

    plt.title(f'TD6 信号分组资金效率 v2 ({start_date} ~ {end_date})')
    plt.tight_layout()

    img_path = os.path.join(save_dir, f'td110_equity_2_{start_date}_{end_date}.png')
    plt.savefig(img_path, dpi=150, bbox_inches='tight')
    print(f"✅ 图片已保存: {img_path}")
    plt.show()


# =====================================================
# 命令行入口
# =====================================================
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=str, required=True, help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', type=str, required=True, help='结束日期 YYYY-MM-DD')
    args = parser.parse_args()
    analyze(args.start, args.end)
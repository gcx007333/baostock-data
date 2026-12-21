# analysis/analyze_td_daily_score_v2.py
# -*- coding: utf-8 -*-
"""
TD6 信号按日线方向分组资金效率分析（V2 修正版2）
分组规则：
    基本组   = td_count=6 AND dif>dea
    加分     = 基本组内：down IN (4,6,8) OR up=9
    减分1    = 基本组内：down = 9
    减分2    = 基本组内：up IN (4,5,6)
    中性     = 基本组内：有日线TD但不属于加减分组
    大盘     = 上证指数周收益率

用法：
    python analysis\analyze_td_daily_score_v2.py --start 2023-01-01 --end 2026-04-30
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
# SQL：信号分组（V2修正版2）
# =====================================================
SIGNAL_SQL = """
WITH weekly_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close], dif, dea,
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_weekly WHERE is_temporary = 0 AND CAST([date] AS DATE) BETWEEN :start_date AND :end_date
),
td_raw AS (SELECT *, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up_flag FROM weekly_base),
td_reset AS (SELECT *, CASE WHEN up_flag = 1 THEN 0 ELSE 1 END AS reset_flag FROM td_raw),
td_seq AS (SELECT *, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS seq_id FROM td_reset),
td_final AS (SELECT *, SUM(up_flag) OVER (PARTITION BY code, seq_id ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_count FROM td_seq),
daily_up_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, :start_date) AND CAST([date] AS DATE) <= :end_date
),
daily_up_seq AS (SELECT code, trade_date, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up, CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag FROM daily_up_base),
daily_up_grouped AS (SELECT code, trade_date, up, reset_flag, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id FROM daily_up_seq),
daily_up_count AS (SELECT code, trade_date, SUM(up) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_up_count FROM daily_up_grouped),
daily_down_base AS (
    SELECT code, CAST([date] AS DATE) AS trade_date, [close],
           LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
    FROM kline_daily WHERE CAST([date] AS DATE) >= DATEADD(DAY, -60, :start_date) AND CAST([date] AS DATE) <= :end_date
),
daily_down_seq AS (SELECT code, trade_date, CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS down, CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag FROM daily_down_base),
daily_down_grouped AS (SELECT code, trade_date, down, reset_flag, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id FROM daily_down_seq),
daily_down_count AS (SELECT code, trade_date, SUM(down) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_down_count FROM daily_down_grouped),
future_returns AS (
    SELECT code, CAST([date] AS DATE) AS trade_date,
           (LEAD([close], 1) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) - [close]) / NULLIF([close], 0) AS next_week_return
    FROM kline_weekly WHERE is_temporary = 0
),
base_signals AS (
    SELECT t.code, t.trade_date, u.daily_up_count, d.daily_down_count, f.next_week_return
    FROM td_final t
    LEFT JOIN daily_up_count u ON t.code = u.code AND t.trade_date = u.trade_date
    LEFT JOIN daily_down_count d ON t.code = d.code AND t.trade_date = d.trade_date
    LEFT JOIN future_returns f ON t.code = f.code AND t.trade_date = f.trade_date
    WHERE t.td_count = 6 AND t.dif > t.dea AND f.next_week_return IS NOT NULL AND t.dif > 0 AND t.code NOT LIKE 'sh.000%' AND t.code NOT LIKE 'sz.399%' AND t.code NOT LIKE 'sh.688%'
      AND t.code NOT LIKE 'sz.300%' AND t.code NOT LIKE 'sz.301%' AND t.code NOT LIKE 'sz.302%'
),
all_signals AS (
    SELECT trade_date, 'plus' AS signal_group, next_week_return FROM base_signals
    WHERE (daily_down_count IN (4,6,8)) OR (daily_up_count = 9)
    UNION ALL
    SELECT trade_date, 'minus1' AS signal_group, next_week_return FROM base_signals
    WHERE daily_down_count = 9
    UNION ALL
    SELECT trade_date, 'minus2' AS signal_group, next_week_return FROM base_signals
    WHERE daily_up_count IN (4,5,6)
    UNION ALL
    SELECT trade_date, 'neutral' AS signal_group, next_week_return FROM base_signals
    WHERE NOT ((daily_down_count IN (4,6,8)) OR (daily_up_count = 9))
      AND NOT (daily_down_count = 9)
      AND NOT (daily_up_count IN (4,5,6))
      AND (daily_up_count IS NOT NULL OR daily_down_count IS NOT NULL)
    UNION ALL
    SELECT trade_date, 'base' AS signal_group, next_week_return FROM base_signals
)
SELECT trade_date, signal_group, next_week_return AS weekly_return
FROM all_signals ORDER BY trade_date, signal_group
"""

# =====================================================
# SQL：上证指数周收益率
# =====================================================
INDEX_SQL = """
WITH idx AS (
    SELECT CAST([date] AS DATE) AS trade_date, [close],
           LEAD([close], 1) OVER (ORDER BY CAST([date] AS DATE)) AS next_close
    FROM kline_weekly WHERE code = 'sh.000001' AND is_temporary = 0
      AND CAST([date] AS DATE) BETWEEN :start_date AND :end_date
)
SELECT trade_date, (next_close - [close]) / NULLIF([close], 0) AS weekly_return
FROM idx WHERE next_close IS NOT NULL ORDER BY trade_date
"""

# =====================================================
# 统计指标计算
# =====================================================
def calc_stats(weekly_returns, rf=0.02):
    if len(weekly_returns) == 0:
        return {'年化收益率': 0, '年化波动率': 0, '夏普比率': 0, '最大回撤': 0}
    total_return = np.prod(1 + weekly_returns) - 1
    n_weeks = len(weekly_returns)
    annual_return = (1 + total_return) ** (50 / n_weeks) - 1 if n_weeks > 0 else 0
    weekly_vol = np.std(weekly_returns, ddof=1)
    annual_vol = weekly_vol * np.sqrt(50)
    sharpe = (annual_return - rf) / annual_vol if annual_vol > 0 else 0
    equity = (1 + weekly_returns).cumprod()
    peak = equity.cummax()
    drawdown = (equity - peak) / peak
    max_dd = drawdown.min()
    return {'年化收益率': round(annual_return, 4), '年化波动率': round(annual_vol, 4), '夏普比率': round(sharpe, 4), '最大回撤': round(max_dd, 4)}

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
        plus_counts = df_signal[df_signal['signal_group'] == 'plus'].groupby('trade_date').size()
        print("\n📈 加分信号每周数量统计:")
        print(plus_counts.describe())
        print(f"\n  总周数: {len(plus_counts)}")
        print(f"  总信号数: {plus_counts.sum()}")
        print(f"  平均每周: {plus_counts.mean():.1f} 只")
        print(f"  中位数: {plus_counts.median():.0f} 只")
        print(f"  最大值: {plus_counts.max()} 只")
        print(f"  最小值: {plus_counts.min()} 只")
        print(f"  0只的周数: {(plus_counts == 0).sum()}")
        df_index = pd.read_sql(text(INDEX_SQL), conn, params={"start_date": start_date, "end_date": end_date})

    df_weekly = df_signal.groupby(['trade_date', 'signal_group'])['weekly_return'].mean().reset_index()
    # 调试：打印各分组信号数量
    print("\n🔍 各分组信号总数:")
    print(df_signal.groupby('signal_group').size())
    
    # 调试：打印加分条件的具体分布
    df_debug = df_signal.drop_duplicates(subset=['trade_date', 'signal_group'])
    print("\n🔍 加分组最近5周样本:")
    print(df_debug[df_debug['signal_group'] == 'plus'].tail(5))
    print("\n🔍 中性组最近5周样本:")
    print(df_debug[df_debug['signal_group'] == 'neutral'].tail(5))

    # 英文别名 -> 中文显示
    NAME_MAP = {'plus': '加分', 'minus1': '减分1', 'minus2': '减分2', 'neutral': '中性', 'base': '基本组'}
    df_weekly['signal_group'] = df_weekly['signal_group'].map(NAME_MAP).fillna(df_weekly['signal_group'])

    pivot = df_weekly.pivot(index='trade_date', columns='signal_group', values='weekly_return').fillna(0)
    pivot = pivot.merge(df_index.set_index('trade_date'), left_index=True, right_index=True, how='left')
    pivot.rename(columns={'weekly_return': 'INDEX'}, inplace=True)
    pivot.fillna(0, inplace=True)

    groups = ['加分', '减分1', '减分2', '中性', '基本组', 'INDEX']
    for col in groups:
        if col not in pivot.columns:
            pivot[col] = 0
        pivot[f'{col}_equity'] = (1 + pivot[col]).cumprod()

    stats = {}
    for col in groups:
        stats[col] = calc_stats(pivot[col])
    for col in ['加分', '减分1', '减分2', '中性', '基本组']:
        stats[col]['信息比率'] = calc_info_ratio(pivot[col], pivot['INDEX'])

    print("\n📊 统计指标:")
    header = f"{'指标':<14}" + ''.join(f" {g:<14}" for g in groups)
    print(header); print("-" * len(header))
    for metric in ['年化收益率', '年化波动率', '夏普比率', '最大回撤', '信息比率']:
        print(f"{metric:<14}" + ''.join(f" {stats[g].get(metric, 0):<14.4f}" for g in groups))

    save_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'results')
    os.makedirs(save_dir, exist_ok=True)
    sc, ec = start_date.replace('-', ''), end_date.replace('-', '')
    csv_path = os.path.join(save_dir, f'td_daily_score_v2_{sc}_{ec}.csv')
    pivot.to_csv(csv_path, index=True, encoding='utf-8-sig')
    print(f"\n✅ CSV: {csv_path}")

    plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax1 = plt.subplots(figsize=(16, 8))
    colors = {'加分': '#1f77b4', '减分1': '#ff7f0e', '减分2': '#2ca02c', '中性': '#d62728', '基本组': '#9467bd', 'INDEX': '#000000'}
    styles = {'加分': '-', '减分1': '-', '减分2': '-', '中性': '-', '基本组': '--', 'INDEX': ':'}
    for col in groups:
        if f'{col}_equity' in pivot.columns:
            ax1.plot(pivot.index, pivot[f'{col}_equity'], label=col, color=colors.get(col, '#000000'), linestyle=styles.get(col, '-'), linewidth=2)
    ax1.set_xlabel('日期'); ax1.set_ylabel('净值'); ax1.legend(loc='upper left'); ax1.grid(True, alpha=0.3)
    plt.title(f'TD6 日线方向打分分组 V2 ({start_date} ~ {end_date})')
    plt.tight_layout()
    img_path = os.path.join(save_dir, f'td_daily_score_v2_{sc}_{ec}.png')
    plt.savefig(img_path, dpi=150, bbox_inches='tight')
    print(f"✅ 图片: {img_path}")
    plt.show()

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=str, required=True)
    parser.add_argument('--end', type=str, required=True)
    args = parser.parse_args()
    analyze(args.start, args.end)
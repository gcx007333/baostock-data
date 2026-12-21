# -*- coding: utf-8 -*-
"""
底背离后首次站上均线收益分析脚本（完整版）
用法：
    python analyze_break_ma.py --start 2026-01-01 --end 2026-03-31 --period M --hold 5
    python analyze_break_ma.py --start 2026-01-01 --end 2026-12-31 --period Y --hold 10
说明：
    --period M  按月统计，横轴为月份
    --period Y  按年统计，横轴为年份
    --hold      持仓交易日数
"""

import argparse
import configparser
import os
from datetime import datetime, timedelta, date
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
# 数据库查询函数
# =====================================================
def query_ma_stats(engine, start_date, end_date, hold_days, ma_types=None):
    """对每种均线单独查询，合并结果"""
    if ma_types is None:
        ma_types = ['MA5', 'MA10', 'MA20', 'MA60', 'MA120']
    print(f"  查询均线统计: {start_date} ~ {end_date}, 持有{hold_days}日")
    dfs = []
    for ma in ma_types:
        print(f"    查询 {ma} ...", end='', flush=True)
        ma_col = ma.lower()
        sql = f"""
        WITH
        divergence AS (
            SELECT code, low_date_2nd
            FROM dbo.divergence_signal_history_v2
            WHERE low_date_2nd IS NOT NULL
            GROUP BY code, low_date_2nd
        ),
        kline_ranked AS (
            SELECT code, date, [close],
                ROW_NUMBER() OVER (PARTITION BY code ORDER BY date) AS rn
            FROM kline_daily
            WHERE date >= DATEADD(DAY, -30, :start)
        ),
        first_break AS (
            SELECT d.code, d.low_date_2nd, MIN(k.date) AS break_date, :ma AS ma_type
            FROM divergence d
            JOIN kline_daily k ON d.code = k.code AND k.date > d.low_date_2nd AND k.[close] > k.{ma_col}
            GROUP BY d.code, d.low_date_2nd
        ),
        unique_break AS (
            SELECT code, break_date, MIN(low_date_2nd) AS low_date_2nd, ma_type
            FROM first_break
            WHERE break_date BETWEEN :start AND :end
            GROUP BY code, break_date, ma_type
        ),
        detail AS (
            SELECT u.code, u.break_date, u.ma_type,
                k.[close] AS break_close, k.rn AS break_rn
            FROM unique_break u
            JOIN kline_ranked k ON u.code = k.code AND u.break_date = k.date
        ),
        result AS (
            SELECT d.code, d.ma_type, d.break_date, d.break_close,
                k2.[close] AS end_close,
                (k2.[close] - d.break_close) / NULLIF(d.break_close, 0) AS return_period
            FROM detail d
            LEFT JOIN kline_ranked k2 ON d.code = k2.code AND k2.rn = d.break_rn + :hold
        )
        SELECT ma_type, break_date, return_period
        FROM result
        WHERE return_period IS NOT NULL
        """
        try:
            with engine.connect() as conn:
                df_ma = pd.read_sql(text(sql), conn, params={"start": start_date, "end": end_date, "ma": ma, "hold": hold_days})
            if not df_ma.empty:
                dfs.append(df_ma)
                print(f" 完成，{len(df_ma)} 条")
            else:
                print(" 无数据")
        except Exception as e:
            print(f" 跳过 ({e})")
            continue
    if dfs:
        return pd.concat(dfs, ignore_index=True)
    else:
        return pd.DataFrame()

def get_index_returns(engine, start_date, end_date, period='M'):
    """计算上证指数在周期内的涨跌幅（百分比），同时返回交易日天数"""
    if period == 'M':
        sql = """
        DECLARE @start DATE = :start;
        DECLARE @end DATE = :end;
        WITH monthly_dates AS (
            SELECT 
                YEAR(date) AS yr, MONTH(date) AS mth,
                MIN(date) AS first_date, MAX(date) AS last_date,
                COUNT(DISTINCT date) AS trade_days
            FROM kline_daily
            WHERE code = 'sh.000001' AND date BETWEEN @start AND @end
            GROUP BY YEAR(date), MONTH(date)
        ),
        monthly_vals AS (
            SELECT md.yr, md.mth, md.trade_days,
                   f.[close] AS open_price,
                   l.[close] AS close_price
            FROM monthly_dates md
            JOIN kline_daily f ON f.code = 'sh.000001' AND f.date = md.first_date
            JOIN kline_daily l ON l.code = 'sh.000001' AND l.date = md.last_date
        )
        SELECT yr, mth, trade_days,
               (close_price - open_price) / NULLIF(open_price, 0) AS idx_return
        FROM monthly_vals
        ORDER BY yr, mth
        """
    else:  # Y
        sql = """
        DECLARE @start DATE = :start;
        DECLARE @end DATE = :end;
        WITH yearly_dates AS (
            SELECT 
                YEAR(date) AS yr,
                MIN(date) AS first_date, MAX(date) AS last_date,
                COUNT(DISTINCT date) AS trade_days
            FROM kline_daily
            WHERE code = 'sh.000001' AND date BETWEEN @start AND @end
            GROUP BY YEAR(date)
        ),
        yearly_vals AS (
            SELECT yd.yr, yd.trade_days,
                   f.[close] AS open_price,
                   l.[close] AS close_price
            FROM yearly_dates yd
            JOIN kline_daily f ON f.code = 'sh.000001' AND f.date = yd.first_date
            JOIN kline_daily l ON l.code = 'sh.000001' AND l.date = yd.last_date
        )
        SELECT yr, trade_days,
               (close_price - open_price) / NULLIF(open_price, 0) AS idx_return
        FROM yearly_vals
        ORDER BY yr
        """
    with engine.connect() as conn:
        df = pd.read_sql(text(sql), conn, params={"start": start_date, "end": end_date})
    return df

# =====================================================
# 主分析函数
# =====================================================
def analyze(start_str, end_str, period='M', hold_days=10):
    engine = get_engine()
    start_date = datetime.strptime(start_str, '%Y-%m-%d').date()
    end_date = datetime.strptime(end_str, '%Y-%m-%d').date()

    # 生成周期列表
    if period == 'M':
        periods = []
        cur = start_date.replace(day=1)
        while cur <= end_date:
            next_month = cur + relativedelta(months=1)
            period_end = min(next_month - timedelta(days=1), end_date)
            periods.append((cur.strftime('%Y-%m'), cur, period_end))
            cur = next_month
        period_label = '月份'
    else:
        periods = []
        cur = start_date.replace(month=1, day=1)
        while cur <= end_date:
            year_end = cur.replace(month=12, day=31)
            if year_end > end_date:
                year_end = end_date
            periods.append((str(cur.year), cur, year_end))
            cur = cur.replace(year=cur.year+1)
        period_label = '年份'

    # 查询所有数据，按周期汇总
    all_data = []
    index_data = []
    avg_signal_dict = {}  # 存储每个周期的日均信号数

    for label, p_start, p_end in periods:
        print(f"处理周期: {label} ({p_start} ~ {p_end})")
        df_ma = query_ma_stats(engine, p_start, p_end, hold_days)
        if not df_ma.empty:
            stats = df_ma.groupby('ma_type')['return_period'].agg(['mean', 'count'])
            for ma in ['MA5','MA10','MA20','MA60','MA120']:
                if ma in stats.index:
                    all_data.append({
                        '周期': label,
                        '均线': ma,
                        '平均收益率': stats.loc[ma, 'mean'],
                        '交易次数': stats.loc[ma, 'count'],
                        '胜率': (df_ma[df_ma['ma_type']==ma]['return_period'] > 0).mean()
                    })
        idx_df = get_index_returns(engine, p_start, p_end, period)
        if not idx_df.empty:
            if period == 'M':
                idx_df['周期'] = idx_df.apply(lambda r: f"{int(r['yr'])}-{int(r['mth']):02d}", axis=1)
            else:
                idx_df['周期'] = idx_df['yr'].astype(str)
            index_data.append(idx_df[['周期', 'idx_return', 'trade_days']])
            # 计算日均信号
            total_sig = sum(a['交易次数'] for a in all_data if a['周期'] == label)
            trade_days = idx_df.iloc[0]['trade_days']
            avg_signal_dict[label] = total_sig / trade_days if trade_days else 0
        print(f"  周期 {label} 完成")

    # 构建绘图数据
    df_plot = pd.DataFrame(all_data)
    df_index = pd.concat(index_data) if index_data else pd.DataFrame(columns=['周期', 'idx_return', 'trade_days'])

    order = [p[0] for p in periods]
    df_plot['周期'] = pd.Categorical(df_plot['周期'], categories=order, ordered=True)
    df_plot.sort_values('周期', inplace=True)
    df_plot['累计收益率'] = df_plot.groupby('均线')['平均收益率'].transform(pd.Series.cumsum)

    # 绘图
    plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax1 = plt.subplots(figsize=(16, 8))

    ma_types = ['MA5','MA10','MA20','MA60','MA120']
    colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd']
    x = np.arange(len(order))
    width = 0.15

    # 柱状图：平均收益率
    for i, ma in enumerate(ma_types):
        subset = df_plot[df_plot['均线'] == ma]
        values = [subset[subset['周期'] == p]['平均收益率'].values[0] if p in subset['周期'].values else 0 for p in order]
        ax1.bar(x + i * width, values, width, label=f'{ma} 收益率', color=colors[i], alpha=0.7)

    # 累计收益率折线（左轴）
    for i, ma in enumerate(ma_types):
        subset = df_plot[df_plot['均线'] == ma]
        cum_values = [subset[subset['周期'] == p]['累计收益率'].values[0] if p in subset['周期'].values else None for p in order]
        ax1.plot(x + i * width, cum_values, marker='o', color=colors[i], linewidth=2, label=f'{ma} 累计收益率')

    # 上证指数涨跌幅折线（左轴）
    if not df_index.empty:
        idx_returns = [df_index[df_index['周期'] == p]['idx_return'].values[0] if p in df_index['周期'].values else 0 for p in order]
        ax1.plot(x, idx_returns, marker='s', color='black', linewidth=2, linestyle='--', label='上证指数涨跌幅')

    ax1.set_xlabel(period_label)
    ax1.set_ylabel('收益率（%）', color='black')
    ax1.tick_params(axis='y', labelcolor='black')
    ax1.set_xticks(x + width * 2)
    ax1.set_xticklabels(order, rotation=45)
    ax1.axhline(y=0, color='gray', linestyle='--', linewidth=0.8)

    # 添加日均信号数注释
    y_min, y_max = ax1.get_ylim()
    offset = (y_max - y_min) * 0.08
    for i, label in enumerate(order):
        avg = avg_signal_dict.get(label)
        if avg is not None:
            ax1.text(x[i] + 2 * width, y_min - offset, f"日均{avg:.1f}次",
                     ha='center', va='bottom', fontsize=7, color='gray')

    # 右轴：胜率
    ax2 = ax1.twinx()
    for i, ma in enumerate(ma_types):
        subset = df_plot[df_plot['均线'] == ma]
        win_rates = [subset[subset['周期'] == p]['胜率'].values[0] if p in subset['周期'].values else None for p in order]
        ax2.plot(x + i * width, win_rates, marker='^', linestyle=':', color=colors[i], linewidth=1.5, alpha=0.8, label=f'{ma} 胜率')
    ax2.set_ylabel('胜率', color='gray')
    ax2.tick_params(axis='y', labelcolor='gray')
    ax2.set_ylim(0, 1)

    # 图例定位（根据第一个周期指数涨跌）
    first_idx = df_index[df_index['周期'] == order[0]]['idx_return'].values[0] if not df_index.empty else 0
    legend_loc = 'lower left' if first_idx >= 0 else 'upper left'
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc=legend_loc, fontsize=8)

    plt.title(f'底背离后首次站上均线 持有{hold_days}交易日收益分析')
    plt.tight_layout()
    # 在 plt.show() 前添加保存逻辑
    save_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'results', 'image')
    os.makedirs(save_dir, exist_ok=True)
    filename = f"break_ma_{start_str.replace('-', '')}_{end_str.replace('-', '')}_h{hold_days}.png"
    save_path = os.path.join(save_dir, filename)
    plt.savefig(save_path, dpi=150, bbox_inches='tight')
    print(f"图片已保存到: {save_path}")
    plt.show()

# =====================================================
# 命令行入口
# =====================================================
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=str, required=True, help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', type=str, required=True, help='结束日期 YYYY-MM-DD')
    parser.add_argument('--period', type=str, choices=['M','Y'], default='M', help='统计周期 M=月 Y=年')
    parser.add_argument('--hold', type=int, default=10, help='持仓交易日数')
    args = parser.parse_args()

    analyze(args.start, args.end, args.period, args.hold)
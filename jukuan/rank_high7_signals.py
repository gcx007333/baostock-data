# jukuan/rank_high7_signals.py
# -*- coding: utf-8 -*-
"""
周线高6加分信号排序脚本（日线方向加分 + 负PE优先）
用法：
    python rank_high7_signals.py --date 2026-05-08          # 指定单个周五
    python rank_high7_signals.py                            # 默认最近一个周五
    python rank_high7_signals.py --start 2026-04-03 --end 2026-05-08  # 批量周五区间
输出：
    控制台打印排序摘要，自动导出 CSV 文件
"""

import argparse
import configparser
import os
from datetime import datetime, timedelta, date
import pandas as pd
from sqlalchemy import create_engine, text

# =====================================================
# 配置
# =====================================================
CONFIG = {
    'HIGH6_LOW_PRICE': 0,
    'EXCLUDE_GEB_CHUANG': False,
    'MAX_POSITIONS': 10,
}

def load_config():
    config_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'config.ini')
    config = configparser.ConfigParser()
    config.read(config_path, encoding='utf-8')
    return {
        'host': config.get('sqlserver', 'server'),
        'port': 1433,
        'database': config.get('sqlserver', 'database'),
        'user': config.get('sqlserver', 'username'),
        'password': config.get('sqlserver', 'password')
    }

def get_project_root():
    current_file = os.path.abspath(__file__)
    script_dir = os.path.dirname(current_file)
    project_root = os.path.dirname(script_dir)
    return project_root

def get_engine():
    cfg = load_config()
    return create_engine(
        f"mssql+pymssql://{cfg['user']}:{cfg['password']}@{cfg['host']}:{cfg['port']}/{cfg['database']}",
        connect_args={'autocommit': True}
    )

def read_sql(query, engine):
    return pd.read_sql(query, engine)

def get_latest_friday(engine):
    query = "SELECT MAX(analysis_date) FROM weekly_high7_signal"
    df = read_sql(query, engine)
    if not df.empty and pd.notna(df.iloc[0, 0]):
        return pd.to_datetime(df.iloc[0, 0]).date()
    return None

def process_signal_date(signal_date, engine):
    """处理单个周五，返回加分信号排序后的 DataFrame"""
    signal_str = signal_date.strftime('%Y-%m-%d')
    weekly_start = (signal_date - timedelta(weeks=60)).strftime('%Y-%m-%d')
    daily_start = (signal_date - timedelta(days=60)).strftime('%Y-%m-%d')
    monthly_start = (signal_date - timedelta(days=365)).strftime('%Y-%m-%d')

    #当周的周一日期（用于周线周期计算）
    this_weekly_start = signal_date - timedelta(days=4)
    weekly_query = f"""
        SELECT * 
        FROM kline_weekly
        WHERE date between '{this_weekly_start}' and '{signal_str}' AND is_temporary = 0
    """
    df_weekly_real = read_sql(weekly_query, engine)
    signal_str_real = signal_str
    if not df_weekly_real.empty:
        signal_str_real = df_weekly_real['date'].max()

    gep_filter = ""
    if CONFIG.get('EXCLUDE_GEB_CHUANG', False):
        gep_filter = """
            AND t.code NOT LIKE 'sh.688%'
            AND t.code NOT LIKE 'sz.300%'
            AND t.code NOT LIKE 'sz.301%'
            AND t.code NOT LIKE 'sz.302%'
        """

    sql = f"""
        WITH weekly_base AS (
            SELECT code, CAST([date] AS DATE) AS trade_date, [close], dif, dea,
                   LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
            FROM kline_weekly
            WHERE is_temporary = 0 AND CAST([date] AS DATE) BETWEEN '{weekly_start}' AND '{signal_str_real}'
        ),
        td_raw AS (SELECT *, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up_flag FROM weekly_base),
        td_reset AS (SELECT *, CASE WHEN up_flag = 1 THEN 0 ELSE 1 END AS reset_flag FROM td_raw),
        td_seq AS (SELECT *, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS seq_id FROM td_reset),
        td_final AS (SELECT *, SUM(up_flag) OVER (PARTITION BY code, seq_id ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_count FROM td_seq),

        daily_up_base AS (
            SELECT code, CAST([date] AS DATE) AS trade_date, [close],
                   LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
            FROM kline_daily
            WHERE CAST([date] AS DATE) BETWEEN '{daily_start}' AND '{signal_str_real}'
        ),
        daily_up_seq AS (SELECT code, trade_date, CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up, CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag FROM daily_up_base),
        daily_up_grouped AS (SELECT code, trade_date, up, reset_flag, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id FROM daily_up_seq),
        daily_up_count AS (SELECT code, trade_date, SUM(up) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_up_count FROM daily_up_grouped),

        daily_down_base AS (
            SELECT code, CAST([date] AS DATE) AS trade_date, [close],
                   LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
            FROM kline_daily
            WHERE CAST([date] AS DATE) BETWEEN '{daily_start}' AND '{signal_str_real}'
        ),
        daily_down_seq AS (SELECT code, trade_date, CASE WHEN [close] < prev4_close THEN 1 ELSE 0 END AS down, CASE WHEN [close] < prev4_close THEN 0 ELSE 1 END AS reset_flag FROM daily_down_base),
        daily_down_grouped AS (SELECT code, trade_date, down, reset_flag, SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id FROM daily_down_seq),
        daily_down_count AS (SELECT code, trade_date, SUM(down) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS daily_down_count FROM daily_down_grouped),

        -- ★ 新增：月线向上序列 ★
        weekly_signal_dates AS (
            SELECT DISTINCT code, trade_date
            FROM td_final
            WHERE td_count = 6 AND dif > dea AND dif > 0 AND trade_date = '{signal_str_real}'
        ),
        all_dates AS (
            SELECT code, trade_date, 'week' AS source FROM weekly_signal_dates
            UNION
            SELECT code, CAST([date] AS DATE), 'month' AS source
            FROM kline_monthly
            WHERE CAST([date] AS DATE) BETWEEN '{monthly_start}' AND '{signal_str_real}' AND is_temporary = 0
        ),
        date_map AS (
            SELECT code, trade_date, source,
                   MAX(CASE WHEN source = 'month' THEN trade_date END)
                       OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS last_month_date
            FROM all_dates
        ),
        week_with_month AS (
            SELECT DISTINCT code, trade_date, last_month_date
            FROM date_map
            WHERE source = 'week'
        ),
        monthly_up_base AS (
            SELECT code, CAST([date] AS DATE) AS trade_date, [close],
                   LAG([close], 4) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) AS prev4_close
            FROM kline_monthly
            WHERE CAST([date] AS DATE) BETWEEN '{monthly_start}' AND '{signal_str_real}' AND is_temporary = 0
        ),
        monthly_up_seq AS (
            SELECT code, trade_date,
                   CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up,
                   CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
            FROM monthly_up_base
        ),
        monthly_up_grouped AS (
            SELECT code, trade_date, up, reset_flag,
                   SUM(reset_flag) OVER (PARTITION BY code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq_id
            FROM monthly_up_seq
        ),
        monthly_up_count_all AS (
            SELECT code, trade_date,
                   SUM(up) OVER (PARTITION BY code, td_seq_id ORDER BY trade_date) AS monthly_up_count
            FROM monthly_up_grouped
        ),
        monthly_up_count AS (
            SELECT w.code, w.trade_date, m.monthly_up_count
            FROM week_with_month w
            LEFT JOIN monthly_up_count_all m
                ON w.code = m.code AND w.last_month_date = m.trade_date
        ),

        future_returns AS (
            SELECT code, CAST([date] AS DATE) AS trade_date,
                   (LEAD([close], 1) OVER (PARTITION BY code ORDER BY CAST([date] AS DATE)) - [close]) / NULLIF([close], 0) AS next_week_return
            FROM kline_weekly WHERE is_temporary = 0
        ),

        base_signals AS (
            SELECT t.code, t.trade_date, t.[close], t.dif, t.dea,
                   u.daily_up_count, d.daily_down_count,
                   m.monthly_up_count,
                   f.next_week_return
            FROM td_final t
            LEFT JOIN daily_up_count u ON t.code = u.code AND t.trade_date = u.trade_date
            LEFT JOIN daily_down_count d ON t.code = d.code AND t.trade_date = d.trade_date
            LEFT JOIN monthly_up_count m ON t.code = m.code AND t.trade_date = m.trade_date
            LEFT JOIN future_returns f ON t.code = f.code AND t.trade_date = f.trade_date
            WHERE t.td_count = 6 AND t.dif > t.dea AND t.dif > 0
              AND t.trade_date = '{signal_str_real}'
              {gep_filter}
        ),

        plus_signals AS (
            SELECT *
            FROM base_signals
            --WHERE (daily_down_count IN (4,6,8)) OR (daily_up_count = 9)
        )

        SELECT s.*, k.peTTM, td.days_since_top, sb.code_name
        FROM plus_signals s
        LEFT JOIN dbo.kline_daily k ON s.code = k.code AND k.[date] = '{signal_str_real}'
        LEFT JOIN dbo.top_divergence_snapshot td ON s.code = td.code AND td.analysis_date = '{signal_str_real}'
        LEFT JOIN dbo.stock_basic sb ON s.code = sb.code
        ORDER BY s.code
    """

    df = read_sql(sql, engine)
    if df.empty:
        return pd.DataFrame()

    codes = df['code'].tolist()
    if not codes:
        return pd.DataFrame()
    codes_str = "','".join(codes)

    # 现价
    daily_query = f"""
        SELECT code, [close] AS daily_close
        FROM kline_daily
        WHERE code IN ('{codes_str}') AND [date] = '{signal_str_real}'
    """
    df_daily = read_sql(daily_query, engine)
    daily_map = {}
    if not df_daily.empty:
        for _, row in df_daily.iterrows():
            daily_map[row['code']] = row['daily_close']
    df['curr_price'] = df['code'].map(daily_map)

    # 本周涨幅
    prev_friday = signal_date - timedelta(days=7)
    prev_monday = prev_friday - timedelta(days=4)
    prev_weekly_query = f"""
        SELECT * 
        FROM kline_weekly
        WHERE date between '{prev_monday}' and '{prev_friday}' AND is_temporary = 0
    """
    df_prev_weekly = read_sql(prev_weekly_query, engine)
    prev_friday_real = prev_friday
    if not df_prev_weekly.empty:
        prev_friday_real = df_prev_weekly['date'].max()

    weekly_price_query = f"""
        SELECT code,
               MAX(CASE WHEN [date] = '{signal_str_real}' THEN [close] END) AS this_close,
               MAX(CASE WHEN [date] = '{prev_friday_real}' THEN [close] END) AS prev_close
        FROM kline_weekly
        WHERE code IN ('{codes_str}')
          AND is_temporary = 0
          AND [date] IN ('{signal_str_real}', '{prev_friday_real}')
        GROUP BY code
    """
    df_weekly = read_sql(weekly_price_query, engine)
    if not df_weekly.empty:
        def calc_gain(row):
            this_c = row['this_close']
            prev_c = row['prev_close']
            if pd.notna(this_c) and pd.notna(prev_c) and prev_c != 0:
                return (this_c - prev_c) / prev_c
            return None
        df_weekly['calc_gain'] = df_weekly.apply(calc_gain, axis=1)
        gain_map = dict(zip(df_weekly['code'], df_weekly['calc_gain']))
        df['prev_weekly_gain'] = df['code'].map(gain_map)

    # 排序：负PE优先
    df = df.copy()
    df['pe_valid'] = df['peTTM'].apply(lambda x: 0 if pd.notna(x) and x > 0 else 1)
    df['pe_sort'] = df.apply(
        lambda row: row['peTTM'] if row['pe_valid'] == 0
        else (-abs(row['peTTM']) if pd.notna(row['peTTM']) else -99999),
        axis=1
    )
    df.sort_values(['pe_valid', 'pe_sort'], ascending=[False, True], inplace=True)
    df.reset_index(drop=True, inplace=True)

    # 日线TD：加分四组 + 减分1组 + 其他
    df['daily_td'] = df.apply(
        lambda r: f"高{int(r['daily_up_count'])}" if pd.notna(r['daily_up_count']) # and r['daily_up_count'] == 9
        else (f"低{int(r['daily_down_count'])}" if pd.notna(r['daily_down_count']) # and r['daily_down_count'] in (4, 6, 8, 9)
        else "其他"),
        axis=1
    )

    # ★ 新增：月线TD ★
    df['monthly_td'] = df.apply(
        lambda r: f"月高{int(r['monthly_up_count'])}" if pd.notna(r['monthly_up_count']) # and r['monthly_up_count'] in (5, 6)
        else "其他",
        axis=1
    )

    # 顶背离
    df['top_div'] = df['days_since_top'].apply(
        lambda x: f"{int(x)}天" if pd.notna(x) and x >= 0 else "无"
    )

    return df

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', type=str, help='单个周五日期 (YYYY-MM-DD)')
    parser.add_argument('--start', type=str, help='起始周五日期 (YYYY-MM-DD)')
    parser.add_argument('--end', type=str, help='结束周五日期 (YYYY-MM-DD)')
    args = parser.parse_args()

    engine = get_engine()

    advices_dir = os.path.join(get_project_root(), 'results', 'advices')
    os.makedirs(advices_dir, exist_ok=True)

    if args.start and args.end:
        start_date = pd.to_datetime(args.start).date()
        end_date = pd.to_datetime(args.end).date()
        fridays = []
        d = start_date
        while d <= end_date:
            if d.weekday() == 4:
                fridays.append(d)
            d += timedelta(days=1)
        if not fridays:
            print("区间内无周五")
            engine.dispose()
            return
        csv_name = os.path.join(advices_dir, f"high6_plus_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.csv")
    else:
        if args.date:
            target = pd.to_datetime(args.date).date()
        else:
            target = get_latest_friday(engine)
            if target is None:
                print("无可用信号，请指定日期")
                engine.dispose()
                return
        if target.weekday() != 4:
            target = target + timedelta(days=(4 - target.weekday()))
        fridays = [target]
        csv_name = os.path.join(advices_dir, f"high6_plus_{target.strftime('%Y-%m-%d')}.csv")

    all_frames = []
    for fri in fridays:
        print(f"📅 处理周五 {fri.strftime('%Y-%m-%d')} ...")
        df_week = process_signal_date(fri, engine)
        if not df_week.empty:
            all_frames.append(df_week)
            print(f"  候选数: {len(df_week)}")
            print("\n" + "="*150)
            print(f"{'代码':<14} {'名称':<10} {'现价':<8} {'PE':<8} {'本周涨幅':<10} {'日线TD':<8} {'月线TD':<8} {'顶背离':<8}")
            print("-"*150)
            for _, r in df_week.head(100).iterrows():
                price = r['curr_price'] if pd.notna(r['curr_price']) else 0.0
                pe = r['peTTM'] if pd.notna(r['peTTM']) else 'N/A'
                gain = r['prev_weekly_gain']
                gain_str = f"{gain*100:.2f}%" if pd.notna(gain) else "N/A"
                print(f"{r['code']:<14} {r['code_name']:<10} {price:<8.2f} "
                      f"{pe:<8} {gain_str:<10} {r['daily_td']:<8} {r['monthly_td']:<8} {r['top_div']:<8}")
            print("="*150 + "\n")
        else:
            print("  无候选")
    engine.dispose()

    if not all_frames:
        print("没有符合条件的信号")
        return

    df_all = pd.concat(all_frames, ignore_index=True)
    df_all.to_csv(csv_name, index=False, encoding='utf-8-sig')
    print(f"\n✅ 结果已导出至 {csv_name}")

if __name__ == '__main__':
    main()
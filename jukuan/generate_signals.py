#jukuan/generate_signals.py
# -*- coding: utf-8 -*-
"""
每日信号生成脚本（Python 版）
用法：python generate_signals.py --start 2026-03-02 [--end 2026-03-05]
"""
"""
================================================================================
每日信号生成脚本 (Python 版) - generate_signals.py
================================================================================

【功能概述】
从本地 SQL Server 数据库读取日线/周线原始数据，计算：
    1. 顶背离快照信号 -> 写入 dbo.top_divergence_snapshot
    2. 底背离信号（含质量评分、追高过滤指标、周线共振、顶背离冷却扣分等） -> 写入 dbo.divergence_signal_history_v2
完全替代原 T‑SQL 存储过程 (usp_TopDivergence_Update_V6 与 usp_Divergence_Signal_Update_V2)，
解决标量子查询绑定失效导致的部分字段为 NULL 的问题，并统一日期类型处理。

【命令行参数】
    --start YYYY-MM-DD   : 起始日期（必填时指定）
    --end YYYY-MM-DD     : 结束日期，可选；若不提供则仅处理 start 当天
    不带参数             : 自动处理 kline_daily 中最近一个交易日（以上证指数 sh.000001 为准）

【用法示例】
    cd D:\projects\Baostock-data\jukuan
    python generate_signals.py                           # 处理最新交易日
    python generate_signals.py --start 2026-02-27        # 处理单日
    python generate_signals.py --start 2026-02-27 --end 2026-03-05  # 处理区间（所有交易日）

【依赖数据表（读取）】
    - kline_daily                : 日线原始数据（含 open, high, low, close, volume, dif, dea, macd, ma20, ma60）
    - kline_weekly               : 周线数据（用于周线共振计算）
    - daily_money_flow           : 5日资金流向（net_inflow_5d）
    - daily_ret_20d              : 20日收益率（本脚本实际未使用，保留供扩展）
    - stock_basic                : 股票代码与名称
    - stock_sector_mapping       : 行业板块信息（sector_type='industry'）

【输出表（写入）】
    - dbo.top_divergence_snapshot        : 顶背离快照（若当日已有数据则先删除再插入）
    - dbo.divergence_signal_history_v2   : 底背离信号历史（同样覆盖更新）

【核心计算逻辑】
    1. 顶背离判定：
       - 识别日线金叉区间，寻找每个区间的最高价及对应的 DIF 值
       - 比较相邻两个区间：价格创新高但 DIF 未创新高 → 顶背离
       - 计算综合得分（金叉间隔、价格涨幅、DIF 下降趋势），标记冷却起始日期
    2. 底背离判定与质量评分：
       - 识别日线死叉区间，寻找区间最低收盘价及对应的 DIF 值
       - 相邻区间比较：价格新低但 DIF 未新低 → 底背离
       - 评分维度（满分80分）：
           * DIF 位置 (0~15)
           * 金叉强度 (0~10，未金叉固定5分)
           * 量价配合 (2~10，含量比、阳线、下影线)
           * 死叉间隔 (1~10)
           * 均线位置 (0~5)
           * 背离幅度 (2~10)
           * 资金流向 (0~10)
           * DIF 拐头 (0~10)
       - 风险计数：DIF 深度、跌破MA60、未金叉、缩量、资金流出
    3. 追高过滤指标（直接在 Python 中计算并写入表）：
       - 3日涨幅、5日涨幅、距20日高点距离、RSI(6)、前一日涨幅
    4. 周线共振标志：
       - 严格共振：MA5 上穿 MA10*0.99，且 DIF 上升、DEA 未下降
       - 宽松共振：MA5 上穿 MA10，其他条件同严格
    5. 顶背离冷却扣分：
       - 基于交易日数（使用 kline_daily 中 sh.000001 的日期计数）
       - ≤10 个交易日：-99999（强制拒绝买入）
       - 11~30 个交易日：线性衰减扣分（基础分 -40 或 -25）
       - >30 个交易日：0
    6. 其他辅助字段：
       - 距金叉天数、金叉后涨幅、MACD 死叉标志、信号阶段（等待/即将/已金叉）

【配置文件】
    数据库连接信息从 ../src/config.ini 读取（sqlserver 节）：
        server = 192.168.xx.xx
        database = BaoStockData
        username = sa
        password = xxx

【版本历史】
    - 2026.04 初始版本：迁移存储过程至 Python，消除 NULL 字段问题，完善评分与过滤逻辑。
    - 2026.04 修复：日期类型统一、周线共振空值处理、顶背离表列移除、评分对齐原存储过程。

================================================================================
"""
import os
import sys
import argparse
import configparser
from datetime import datetime, timedelta, date

import numpy as np
import pandas as pd
import pymssql
from sqlalchemy import create_engine

# 消除 fillna 的 FutureWarning
pd.set_option('future.no_silent_downcasting', True)

# =====================================================
# 配置
# =====================================================
def load_config():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(script_dir, '..', 'src', 'config.ini')
    if not os.path.exists(config_path):
        print(f"错误：配置文件不存在 {config_path}")
        sys.exit(1)
    config = configparser.ConfigParser()
    config.read(config_path, encoding='utf-8')
    return {
        'host': config.get('sqlserver', 'server'),
        'port': 1433,
        'database': config.get('sqlserver', 'database'),
        'user': config.get('sqlserver', 'username'),
        'password': config.get('sqlserver', 'password')
    }

CONFIG = load_config()
ENGINE = create_engine(
    f"mssql+pymssql://{CONFIG['user']}:{CONFIG['password']}@{CONFIG['host']}:{CONFIG['port']}/{CONFIG['database']}"
)

TOP_DIV_COOLDOWN_DAYS = 10
TOP_DIV_DECAY_DAYS = 20
TOP_DIV_PENALTY_NORMAL = -25
TOP_DIV_PENALTY_STRONG = -40

# =====================================================
# 工具函数
# =====================================================
def read_sql(query):
    return pd.read_sql(query, ENGINE)

def get_latest_trade_date():
    df = read_sql("SELECT MAX(date) AS latest_date FROM kline_daily WHERE code = 'sh.000001'")
    return df['latest_date'].iloc[0]

def delete_existing_records(table_name, analysis_date):
    conn = pymssql.connect(
        server=CONFIG['host'], port=CONFIG['port'], database=CONFIG['database'],
        user=CONFIG['user'], password=CONFIG['password'], charset='utf8'
    )
    cursor = conn.cursor()
    cursor.execute(f"DELETE FROM {table_name} WHERE analysis_date = %s", (analysis_date,))
    conn.commit()
    conn.close()

def as_date(d):
    """将任意日期类型强制转换为 datetime.date"""
    if d is None or pd.isna(d):
        return None
    return pd.to_datetime(d).date()

def extract_short_code(code):
    """从 sh.xxxxxx 或 sz.xxxxxx 中提取6位数字代码"""
    if '.' in code:
        return code.split('.')[1]
    return code[-6:] if len(code) >= 6 else code

# =====================================================
# 顶背离计算
# =====================================================
def compute_top_divergence(analysis_date):
    analysis_date = as_date(analysis_date)
    start_date = analysis_date - timedelta(days=180)

    query = f"""
    SELECT code, date, [close], high, dif, dea
    FROM kline_daily
    WHERE date BETWEEN '{start_date}' AND '{analysis_date}'
      AND dif IS NOT NULL AND dea IS NOT NULL
      AND code NOT LIKE 'sh.688%%' AND code NOT LIKE 'sz.300%%' AND code NOT LIKE 'sz.399%%'
    ORDER BY code, date
    """
    df = read_sql(query)
    if df.empty:
        return pd.DataFrame()

    df['date'] = pd.to_datetime(df['date'])

    # 获取行业信息
    sector_info = read_sql("SELECT code, sector_name FROM stock_sector_mapping WHERE sector_type = 'industry'")

    results = []
    total = df['code'].nunique()
    processed = 0
    for code, group in df.groupby('code'):
        processed += 1
        if processed % 100 == 0:
            print(f"    顶背离进度: {processed}/{total}")

        group = group.sort_values('date').reset_index(drop=True)
        group['is_bull'] = (group['dif'] > group['dea']).astype(int)
        group['prev_is_bull'] = group['is_bull'].shift(1)
        group['is_golden_cross'] = ((group['prev_is_bull'] == 0) & (group['is_bull'] == 1)).astype(int)
        group['is_death_cross'] = ((group['prev_is_bull'] == 1) & (group['is_bull'] == 0)).astype(int)

        golden_crosses = group[group['is_golden_cross'] == 1][['date']].copy()
        if len(golden_crosses) < 2:
            continue
        golden_crosses['golden_seq'] = range(1, len(golden_crosses) + 1)
        golden_crosses.columns = ['golden_date', 'golden_seq']

        death_crosses = group[group['is_death_cross'] == 1][['date']].copy()
        if death_crosses.empty:
            continue

        band_highs = []
        for i in range(len(golden_crosses)):
            start = golden_crosses.iloc[i]['golden_date']
            end_series = death_crosses[death_crosses['date'] > start]['date']
            end = end_series.min() if not end_series.empty else group['date'].max()
            band = group[(group['date'] >= start) & (group['date'] <= end)]
            if not band.empty:
                max_idx = band['high'].idxmax()
                band_highs.append({
                    'golden_date': as_date(start),
                    'high_date': as_date(band.loc[max_idx, 'date']),
                    'high_price': band.loc[max_idx, 'high'],
                    'high_dif': band.loc[max_idx, 'dif']
                })

        if len(band_highs) < 2:
            continue

        band_df = pd.DataFrame(band_highs).sort_values('golden_date')
        band_df['band_rank'] = range(len(band_df), 0, -1)
        latest = band_df[band_df['band_rank'] == 1].iloc[0]
        prev_candidates = band_df[band_df['band_rank'].isin([2, 3])]

        for _, prev in prev_candidates.iterrows():
            if latest['high_price'] > prev['high_price'] and latest['high_dif'] < prev['high_dif']:
                golden_interval_days = (as_date(latest['golden_date']) - as_date(prev['golden_date'])).days
                price_rise_pct = (latest['high_price'] - prev['high_price']) / prev['high_price'] * 100

                score_golden = 10 if golden_interval_days >= 40 else (8 if golden_interval_days >= 25 else (6 if golden_interval_days >= 15 else (3 if golden_interval_days >= 8 else 1)))
                score_price = 10 if price_rise_pct >= 50 else (8 if price_rise_pct >= 30 else (6 if price_rise_pct >= 15 else (4 if price_rise_pct >= 5 else 2)))

                curr_row = group[group['date'] == pd.Timestamp(analysis_date)]
                if not curr_row.empty:
                    curr_dif = curr_row['dif'].values[0]
                    prev_difs = group[group['date'] < pd.Timestamp(analysis_date)].tail(2)['dif'].values
                    if len(prev_difs) == 2:
                        if curr_dif < prev_difs[0] and prev_difs[0] < prev_difs[1]:
                            score_dif = 10
                        elif curr_dif < prev_difs[0]:
                            score_dif = 5
                        else:
                            score_dif = 0
                    else:
                        score_dif = 0
                else:
                    score_dif = 0

                total_score = score_golden + score_price + score_dif
                days_since_top = (analysis_date - as_date(latest['high_date'])).days
                is_new = 1 if as_date(latest['high_date']) == analysis_date else 0

                # 获取行业
                short_code = extract_short_code(code)
                sector_row = sector_info[sector_info['code'] == short_code]
                sector_name = sector_row['sector_name'].values[0] if not sector_row.empty else None

                results.append({
                    'analysis_date': analysis_date,
                    'code': code,
                    'curr_price': curr_row['close'].values[0] if not curr_row.empty else None,
                    'has_top_divergence': 1,
                    'top_divergence_score': total_score,
                    'days_since_top': days_since_top,
                    'is_new_top_divergence': is_new,
                    'latest_golden_date': as_date(latest['golden_date']),
                    'prev_golden_date': as_date(prev['golden_date']),
                    'second_high_date': as_date(latest['high_date']),
                    'first_high_date': as_date(prev['high_date']),
                    'sector_name': sector_name
                })
                break

    result_df = pd.DataFrame(results)
    if not result_df.empty:
        stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic")
        result_df = result_df.merge(stock_info, left_on='code', right_on='code_with_prefix', how='left')
        result_df.drop(columns=['code_with_prefix'], inplace=True)
    return result_df

# =====================================================
# 底背离信号计算
# =====================================================
def compute_divergence_signal(analysis_date):
    analysis_date = as_date(analysis_date)
    start_date = analysis_date - timedelta(days=180)

    df_daily = read_sql(f"""
        SELECT code, date, [open], high, low, [close], volume, dif, dea, macd, ma20, ma60
        FROM kline_daily
        WHERE date BETWEEN '{start_date}' AND '{analysis_date}'
          AND dif IS NOT NULL AND dea IS NOT NULL
        ORDER BY code, date
    """)
    if df_daily.empty:
        return pd.DataFrame()
    df_daily['date'] = pd.to_datetime(df_daily['date'])

    money_flow = read_sql(f"SELECT code, net_inflow_5d FROM daily_money_flow WHERE date = '{analysis_date}'")
    df_weekly = read_sql(f"""
        WITH latest_week AS (
            SELECT code, MAX(date) AS max_date FROM kline_weekly WHERE date <= '{analysis_date}' GROUP BY code
        )
        SELECT w.code, w.ma5, w.ma10, w.dif, w.dea,
               LAG(w.ma5) OVER (PARTITION BY w.code ORDER BY w.date) AS prev_ma5,
               LAG(w.ma10) OVER (PARTITION BY w.code ORDER BY w.date) AS prev_ma10,
               LAG(w.dif) OVER (PARTITION BY w.code ORDER BY w.date) AS prev_dif,
               LAG(w.dea) OVER (PARTITION BY w.code ORDER BY w.date) AS prev_dea
        FROM kline_weekly w INNER JOIN latest_week l ON w.code = l.code AND w.date = l.max_date
    """)
    if not df_weekly.empty:
        for col in ['prev_ma5', 'prev_ma10', 'prev_dif', 'prev_dea', 'dif', 'dea', 'ma5', 'ma10']:
            if col in df_weekly.columns:
                df_weekly[col] = df_weekly[col].fillna(0)

        df_weekly['weekly_golden_strict'] = (
            (df_weekly['ma5'] >= df_weekly['ma10'] * 0.99) & 
            (df_weekly['prev_ma5'] < df_weekly['prev_ma10'] * 0.99) &
            (df_weekly['dif'] > df_weekly['prev_dif']) &
            (df_weekly['dea'] <= df_weekly['prev_dea'])
        ).astype(int)

        df_weekly['weekly_golden_loose'] = (
            (df_weekly['ma5'] >= df_weekly['ma10']) & 
            (df_weekly['prev_ma5'] < df_weekly['prev_ma10']) &
            (df_weekly['dif'] > df_weekly['prev_dif']) &
            (df_weekly['dea'] <= df_weekly['prev_dea'])
        ).astype(int)

    top_div = read_sql(f"SELECT * FROM top_divergence_snapshot WHERE analysis_date = '{analysis_date}'")
    stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic")
    sector_info = read_sql("SELECT code, sector_name FROM stock_sector_mapping WHERE sector_type = 'industry'")

    results = []
    total = df_daily['code'].nunique()
    processed = 0
    for code, group in df_daily.groupby('code'):
        processed += 1
        if processed % 100 == 0:
            print(f"    底背离进度: {processed}/{total}")
        if code.startswith('sh.688') or code.startswith('sz.300') or code.startswith('sz.399'):
            continue

        group = group.sort_values('date').reset_index(drop=True)
        latest_idx = group[group['date'] == pd.Timestamp(analysis_date)].index
        if len(latest_idx) == 0:
            continue
        idx = latest_idx[0]
        latest = group.iloc[idx]

        # 计算金叉死叉（用于后续底背离区间和信号阶段）
        group['is_bull'] = (group['dif'] > group['dea']).astype(int)
        group['prev_is_bull'] = group['is_bull'].shift(1)
        group['is_golden_cross'] = ((group['prev_is_bull'] == 0) & (group['is_bull'] == 1)).astype(int)
        group['is_death_cross'] = ((group['prev_is_bull'] == 1) & (group['is_bull'] == 0)).astype(int)

        # 获取前一日和前两日的dif/volume（用于评分）
        prev_dif = group.iloc[idx-1]['dif'] if idx >= 1 else 0
        prev_dif_2 = group.iloc[idx-2]['dif'] if idx >= 2 else 0
        volume_5d_ago = group.iloc[idx-5]['volume'] if idx >= 5 else None
        volume_ratio = (latest['volume'] / volume_5d_ago) if volume_5d_ago and volume_5d_ago > 0 else 1.0

        # 判断当前是否金叉
        is_golden_now = latest['dif'] > latest['dea']

        # 底背离区间计算
        death_crosses = group[group['is_death_cross'] == 1][['date', 'close', 'dif']].copy()
        if len(death_crosses) < 2:
            continue
        death_crosses.columns = ['death_date', 'death_close', 'death_dif']

        band_lows = []
        for i in range(len(death_crosses)-1):
            start = death_crosses.iloc[i]['death_date']
            end = death_crosses.iloc[i+1]['death_date']
            band = group[(group['date'] >= start) & (group['date'] < end)]
            if not band.empty:
                min_idx = band['close'].idxmin()
                band_lows.append({
                    'death_date': as_date(start),
                    'low_date': as_date(band.loc[min_idx, 'date']),
                    'low_close': band.loc[min_idx, 'close'],
                    'low_dif': band.loc[min_idx, 'dif']
                })
        if len(band_lows) < 2:
            continue

        band_df = pd.DataFrame(band_lows).sort_values('death_date')
        latest_band = band_df.iloc[-1]
        prev_band = band_df.iloc[-2]
        if latest_band['low_close'] >= prev_band['low_close'] or latest_band['low_dif'] <= prev_band['low_dif']:
            continue

        death_interval_days = (as_date(latest_band['death_date']) - as_date(prev_band['death_date'])).days
        dif_rise_pct = (latest_band['low_dif'] - prev_band['low_dif']) / abs(prev_band['low_dif']) * 100 if prev_band['low_dif'] < 0 else 0

        # ---------- 评分（与存储过程一致） ----------
        # 1. DIF位置
        if latest['dif'] >= 0:
            score_dif_pos = 15
        elif latest['dif'] >= -0.15:
            score_dif_pos = 12
        elif latest['dif'] >= -0.30:
            score_dif_pos = 9
        elif latest['dif'] >= -0.50:
            score_dif_pos = 5
        else:
            score_dif_pos = 0

        # 2. 金叉强度
        if is_golden_now:
            dif_rise = latest['dif'] - prev_dif
            if dif_rise > 0.05:
                score_golden = 10
            elif dif_rise > 0.02:
                score_golden = 7
            elif dif_rise > 0:
                score_golden = 4
            else:
                score_golden = 0
        else:
            score_golden = 5

        # 3. 量价配合
        is_positive = 1 if latest['close'] > latest['open'] else 0
        lower_shadow = (latest['close'] - latest['low']) / (latest['high'] - latest['low']) if latest['high'] > latest['low'] else 0.5
        if is_golden_now:
            if volume_ratio > 1.5 and is_positive:
                score_volume = 10
            elif volume_ratio > 1.2:
                score_volume = 7
            elif volume_ratio > 0.8 and lower_shadow > 0.5:
                score_volume = 6
            elif volume_ratio < 0.6 and is_positive:
                score_volume = 5
            else:
                score_volume = 2
        else:
            score_volume = 2

        # 4. 死叉间隔
        if death_interval_days >= 40:
            score_band = 10
        elif death_interval_days >= 25:
            score_band = 8
        elif death_interval_days >= 15:
            score_band = 6
        elif death_interval_days >= 8:
            score_band = 3
        else:
            score_band = 1

        # 5. 均线位置
        if latest['close'] > latest['ma20'] and latest['ma20'] > latest['ma60']:
            score_ma = 5
        elif latest['close'] > latest['ma20']:
            score_ma = 4
        elif latest['close'] > latest['ma60']:
            score_ma = 2
        else:
            score_ma = 0

        # 6. 背离幅度
        if dif_rise_pct >= 50:
            score_div_amp = 10
        elif dif_rise_pct >= 30:
            score_div_amp = 8
        elif dif_rise_pct >= 15:
            score_div_amp = 6
        elif dif_rise_pct >= 5:
            score_div_amp = 4
        else:
            score_div_amp = 2

        # 7. 资金流向
        mf_row = money_flow[money_flow['code'] == code]
        net_inflow_5d = mf_row['net_inflow_5d'].values[0] if not mf_row.empty else 0
        if net_inflow_5d > 50000000:
            score_money = 10
        elif net_inflow_5d > 20000000:
            score_money = 7
        elif net_inflow_5d > 0:
            score_money = 4
        elif net_inflow_5d > -10000000:
            score_money = 2
        else:
            score_money = 0

        # 8. DIF拐头
        if idx >= 2:
            if latest['dif'] > prev_dif and prev_dif > prev_dif_2:
                score_turning = 10
            elif latest['dif'] > prev_dif:
                score_turning = 5
            else:
                score_turning = 0
        else:
            score_turning = 0

        total_score = (score_dif_pos + score_golden + score_volume + score_band +
                       score_ma + score_div_amp + score_money + score_turning)

        # 风险计数
        risk_count = 0
        if latest['dif'] < -0.50: risk_count += 1
        if latest['close'] < latest['ma60']: risk_count += 1
        if not is_golden_now and latest['dif'] < latest['dea']: risk_count += 1
        if volume_ratio < 0.5 and not is_positive: risk_count += 1
        if net_inflow_5d < -20000000: risk_count += 1

        # ---------- 追高过滤指标 ----------
        close_series = group['close']
        gain_3d = (close_series.iloc[-1] - close_series.iloc[-4]) / close_series.iloc[-4] if len(close_series) >= 4 and close_series.iloc[-4] != 0 else None
        gain_5d = (close_series.iloc[-1] - close_series.iloc[-6]) / close_series.iloc[-6] if len(close_series) >= 6 and close_series.iloc[-6] != 0 else None
        dist_20d_high = ((group['high'].iloc[-20:].max() - latest['close']) / group['high'].iloc[-20:].max()) if len(group) >= 20 else None

        if len(close_series) >= 7:
            diff = close_series.diff()
            gain = diff.clip(lower=0)
            loss = -diff.clip(upper=0)
            avg_gain = gain.rolling(6).mean().iloc[-1]
            avg_loss = loss.rolling(6).mean().iloc[-1]
            rsi6 = 100 if pd.isna(avg_loss) or avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
        else:
            rsi6 = None

        prev_daily_gain = (latest['close'] - latest['open']) / latest['open'] if latest['open'] != 0 else None

        # 周线共振
        wr = df_weekly[df_weekly['code'] == code] if not df_weekly.empty else pd.DataFrame()
        weekly_strict = int(wr['weekly_golden_strict'].values[0]) if not wr.empty else 0
        weekly_loose = int(wr['weekly_golden_loose'].values[0]) if not wr.empty else 0

        # 顶背离冷却扣分
        td = top_div[top_div['code'] == code] if not top_div.empty else pd.DataFrame()
        days_since = None
        cooling_penalty = 0
        if not td.empty:
            second_high_date = td.iloc[0]['second_high_date']
            if pd.notna(second_high_date):
                days_since = (analysis_date - as_date(second_high_date)).days
                if days_since <= TOP_DIV_COOLDOWN_DAYS:
                    cooling_penalty = -99999
                elif days_since <= TOP_DIV_COOLDOWN_DAYS + TOP_DIV_DECAY_DAYS:
                    base = TOP_DIV_PENALTY_STRONG if td.iloc[0]['top_divergence_score'] >= 20 else TOP_DIV_PENALTY_NORMAL
                    decay = 1.0 - (days_since - TOP_DIV_COOLDOWN_DAYS) / TOP_DIV_DECAY_DAYS
                    cooling_penalty = base * decay

        # 日线MACD死叉
        is_death_cross_today = 0
        if idx >= 1:
            prev_row = group.iloc[idx-1]
            if latest['dif'] < latest['dea'] and prev_row['dif'] >= prev_row['dea']:
                is_death_cross_today = 1

        # 信号阶段
        if is_golden_now:
            signal_phase = '已金叉'
        elif idx >= 1:
            prev_row = group.iloc[idx-1]
            if (latest['dif'] >= latest['dea'] - abs(latest['dea'])*0.01) and (prev_row['dif'] < prev_row['dea'] - abs(prev_row['dea'])*0.01):
                signal_phase = '即将金叉'
            else:
                signal_phase = '等待金叉'
        else:
            signal_phase = '等待金叉'

        # 股票名称
        code_name = stock_info[stock_info['code_with_prefix'] == code]['code_name'].values[0] if not stock_info[stock_info['code_with_prefix'] == code].empty else None

        # 金叉信息
        golden_dates = group[group['is_golden_cross'] == 1]['date']
        last_golden_date = golden_dates.max() if not golden_dates.empty else None
        days_since_golden = (analysis_date - as_date(last_golden_date)).days if last_golden_date else None

        rise_since_golden_pct = None
        if last_golden_date is not None:
            golden_row = group[group['date'] == last_golden_date]
            if not golden_row.empty:
                golden_close = golden_row.iloc[0]['close']
                if golden_close != 0:
                    rise_since_golden_pct = (latest['close'] - golden_close) / golden_close * 100

        # 行业
        short_code = extract_short_code(code)
        sector_row = sector_info[sector_info['code'] == short_code]
        sector_name = sector_row['sector_name'].values[0] if not sector_row.empty else None

        # 均线位置文字
        if latest['close'] > latest['ma20'] and latest['ma20'] > latest['ma60']:
            ma_position = '多头排列'
        elif latest['close'] > latest['ma20']:
            ma_position = '站上MA20'
        elif latest['close'] > latest['ma60']:
            ma_position = '站上MA60'
        else:
            ma_position = '均线下方'

        results.append({
            'analysis_date': analysis_date,
            'code': code,
            'code_name': code_name,
            'sector_name': sector_name,
            'signal_phase': signal_phase,
            'total_score_core': total_score,
            'quality_grade': 'A级' if total_score >= 55 else ('B级' if total_score >= 40 else 'C级'),
            'risk_count': risk_count,
            'curr_price': latest['close'],
            'curr_dif': latest['dif'],
            'curr_dea': latest['dea'],
            'last_golden_date': as_date(last_golden_date) if last_golden_date else None,
            'days_since_golden': days_since_golden,
            'rise_since_golden_pct': rise_since_golden_pct,
            'ma_position': ma_position,
            'net_inflow_5d_wan': net_inflow_5d / 10000.0,
            'gain_3d': gain_3d,
            'gain_5d': gain_5d,
            'dist_20d_high': dist_20d_high,
            'rsi6': rsi6,
            'weekly_golden_strict': weekly_strict,
            'weekly_golden_loose': weekly_loose,
            'top_div_days_since': days_since,
            'top_div_cooling_penalty': cooling_penalty,
            'prev_daily_gain': prev_daily_gain,
            'is_daily_macd_death_cross': is_death_cross_today
        })

    return pd.DataFrame(results)
# =====================================================
# 主流程
# =====================================================
def process_date(analysis_date):
    analysis_date = as_date(analysis_date)
    print(f"[{datetime.now().strftime('%H:%M:%S')}] 开始处理 {analysis_date}...")

    print("  - 计算顶背离...")
    df_top = compute_top_divergence(analysis_date)
    if not df_top.empty:
        # 移除顶背离表中不存在的 sector_name 列
        if 'sector_name' in df_top.columns:
            df_top = df_top.drop(columns=['sector_name'])
        delete_existing_records('dbo.top_divergence_snapshot', analysis_date)
        df_top.to_sql('top_divergence_snapshot', ENGINE, if_exists='append', index=False, schema='dbo')
        print(f"    写入 {len(df_top)} 条顶背离记录")
    else:
        print("    无顶背离信号")

    print("  - 计算底背离信号...")
    df_div = compute_divergence_signal(analysis_date)
    if not df_div.empty:
        delete_existing_records('dbo.divergence_signal_history_v2', analysis_date)
        df_div.to_sql('divergence_signal_history_v2', ENGINE, if_exists='append', index=False, schema='dbo')
        print(f"    写入 {len(df_div)} 条底背离记录")
    else:
        print("    无底背离信号")

    print(f"[{datetime.now().strftime('%H:%M:%S')}] {analysis_date} 处理完成。\n")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=str)
    parser.add_argument('--end', type=str)
    args = parser.parse_args()

    if args.start:
        start_date = pd.to_datetime(args.start).date()
        end_date = pd.to_datetime(args.end).date() if args.end else start_date
        dates_df = read_sql(f"""
            SELECT DISTINCT date FROM kline_daily 
            WHERE code = 'sh.000001' AND date BETWEEN '{start_date}' AND '{end_date}' ORDER BY date
        """)
        dates = dates_df['date'].tolist()
        print(f"将处理 {len(dates)} 个交易日: {dates[0]} 至 {dates[-1]}")
    else:
        dates = [get_latest_trade_date()]
        print(f"未指定日期，将处理最近交易日: {dates[0]}")

    for d in dates:
        process_date(d)

    print("全部完成。")

if __name__ == '__main__':
    main()
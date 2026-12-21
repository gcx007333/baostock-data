# -*- coding: utf-8 -*-
"""
每日信号生成脚本（并行计算 + 主进程统一写入，彻底解决死锁）
用法：python generate_signals_parallel.py --start 2026-03-02 [--end 2026-03-05] [--workers 4]
"""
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
    # cd D:\projects\Baostock-data\jukuan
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
# -*- coding: utf-8 -*-
"""
每日信号生成脚本（并行计算 + 主进程统一写入，事务安全，进度动态刷新）
用法：python generate_signals_parallel.py --start 2026-03-02 [--end 2026-03-05] [--workers 4]

支持日志输出：主进程日志写入 results/logs/generate_signals.log，
每个子进程日志写入 results/logs/generate_signals_pid{pid}.log。
"""

# -*- coding: utf-8 -*-
"""
每日信号生成脚本（并行计算 + 主进程统一写入）
用法：python generate_signals_parallel.py --start 2026-03-02 [--end 2026-03-05] [--workers 4]
"""

import os
import sys
import argparse
import configparser
import time
from datetime import datetime, timedelta, date
from multiprocessing import Pool, cpu_count
import traceback
import logging

import numpy as np
import pandas as pd
import pymssql
from sqlalchemy import create_engine, text

pd.set_option('future.no_silent_downcasting', True)

# =====================================================
# 项目路径与日志配置
# =====================================================
def get_project_root():
    current_file = os.path.abspath(__file__)
    script_dir = os.path.dirname(current_file)
    project_root = os.path.dirname(script_dir)
    return project_root

log_dir = os.path.join(get_project_root(), 'results', 'logs')
os.makedirs(log_dir, exist_ok=True)

def setup_logger(process_id=None):
    if process_id is None:
        logger_name = 'main_logger'
        log_file = os.path.join(log_dir, 'generate_signals.log')
        console_output = True
    else:
        logger_name = f'logger_pid{process_id}'
        log_file = os.path.join(log_dir, f'generate_signals_pid{process_id}.log')
        console_output = False

    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.INFO)
    if logger.hasHandlers():
        logger.handlers.clear()

    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(processName)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if console_output:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger

main_logger = None

# =====================================================
# 常量
# =====================================================
TOP_DIV_COOLDOWN_DAYS = 10
TOP_DIV_DECAY_DAYS = 20
TOP_DIV_PENALTY_NORMAL = -25
TOP_DIV_PENALTY_STRONG = -40

# =====================================================
# 数据库工具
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

def read_sql(query, engine):
    return pd.read_sql(query, engine)

def as_date(d):
    if d is None or pd.isna(d):
        return None
    return pd.to_datetime(d).date()

def extract_short_code(code):
    if '.' in code:
        return code.split('.')[1]
    return code[-6:] if len(code) >= 6 else code

# =====================================================
# 顶背离计算
# =====================================================
def compute_top_divergence_parallel(analysis_date, engine, logger):
    analysis_date = as_date(analysis_date)
    start_date = analysis_date - timedelta(days=180)
    query = f"""
    SELECT code, date, [close], high, dif, dea
    FROM kline_daily
    WHERE date BETWEEN '{start_date}' AND '{analysis_date}'
      AND dif IS NOT NULL AND dea IS NOT NULL
    ORDER BY code, date
    """
    df = read_sql(query, engine)
    if df.empty:
        return pd.DataFrame()
    df['date'] = pd.to_datetime(df['date'])

    pid = os.getpid()
    total_codes = df['code'].nunique()
    processed = 0
    top_signals = 0
    results = []

    for code, group in df.groupby('code'):
        processed += 1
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
                    'first_high_date': as_date(prev['high_date'])
                })
                top_signals += 1
                break

        if processed % 200 == 0:
            logger.info(f"顶背离处理进度: {processed}/{total_codes} 股票 | 已发现: {top_signals}")

    logger.info(f"顶背离计算完成，共处理 {total_codes} 只股票，发现 {top_signals} 个信号")
    result_df = pd.DataFrame(results)
    if not result_df.empty:
        stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic", engine)
        result_df = result_df.merge(stock_info, left_on='code', right_on='code_with_prefix', how='left')
        result_df.drop(columns=['code_with_prefix'], inplace=True)
    return result_df

# =====================================================
# 单日期处理函数
# =====================================================
# =====================================================
# 单日期处理函数（底背离逻辑已更新为提前触发版本）
# =====================================================
def process_single_date(analysis_date):
    pid = os.getpid()
    logger = setup_logger(pid)
    
    try:
        logger.info(f"开始处理 {analysis_date}...")
        engine = get_engine()
        analysis_date = as_date(analysis_date)
        start_time = datetime.now()

        # ---- 1. 获取日线数据 ----
        start_date = analysis_date - timedelta(days=180)
        logger.info(f"读取日线数据，日期范围 {start_date} ~ {analysis_date}")
        query = f"""
            SELECT code, date, [open], high, low, [close], volume, dif, dea, macd, ma20, ma60
            FROM kline_daily
            WHERE date BETWEEN '{start_date}' AND '{analysis_date}'
              AND dif IS NOT NULL AND dea IS NOT NULL
            ORDER BY code, date
        """
        df_daily = read_sql(query, engine)
        if df_daily.empty:
            logger.warning(f"无日线数据，跳过 {analysis_date}")
            engine.dispose()
            return analysis_date, pd.DataFrame(), pd.DataFrame()
        logger.info(f"日线数据行数: {len(df_daily)}")

        df_daily['date'] = pd.to_datetime(df_daily['date'])
        df_daily = df_daily[~df_daily['code'].str.startswith(('sz.399'))]

        # ---- 2. 辅助数据 ----
        logger.info("读取辅助数据...")
        money_flow = read_sql(f"SELECT code, net_inflow_5d FROM daily_money_flow WHERE date = '{analysis_date}'", engine)
        df_weekly = read_sql(f"""
            WITH week_with_lag_all AS (
                SELECT 
                    code, date, ma5, ma10, dif, dea,
                    [open], high, low, [close],
                    LAG(ma5) OVER (PARTITION BY code ORDER BY date) AS prev_ma5,
                    LAG(ma10) OVER (PARTITION BY code ORDER BY date) AS prev_ma10,
                    LAG(dif) OVER (PARTITION BY code ORDER BY date) AS prev_dif,
                    LAG(dea) OVER (PARTITION BY code ORDER BY date) AS prev_dea,
                    LAG([open]) OVER (PARTITION BY code ORDER BY date) AS prev_open,
                    LAG([close]) OVER (PARTITION BY code ORDER BY date) AS prev_close
                FROM kline_weekly
                WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
            ),
            latest_week AS (
                SELECT code, MAX(date) AS max_date
                FROM week_with_lag_all
                WHERE date <= '{analysis_date}'
                GROUP BY code
            )
            SELECT w.*
            FROM week_with_lag_all w
            INNER JOIN latest_week l ON w.code = l.code AND w.date = l.max_date
        """, engine)

        ret_20d = read_sql(f"SELECT code, ret_20d FROM daily_ret_20d WHERE date = '{analysis_date}'", engine)
        index_ret_sh_vals = ret_20d[ret_20d['code'] == 'sh.000001']['ret_20d'].values
        index_ret_sz_vals = ret_20d[ret_20d['code'] == 'sz.399001']['ret_20d'].values
        index_ret_sh = index_ret_sh_vals[0] if len(index_ret_sh_vals) > 0 else 0
        index_ret_sz = index_ret_sz_vals[0] if len(index_ret_sz_vals) > 0 else 0
        ret_20d_dict = ret_20d.set_index('code')['ret_20d'].to_dict()

        # 计算周线共振
        if not df_weekly.empty:
            for col in ['prev_ma5', 'prev_ma10', 'prev_dif', 'prev_dea', 'prev_open', 'prev_close']:
                if col in df_weekly.columns:
                    df_weekly[col] = df_weekly[col].fillna(0)

            strict_cross = (df_weekly['ma5'] >= df_weekly['ma10'] * 0.99) & (df_weekly['prev_ma5'] < df_weekly['prev_ma10'] * 0.99)
            loose_cross = (
                ((df_weekly['ma5'] >= df_weekly['ma10']) & (df_weekly['prev_ma5'] < df_weekly['prev_ma10'])) |
                ((df_weekly['ma5'] >= df_weekly['ma10'] * 1.01) & (df_weekly['prev_ma5'] < df_weekly['prev_ma10'] * 1.01)) |
                ((df_weekly['ma5'] >= df_weekly['ma10'] * 1.02) & (df_weekly['prev_ma5'] < df_weekly['prev_ma10'] * 1.02))
            )

            macd_death_risk = (df_weekly['dif'] <= df_weekly['prev_dif']) & (df_weekly['dea'] >= df_weekly['prev_dea'])
            irregular_wave = ((df_weekly['high'] - df_weekly['low']) / df_weekly['close'] > 0.1) & (df_weekly['open'] > df_weekly['close'])
            continuous_fall = (df_weekly['prev_open'] < df_weekly['prev_close']) & (df_weekly['open'] < df_weekly['close']) & (df_weekly['close'] < df_weekly['prev_close'])
            under_ma5 = df_weekly['close'] < df_weekly['ma5'] * 0.99
            cheap = df_weekly['close'] < 4

            stock_ret = df_weekly['code'].map(ret_20d_dict).fillna(0)
            index_ret = df_weekly['code'].apply(lambda x: index_ret_sh if x.startswith('sh.') else (index_ret_sz if x.startswith('sz.') else 0))
            beat_index = stock_ret > index_ret

            base_conditions = (~macd_death_risk) & (~irregular_wave) & (~continuous_fall) & (~under_ma5) & (~cheap) & beat_index
            df_weekly['weekly_golden_strict'] = (strict_cross & base_conditions).astype(int)
            df_weekly['weekly_golden_loose'] = (loose_cross & base_conditions).astype(int)

        top_div = read_sql(f"SELECT * FROM top_divergence_snapshot WHERE analysis_date = '{analysis_date}'", engine)
        stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic", engine)
        sector_info = read_sql("SELECT code, sector_name FROM stock_sector_mapping WHERE sector_type = 'industry'", engine)

        # ---- 3. 底背离计算（先获取历史背离信号，用于延续） ----
        logger.info("读取历史底背离信号...")
        prev_signals_df = read_sql(f"""
            SELECT ds.code, ds.low_date_2nd, ds.low_price_2nd, ds.low_dif_2nd,
                   ds.death_date_2nd, ds.low_date_1st, ds.low_price_1st, ds.low_dif_1st,
                   ds.death_date_1st, ds.prev_golden_date, ds.death_interval_days,
                   ds.total_score_core, ds.quality_grade, ds.risk_count,
                   ds.low_1st_start, ds.low_1st_end, ds.low_2nd_start, ds.low_2nd_end
            FROM divergence_signal_history_v2 ds
            INNER JOIN (
                SELECT code, MAX(analysis_date) AS last_date
                FROM divergence_signal_history_v2
                WHERE analysis_date < '{analysis_date}'
                GROUP BY code
            ) last_sig ON ds.code = last_sig.code AND ds.analysis_date = last_sig.last_date
        """, engine)
        prev_signal_dict = {}
        if not prev_signals_df.empty:
            for _, ps_row in prev_signals_df.iterrows():
                prev_signal_dict[ps_row['code']] = ps_row.to_dict()
        logger.info(f"历史背离记录: {len(prev_signal_dict)} 条")

        def find_low_bounds(group, low_date, max_date=None):
            """
            根据低点当天的 DIF/DEA 关系和是否死叉/金叉，确定低点所在的区间边界。
            
            参数:
                group: 至少包含 date, dif, dea, is_golden_cross, is_death_cross 的 DataFrame，已按日期排序并重置索引
                low_date: 低点日期 (Timestamp 或 date)
                max_date: 向右搜索的最大日期，避免未来函数
            
            返回:
                (left_bound, right_bound) 两个 Timestamp，可能为 NaT 表示缺失
            """
            # 定位低点所在行
            low_idx = group[group['date'] == pd.Timestamp(low_date)].index
            if len(low_idx) == 0:
                return pd.NaT, pd.NaT
            low_idx = low_idx[0]
            low_row = group.iloc[low_idx]

            is_golden = low_row['dif'] > low_row['dea']          # 金叉区间
            is_cross_golden = low_row.get('is_golden_cross') == 1   # 当天恰好是金叉
            is_cross_death  = low_row.get('is_death_cross') == 1    # 当天恰好是死叉

            if 'is_golden_cross' not in group.columns or 'is_death_cross' not in group.columns:
                return pd.NaT, pd.NaT

            if is_golden:
                # ────── 低点在金叉区间 ──────
                if is_cross_golden:
                    # 起点 = 当天
                    left_bound = group.loc[low_idx, 'date']
                else:
                    # 起点 = 左侧第一个金叉日
                    left_mask = (group.index < low_idx) & (group['is_golden_cross'] == 1)
                    left_bound = group.loc[left_mask, 'date'].max() if left_mask.any() else pd.NaT

                # 终点 = 右侧第一个死叉日的 前一个交易日
                right_mask = (group.index > low_idx) & (group['is_death_cross'] == 1)
                if max_date is not None:
                    right_mask &= (group['date'] <= max_date)
                if right_mask.any():
                    # 找到右侧第一个死叉在 group 中的位置
                    death_idx = group.loc[right_mask].index.min()
                    # 死叉日的前一个交易日
                    if death_idx > 0:
                        right_bound = group.loc[death_idx - 1, 'date']
                    else:
                        right_bound = pd.NaT
                else:
                    right_bound = pd.NaT
            else:
                # ────── 低点在死叉区间 ──────
                if is_cross_death:
                    # 起点 = 当天
                    left_bound = group.loc[low_idx, 'date']
                else:
                    # 起点 = 左侧第一个死叉日
                    left_mask = (group.index < low_idx) & (group['is_death_cross'] == 1)
                    left_bound = group.loc[left_mask, 'date'].max() if left_mask.any() else pd.NaT

                # 终点 = 右侧第一个金叉日的 前一个交易日
                right_mask = (group.index > low_idx) & (group['is_golden_cross'] == 1)
                if max_date is not None:
                    right_mask &= (group['date'] <= max_date)
                if right_mask.any():
                    golden_idx = group.loc[right_mask].index.min()
                    if golden_idx > 0:
                        right_bound = group.loc[golden_idx - 1, 'date']
                    else:
                        right_bound = pd.NaT
                else:
                    right_bound = pd.NaT

            # 保证返回的是 Timestamp 或 NaT
            if pd.isna(left_bound):
                left_bound = pd.NaT
            if pd.isna(right_bound):
                right_bound = pd.NaT

            return left_bound, right_bound

        # ---- 公共函数：根据当天数据构建完整信号字典 ----
        def build_signal_dict(code, group, idx, latest, divergence_fields):
            """
            根据当天数据构建完整的信号字典。
            divergence_fields: dict，包含底背离关键字段（low_date_2nd等），
                               若为新背离，从band中提取；若为延续，从旧信号传入。
            """
            # 重新计算动态指标（基于当天group）
            is_golden_now = latest['dif'] > latest['dea']
            prev_dif = group.iloc[idx-1]['dif'] if idx >= 1 else 0
            prev_dif_2 = group.iloc[idx-2]['dif'] if idx >= 2 else 0
            volume_5d_ago = group.iloc[idx-5]['volume'] if idx >= 5 else None
            volume_ratio = (latest['volume'] / volume_5d_ago) if volume_5d_ago and volume_5d_ago > 0 else 1.0
            is_positive = 1 if latest['close'] > latest['open'] else 0
            lower_shadow = (latest['close'] - latest['low']) / (latest['high'] - latest['low']) if latest['high'] > latest['low'] else 0.5

            # 评分
            if latest['dif'] >= 0: score_dif_pos = 15
            elif latest['dif'] >= -0.15: score_dif_pos = 12
            elif latest['dif'] >= -0.30: score_dif_pos = 9
            elif latest['dif'] >= -0.50: score_dif_pos = 5
            else: score_dif_pos = 0

            if is_golden_now:
                dif_rise = latest['dif'] - prev_dif
                if dif_rise > 0.05: score_golden = 10
                elif dif_rise > 0.02: score_golden = 7
                elif dif_rise > 0: score_golden = 4
                else: score_golden = 0
            else: score_golden = 5

            if is_golden_now:
                if volume_ratio > 1.5 and is_positive: score_volume = 10
                elif volume_ratio > 1.2: score_volume = 7
                elif volume_ratio > 0.8 and lower_shadow > 0.5: score_volume = 6
                elif volume_ratio < 0.6 and is_positive: score_volume = 5
                else: score_volume = 2
            else: score_volume = 2

            death_interval_days = divergence_fields.get('death_interval_days', 0) or 0
            if death_interval_days >= 40: score_band = 10
            elif death_interval_days >= 25: score_band = 8
            elif death_interval_days >= 15: score_band = 6
            elif death_interval_days >= 8: score_band = 3
            else: score_band = 1

            if latest['close'] > latest['ma20'] and latest['ma20'] > latest['ma60']: score_ma = 5
            elif latest['close'] > latest['ma20']: score_ma = 4
            elif latest['close'] > latest['ma60']: score_ma = 2
            else: score_ma = 0

            # 背离幅度从 divergence_fields 中计算（新背离时会传入，延续时用旧值）
            if 'dif_rise_pct' in divergence_fields and divergence_fields['dif_rise_pct'] is not None:
                dif_rise_pct = divergence_fields['dif_rise_pct']
            else:
                dif_rise_pct = 0
            if dif_rise_pct >= 50: score_div_amp = 10
            elif dif_rise_pct >= 30: score_div_amp = 8
            elif dif_rise_pct >= 15: score_div_amp = 6
            elif dif_rise_pct >= 5: score_div_amp = 4
            else: score_div_amp = 2

            mf_row = money_flow[money_flow['code'] == code]
            net_inflow_5d = mf_row['net_inflow_5d'].values[0] if not mf_row.empty and len(mf_row['net_inflow_5d'].values) > 0 else 0
            if net_inflow_5d > 50000000: score_money = 10
            elif net_inflow_5d > 20000000: score_money = 7
            elif net_inflow_5d > 0: score_money = 4
            elif net_inflow_5d > -10000000: score_money = 2
            else: score_money = 0

            if idx >= 2:
                if latest['dif'] > prev_dif and prev_dif > prev_dif_2: score_turning = 10
                elif latest['dif'] > prev_dif: score_turning = 5
                else: score_turning = 0
            else: score_turning = 0

            total_score = (score_dif_pos + score_golden + score_volume + score_band +
                           score_ma + score_div_amp + score_money + score_turning)

            # 风险计数
            risk_count = 0
            if latest['dif'] < -0.50: risk_count += 1
            if latest['close'] < latest['ma60']: risk_count += 1
            if not is_golden_now and latest['dif'] < latest['dea']: risk_count += 1
            if volume_ratio < 0.5 and not is_positive: risk_count += 1
            if net_inflow_5d < -20000000: risk_count += 1

            # 追高指标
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
            else: rsi6 = None

            prev_daily_gain = (latest['close'] - latest['open']) / latest['open'] if latest['open'] != 0 else None

            # 周线共振、顶背离冷却
            wr = df_weekly[df_weekly['code'] == code] if not df_weekly.empty else pd.DataFrame()
            weekly_strict = int(wr['weekly_golden_strict'].values[0]) if not wr.empty else 0
            weekly_loose = int(wr['weekly_golden_loose'].values[0]) if not wr.empty else 0

            td = top_div[top_div['code'] == code] if not top_div.empty else pd.DataFrame()
            cooling_penalty = 0
            if not td.empty:
                second_high_date = td.iloc[0]['second_high_date']
                if pd.notna(second_high_date):
                    days_since = (analysis_date - as_date(second_high_date)).days
                    if days_since <= TOP_DIV_COOLDOWN_DAYS:
                        cooling_penalty = -99999
                    elif days_since <= TOP_DIV_COOLDOWN_DAYS + TOP_DIV_DECAY_DAYS:
                        top_score = td.iloc[0]['top_divergence_score'] if 'top_divergence_score' in td.columns else 0
                        base = TOP_DIV_PENALTY_STRONG if top_score >= 20 else TOP_DIV_PENALTY_NORMAL
                        decay = 1.0 - (days_since - TOP_DIV_COOLDOWN_DAYS) / TOP_DIV_DECAY_DAYS
                        cooling_penalty = base * decay

            is_death_cross_today = 0
            if idx >= 1:
                prev_row = group.iloc[idx-1]
                if latest['dif'] < latest['dea'] and prev_row['dif'] >= prev_row['dea']:
                    is_death_cross_today = 1

            if is_golden_now: signal_phase = '已金叉'
            elif idx >= 1:
                prev_row = group.iloc[idx-1]
                if (latest['dif'] >= latest['dea'] - abs(latest['dea'])*0.01) and (prev_row['dif'] < prev_row['dea'] - abs(prev_row['dea'])*0.01):
                    signal_phase = '即将金叉'
                else: signal_phase = '等待金叉'
            else: signal_phase = '等待金叉'

            code_name = stock_info[stock_info['code_with_prefix'] == code]['code_name'].values[0] if not stock_info[stock_info['code_with_prefix'] == code].empty else None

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

            short_code = extract_short_code(code)
            sector_row = sector_info[sector_info['code'] == short_code]
            sector_name = sector_row['sector_name'].values[0] if not sector_row.empty else None

            if latest['close'] > latest['ma20'] and latest['ma20'] > latest['ma60']: ma_position = '多头排列'
            elif latest['close'] > latest['ma20']: ma_position = '站上MA20'
            elif latest['close'] > latest['ma60']: ma_position = '站上MA60'
            else: ma_position = '均线下方'

            return {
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
                'top_div_days_since': None,
                'top_div_cooling_penalty': cooling_penalty,
                'prev_daily_gain': prev_daily_gain,
                'score_dif_pos': score_dif_pos,
                'score_golden': score_golden,
                'score_volume': score_volume,
                'score_band': score_band,
                'score_ma': score_ma,
                'score_div_amp': score_div_amp,
                'score_money': score_money,
                'score_turning': score_turning,
                'risk_dif_deep': 1 if latest['dif'] < -0.50 else 0,
                'risk_below_ma60': 1 if latest['close'] < latest['ma60'] else 0,
                'risk_no_golden': 1 if (not is_golden_now and latest['dif'] < latest['dea']) else 0,
                'risk_volume_shrink': 1 if (volume_ratio < 0.5 and not is_positive) else 0,
                'risk_money_outflow': 1 if net_inflow_5d < -20000000 else 0,
                'is_daily_macd_death_cross': is_death_cross_today,
                # 底背离字段直接使用传入的字典
                'low_1st_start': divergence_fields.get('low_1st_start'),
                'low_1st_end': divergence_fields.get('low_1st_end'),
                'low_2nd_start': divergence_fields.get('low_2nd_start'),
                'low_2nd_end': divergence_fields.get('low_2nd_end'),
                'death_date_1st': divergence_fields.get('death_date_1st'),
                'death_date_2nd': divergence_fields.get('death_date_2nd'),
                'low_date_1st': divergence_fields.get('low_date_1st'),
                'low_price_1st': divergence_fields.get('low_price_1st'),
                'low_dif_1st': divergence_fields.get('low_dif_1st'),
                'low_date_2nd': divergence_fields.get('low_date_2nd'),
                'low_price_2nd': divergence_fields.get('low_price_2nd'),
                'low_dif_2nd': divergence_fields.get('low_dif_2nd'),
                'prev_golden_date': divergence_fields.get('prev_golden_date'),
                'death_interval_days': divergence_fields.get('death_interval_days'),
            }

        # ---- 底背离判定函数（提前触发版） ----
        def compute_stock_signal(group):
            code = group.iloc[0]['code']
            # 确保日期排序
            group = group.sort_values('date').reset_index(drop=True)
            idx = group[group['date'] == pd.Timestamp(analysis_date)].index
            if len(idx) == 0:
                return None
            idx = idx[0]
            latest = group.iloc[idx]

            # 标记金叉死叉（确保列存在）
            if 'is_death_cross' not in group.columns:
                group['is_bull'] = (group['dif'] > group['dea']).astype(int)
                group['prev_is_bull'] = group['is_bull'].shift(1)
                group['is_golden_cross'] = ((group['prev_is_bull'] == 0) & (group['is_bull'] == 1)).astype(int)
                group['is_death_cross'] = ((group['prev_is_bull'] == 1) & (group['is_bull'] == 0)).astype(int)

            # 判断信号日是否是死叉
            is_death_today = bool(group['is_death_cross'].iloc[idx] == 1)

            # 获取所有死叉日期
            death_crosses = group[group['is_death_cross'] == 1][['date', 'close', 'dif']].copy()
            if len(death_crosses) < 1:
                return None
            death_crosses.columns = ['death_date', 'death_close', 'death_dif']

            if is_death_today:
                # 情形1：信号日是死叉，需要至少两个死叉才能找到上一个完整死叉区间
                if len(death_crosses) < 2:
                    return None

                # 上一个死叉日（倒数第二个死叉）
                prev_death_date = death_crosses.iloc[-2]['death_date']
                # 区间：[prev_death_date, 信号日前一天] （不含信号日）
                mask = (group['date'] >= prev_death_date) & (group['date'] < pd.Timestamp(analysis_date))
                band = group[mask]
                if band.empty:
                    return None

                # 取区间内的最低点（第一低点）
                min_idx = band['close'].idxmin()
                lowA_close = band.loc[min_idx, 'close']
                lowA_dif = band.loc[min_idx, 'dif']

                # 比较信号日与第一低点
                if latest['close'] < lowA_close and latest['dif'] > lowA_dif:
                    # 新背离成立
                    death_date_1st = as_date(prev_death_date)
                    death_date_2nd = as_date(analysis_date)
                    death_interval_days = (death_date_2nd - death_date_1st).days

                    golden_dates = group[group['is_golden_cross'] == 1]['date']
                    golden_between = golden_dates[(golden_dates >= prev_death_date) & (golden_dates <= pd.Timestamp(analysis_date))].max()
                    prev_golden_date = as_date(golden_between) if not pd.isna(golden_between) else None

                    dif_rise_pct = (latest['dif'] - lowA_dif) / abs(lowA_dif) * 100 if lowA_dif < 0 else 0

                    # 计算区间边界字段
                    low_1st_date = band.loc[min_idx, 'date']
                    low_2nd_date = pd.Timestamp(analysis_date)

                    left1, right1 = find_low_bounds(group, low_1st_date, max_date=pd.Timestamp(analysis_date))
                    left2, right2 = find_low_bounds(group, low_2nd_date, max_date=pd.Timestamp(analysis_date))

                    divergence_fields = {
                        'death_date_1st': death_date_1st,
                        'death_date_2nd': death_date_2nd,
                        'death_interval_days': death_interval_days,
                        'low_date_1st': as_date(low_1st_date),
                        'low_price_1st': round(lowA_close, 2),
                        'low_dif_1st': round(lowA_dif, 4),
                        'low_date_2nd': analysis_date,
                        'low_price_2nd': round(latest['close'], 2),
                        'low_dif_2nd': round(latest['dif'], 4),
                        'prev_golden_date': prev_golden_date,
                        'dif_rise_pct': dif_rise_pct,
                        'low_1st_start': as_date(left1) if not pd.isna(left1) else None,
                        'low_1st_end':   as_date(right1) if not pd.isna(right1) else None,
                        'low_2nd_start': as_date(left2) if not pd.isna(left2) else None,
                        'low_2nd_end':   as_date(right2) if not pd.isna(right2) else None,
                    }
                    return divergence_fields
                else:
                    return None
            else:
                # 情形2：信号日不是死叉
                if len(death_crosses) < 1:
                    return None
                last_death_date = death_crosses.iloc[-1]['death_date']
                mask_since = (group['date'] >= last_death_date) & (group['date'] <= pd.Timestamp(analysis_date))
                band_since = group[mask_since]
                if band_since.empty:
                    return None
                min_close_since = band_since['close'].min()
                if latest['close'] > min_close_since:
                    return None
                if len(death_crosses) < 2:
                    return None
                prev_death_date = death_crosses.iloc[-2]['death_date']
                mask_prev = (group['date'] >= prev_death_date) & (group['date'] < last_death_date)
                band_prev = group[mask_prev]
                if band_prev.empty:
                    return None
                min_idx_prev = band_prev['close'].idxmin()
                lowA_close = band_prev.loc[min_idx_prev, 'close']
                lowA_dif = band_prev.loc[min_idx_prev, 'dif']

                if latest['close'] < lowA_close and latest['dif'] > lowA_dif:
                    # 新背离成立
                    death_date_1st = as_date(last_death_date)
                    death_interval_days = None
                    golden_dates = group[group['is_golden_cross'] == 1]['date']
                    golden_between = golden_dates[(golden_dates >= prev_death_date) & (golden_dates <= pd.Timestamp(analysis_date))].max()
                    prev_golden_date = as_date(golden_between) if not pd.isna(golden_between) else None
                    dif_rise_pct = (latest['dif'] - lowA_dif) / abs(lowA_dif) * 100 if lowA_dif < 0 else 0
                    
                    # ---------- 计算 low_1st 和 low_2nd 的区间边界 ----------
                    low_1st_date = band_prev.loc[min_idx_prev, 'date']
                    low_2nd_date = pd.Timestamp(analysis_date)

                    left1, right1 = find_low_bounds(group, low_1st_date, max_date=pd.Timestamp(analysis_date))
                    left2, right2 = find_low_bounds(group, low_2nd_date, max_date=pd.Timestamp(analysis_date))

                    low_1st_start = as_date(left1) if not pd.isna(left1) else None
                    low_1st_end   = as_date(right1) if not pd.isna(right1) else None
                    low_2nd_start = as_date(left2) if not pd.isna(left2) else None
                    low_2nd_end   = as_date(right2) if not pd.isna(right2) else None

                    divergence_fields = {
                        'death_date_1st': death_date_1st,
                        'death_date_2nd': None,
                        'death_interval_days': death_interval_days,
                        'low_date_1st': as_date(band_prev.loc[min_idx_prev, 'date']),
                        'low_price_1st': round(lowA_close, 2),
                        'low_dif_1st': round(lowA_dif, 4),
                        'low_date_2nd': analysis_date,
                        'low_price_2nd': round(latest['close'], 2),
                        'low_dif_2nd': round(latest['dif'], 4),
                        'prev_golden_date': prev_golden_date,
                        'dif_rise_pct': dif_rise_pct,
                        'low_1st_start': low_1st_start,
                        'low_1st_end': low_1st_end,
                        'low_2nd_start': low_2nd_start,
                        'low_2nd_end': low_2nd_end,
                    }

                    return divergence_fields
                else:
                    return None

        # ---- 主循环 ----
        results = []
        groups = list(df_daily.groupby('code'))
        total_stocks = len(groups)
        signal_count = 0
        for idx, (code, group) in enumerate(groups, 1):
            try:
                group = group.sort_values('date').reset_index(drop=True)
                day_idx = group[group['date'] == pd.Timestamp(analysis_date)].index
                if len(day_idx) == 0:
                    continue
                day_idx = day_idx[0]
                latest = group.iloc[day_idx]

                # 提前计算金叉死叉列（延续信号也需要）
                group['is_bull'] = (group['dif'] > group['dea']).astype(int)
                group['prev_is_bull'] = group['is_bull'].shift(1)
                group['is_golden_cross'] = ((group['prev_is_bull'] == 0) & (group['is_bull'] == 1)).astype(int)
                group['is_death_cross'] = ((group['prev_is_bull'] == 1) & (group['is_bull'] == 0)).astype(int)

                div_fields = compute_stock_signal(group)
                if div_fields is not None:
                    signal = build_signal_dict(code, group, day_idx, latest, div_fields)
                    results.append(signal)
                    signal_count += 1
                elif code in prev_signal_dict:
                    old = prev_signal_dict[code]
                    
                    # 判断当天是否是金叉或死叉
                    today_golden = bool(group['is_golden_cross'].iloc[day_idx] == 1)
                    today_death = bool(group['is_death_cross'].iloc[day_idx] == 1)
                    
                    # 继承旧值
                    low_2nd_end = old.get('low_2nd_end')
                    death_date_2nd = old.get('death_date_2nd')
                    
                    # 如果是金叉日或死叉日，且 low_2nd_end 尚未设置，则区间封口，终点为前一个交易日
                    if (today_golden or today_death) and low_2nd_end is None:
                        if day_idx >= 1:
                            low_2nd_end = as_date(group.loc[day_idx - 1, 'date'])
                        else:
                            low_2nd_end = as_date(group.loc[day_idx, 'date'])
                    
                    # 如果是死叉日，更新 death_date_2nd
                    if today_death:
                        death_date_2nd = analysis_date

                    cont_fields = {
                        'death_date_1st': old.get('death_date_1st'),
                        'death_date_2nd': death_date_2nd,
                        'death_interval_days': old.get('death_interval_days'),
                        'low_date_1st': old.get('low_date_1st'),
                        'low_price_1st': old.get('low_price_1st'),
                        'low_dif_1st': old.get('low_dif_1st'),
                        'low_date_2nd': old.get('low_date_2nd'),
                        'low_price_2nd': old.get('low_price_2nd'),
                        'low_dif_2nd': old.get('low_dif_2nd'),
                        'prev_golden_date': old.get('prev_golden_date'),
                        'dif_rise_pct': None,
                        'low_1st_start': old.get('low_1st_start'),
                        'low_1st_end': old.get('low_1st_end'),
                        'low_2nd_start': old.get('low_2nd_start'),
                        'low_2nd_end': low_2nd_end,
                    }
                    signal = build_signal_dict(code, group, day_idx, latest, cont_fields)
                    results.append(signal)
                    signal_count += 1
            except Exception as e:
                logger.error(f"计算股票 {code} 底背离时出错: {e}", exc_info=True)
            if idx % 200 == 0:
                logger.info(f"底背离计算进度: {idx}/{total_stocks} | 信号: {signal_count}")
        logger.info(f"底背离计算完成，有效信号 {len(results)} 条")
        df_div = pd.DataFrame(results)
        df_div['created_at'] = datetime.now()

        # ---- 4. 顶背离计算 ----
        logger.info("开始计算顶背离...")
        df_top = compute_top_divergence_parallel(analysis_date, engine, logger)
        if not df_top.empty:
            df_top['created_at'] = datetime.now()
        logger.info(f"顶背离计算完成，发现 {len(df_top)} 条")

        elapsed = (datetime.now() - start_time).total_seconds()
        logger.info(f"完成处理 {analysis_date}，顶背离 {len(df_top)} 条，底背离 {len(df_div)} 条，耗时 {elapsed:.2f} 秒")
        
        engine.dispose()
        return analysis_date, df_top, df_div

    except Exception as e:
        logger.exception(f"处理 {analysis_date} 时发生未捕获异常: {e}")
        return analysis_date, pd.DataFrame(), pd.DataFrame()
    finally:
        try:
            engine.dispose()
        except:
            pass

# =====================================================
# 主程序
# =====================================================
def get_trade_dates(start_date, end_date, engine):
    query = f"""
    SELECT DISTINCT date FROM kline_daily 
    WHERE code = 'sh.000001' AND date BETWEEN '{start_date}' AND '{end_date}' ORDER BY date
    """
    df = read_sql(query, engine)
    return df['date'].tolist()

def main():
    global main_logger
    main_logger = setup_logger(None)

    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=str, required=True)
    parser.add_argument('--end', type=str)
    parser.add_argument('--workers', type=int, default=None)
    args = parser.parse_args()

    start_date = pd.to_datetime(args.start).date()
    end_date = pd.to_datetime(args.end).date() if args.end else start_date

    engine = get_engine()
    dates = get_trade_dates(start_date, end_date, engine)
    engine.dispose()

    if not dates:
        main_logger.info("无交易日数据")
        return

    workers = args.workers or min(cpu_count(), 4)
    main_logger.info(f"将处理 {len(dates)} 个交易日，使用 {workers} 个并行进程")

    write_engine = get_engine()
    failed_dates = []
    write_count = 0
    total_dates = len(dates)

    def write_result(result):
        nonlocal write_count
        analysis_date, df_top, df_div = result
        write_count += 1
        main_logger.info(f"[{write_count}/{total_dates}] 写入 {analysis_date}...")
        try:
            with write_engine.connect() as conn:
                if not df_top.empty:
                    conn.execute(
                        text("DELETE FROM dbo.top_divergence_snapshot WHERE analysis_date = :date"),
                        {"date": analysis_date}
                    )
                    if 'sector_name' in df_top.columns:
                        df_top = df_top.drop(columns=['sector_name'])
                    df_top.to_sql('top_divergence_snapshot', conn, if_exists='append', index=False, schema='dbo')
                if not df_div.empty:
                    conn.execute(
                        text("DELETE FROM dbo.divergence_signal_history_v2 WHERE analysis_date = :date"),
                        {"date": analysis_date}
                    )
                    df_div.to_sql('divergence_signal_history_v2', conn, if_exists='append', index=False, schema='dbo')
                conn.commit()
            main_logger.info(f"  ✓ {analysis_date} 写入成功")
        except Exception as e:
            main_logger.error(f"  ✗ {analysis_date} 写入失败: {e}")
            failed_dates.append(analysis_date)
            traceback.print_exc()

    with Pool(processes=workers) as pool:
        results = []
        for date in dates:
            res = pool.apply_async(process_single_date, (date,), callback=write_result, 
                                   error_callback=lambda e: main_logger.error(f"子进程任务失败: {e}"))
            results.append(res)
        pool.close()

        # ---- 修改开始：带超时的轮询，响应 Ctrl+C ----
        try:
            while True:
                # 每0.5秒检查一次所有任务是否完成
                if all(r.ready() for r in results):
                    break
                time.sleep(0.5)
        except KeyboardInterrupt:
            main_logger.warning("收到 Ctrl+C，正在终止所有子进程...")
            pool.terminate()  # 强制结束子进程
            pool.join()       # 等待子进程完全退出
            main_logger.info("所有子进程已终止")
            # 可选：删除当前正在写入的数据（避免脏数据）
            # write_engine.execute(text("DELETE FROM ... WHERE analysis_date = ..."))
            write_engine.dispose()
            sys.exit(0)
        # ---- 修改结束 ----

    write_engine.dispose()

    if failed_dates:
        main_logger.warning(f"以下日期写入失败: {', '.join(str(d) for d in failed_dates)}")
    else:
        main_logger.info("所有日期写入成功！")

if __name__ == '__main__':
    main()
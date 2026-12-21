# -*- coding: utf-8 -*-
"""
周线底背离信号生成脚本（与日线逻辑完全统一，且底背离信号永不断流）
用法：python generate_weekly_signals.py --start 2026-03-02 [--end 2026-03-05]
"""

import os
import sys
import argparse
import configparser
import time
from datetime import datetime, timedelta, date
import numpy as np
import pandas as pd
import pymssql
from sqlalchemy import create_engine, text
import logging

pd.set_option('future.no_silent_downcasting', True)

# =====================================================
# 日志配置
# =====================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# =====================================================
# 数据库工具
# =====================================================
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

def week_net_inflow(engine, code, start_date, end_date):
    """汇总 [start_date, end_date] 之间的日资金净流入（单位：分）"""
    q = f"""
        SELECT SUM(net_inflow_instant) as total
        FROM daily_money_flow
        WHERE code = '{code}' AND date BETWEEN '{start_date}' AND '{end_date}'
    """
    df = read_sql(q, engine)
    if df.empty or pd.isna(df['total'].iloc[0]):
        return 0.0
    return float(df['total'].iloc[0])

# =====================================================
# 单周处理函数
# =====================================================
def process_single_week(analysis_date):
    engine = get_engine()
    analysis_date = as_date(analysis_date)
    start_time = datetime.now()
    logger.info(f"开始处理周线日期 {analysis_date}")

    # 1. 读取周线历史（is_temporary=0）
    start_date = analysis_date - timedelta(weeks=120)  # 大约2年多
    q_weekly = f"""
        SELECT code, date, [open], high, low, [close], volume, dif, dea, macd,
               ma5, ma10, ma20, ma60, rsi6, pctChg
        FROM kline_weekly
        WHERE is_temporary = 0 AND date BETWEEN '{start_date}' AND '{analysis_date}'
        AND dif IS NOT NULL AND dea IS NOT NULL
        AND code NOT LIKE 'sz.399%%'
        ORDER BY code, date
    """
    df_weekly = read_sql(q_weekly, engine)
    if df_weekly.empty:
        engine.dispose()
        return analysis_date, pd.DataFrame()
    df_weekly['date'] = pd.to_datetime(df_weekly['date'])

    # 2. 辅助数据
    stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic", engine)
    sector_info = read_sql("SELECT code, sector_name FROM stock_sector_mapping WHERE sector_type = 'industry'", engine)

    # 计算周线共振（与日线脚本相同的逻辑）
    resonance_df = pd.DataFrame()
    for code, group in df_weekly.groupby('code'):
        group = group.sort_values('date')
        if len(group) < 2:
            continue
        curr = group.iloc[-1]
        prev = group.iloc[-2]
        strict = 0
        loose = 0
        # 严格共振
        if (prev['ma5'] < prev['ma10']*0.99 and curr['ma5'] >= curr['ma10']*0.99 and
            curr['dif'] > prev['dif'] and curr['dea'] >= prev['dea']):
            strict = 1
        # 宽松共振
        if ((prev['ma5'] < prev['ma10'] and curr['ma5'] >= curr['ma10']) or
            (prev['ma5'] < prev['ma10']*1.01 and curr['ma5'] >= curr['ma10']*1.01) or
            (prev['ma5'] < prev['ma10']*1.02 and curr['ma5'] >= curr['ma10']*1.02)):
            if curr['dif'] > prev['dif'] and curr['dea'] >= prev['dea']:
                loose = 1
        temp_df = pd.DataFrame({
            'code': [code],
            'weekly_golden_strict': [strict],
            'weekly_golden_loose': [loose]
        })
        resonance_df = pd.concat([resonance_df, temp_df], ignore_index=True)

    # 3. 计算每只股票的本周资金流，构建字典
    money_flow_week_dict = {}
    for code in df_weekly['code'].unique():
        code_dates = df_weekly[df_weekly['code'] == code]['date'].sort_values()
        if len(code_dates) > 1:
            prev_week_end = code_dates.iloc[-2]
            week_start = prev_week_end + timedelta(days=1)
            money_flow_week_dict[code] = week_net_inflow(engine, code,
                                                         week_start.strftime('%Y-%m-%d'),
                                                         analysis_date.strftime('%Y-%m-%d'))
        else:
            money_flow_week_dict[code] = 0.0

    # ---- 读取历史底背离信号，用于延续 ----
    logger.info("读取历史周线底背离信号...")
    prev_signals_df = read_sql(f"""
        SELECT ds.code, ds.low_date_2nd, ds.low_price_2nd, ds.low_dif_2nd,
               ds.death_date_2nd, ds.low_date_1st, ds.low_price_1st, ds.low_dif_1st,
               ds.death_date_1st, ds.prev_golden_date, ds.death_interval_weeks,
               ds.total_score_core, ds.quality_grade, ds.risk_count
        FROM weekly_divergence_signal ds
        INNER JOIN (
            SELECT code, MAX(analysis_date) AS last_date
            FROM weekly_divergence_signal
            WHERE analysis_date < '{analysis_date}'
            GROUP BY code
        ) last_sig ON ds.code = last_sig.code AND ds.analysis_date = last_sig.last_date
    """, engine)
    prev_signal_dict = {}
    if not prev_signals_df.empty:
        for _, ps_row in prev_signals_df.iterrows():
            prev_signal_dict[ps_row['code']] = ps_row.to_dict()
    logger.info(f"历史周线背离记录: {len(prev_signal_dict)} 条")

    # ---- 公共函数：根据当天数据构建完整信号字典 ----
    def build_signal_dict(code, group, idx, latest, divergence_fields):
        """
        根据当周数据构建完整的周线信号字典。
        divergence_fields: dict，包含底背离关键字段（low_date_2nd等），
                           若为新背离，从band中提取；若为延续，从旧信号传入。
        """
        # 重新计算动态指标（基于当周group）
        is_golden_now = latest['dif'] > latest['dea']
        prev_dif = group.iloc[idx-1]['dif'] if idx >= 1 else 0
        prev_dif_2 = group.iloc[idx-2]['dif'] if idx >= 2 else 0
        volume_5w_ago = group.iloc[idx-5]['volume'] if idx >= 5 else None
        volume_ratio = (latest['volume'] / volume_5w_ago) if volume_5w_ago and volume_5w_ago > 0 else 1.0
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

        death_interval_weeks = divergence_fields.get('death_interval_weeks', 0) or 0
        if death_interval_weeks >= 10: score_band = 10
        elif death_interval_weeks >= 6: score_band = 8
        elif death_interval_weeks >= 4: score_band = 6
        elif death_interval_weeks >= 2: score_band = 3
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

        net_inflow_week = money_flow_week_dict.get(code, 0)
        if net_inflow_week > 50000000: score_money = 10
        elif net_inflow_week > 20000000: score_money = 7
        elif net_inflow_week > 0: score_money = 4
        elif net_inflow_week > -10000000: score_money = 2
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
        if net_inflow_week < -20000000: risk_count += 1

        # 追高指标
        close_series = group['close']
        gain_3w = (close_series.iloc[-1] - close_series.iloc[-4]) / close_series.iloc[-4] if len(close_series) >= 4 and close_series.iloc[-4] != 0 else None
        gain_5w = (close_series.iloc[-1] - close_series.iloc[-6]) / close_series.iloc[-6] if len(close_series) >= 6 and close_series.iloc[-6] != 0 else None
        dist_20w_high = ((group['high'].iloc[-20:].max() - latest['close']) / group['high'].iloc[-20:].max()) if len(group) >= 20 else None

        # RSI(6)
        if len(close_series) >= 7:
            diff = close_series.diff()
            gain = diff.clip(lower=0)
            loss = -diff.clip(upper=0)
            avg_gain = gain.rolling(6).mean().iloc[-1]
            avg_loss = loss.rolling(6).mean().iloc[-1]
            rsi6 = 100 if pd.isna(avg_loss) or avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
        else: rsi6 = None

        prev_weekly_gain = latest.get('pctChg', None)

        # 周线共振（使用传入的共振 DataFrame）
        wr = resonance_df[resonance_df['code'] == code]
        weekly_strict = int(wr['weekly_golden_strict'].values[0]) if not wr.empty else 0
        weekly_loose = int(wr['weekly_golden_loose'].values[0]) if not wr.empty else 0

        # 顶背离惩罚（周线暂不计算，置0）
        cooling_penalty = 0

        # 死叉标志
        is_death_cross_today = 0
        if idx >= 1:
            prev_row = group.iloc[idx-1]
            if latest['dif'] < latest['dea'] and prev_row['dif'] >= prev_row['dea']:
                is_death_cross_today = 1

        # 信号阶段
        if is_golden_now: signal_phase = '已金叉'
        elif idx >= 1:
            prev_row = group.iloc[idx-1]
            if (latest['dif'] >= latest['dea'] - abs(latest['dea'])*0.01) and (prev_row['dif'] < prev_row['dea'] - abs(prev_row['dea'])*0.01):
                signal_phase = '即将金叉'
            else: signal_phase = '等待金叉'
        else: signal_phase = '等待金叉'

        # 名称、行业
        code_name = stock_info[stock_info['code_with_prefix'] == code]['code_name'].values
        code_name = code_name[0] if len(code_name) > 0 else None

        golden_dates = group[group['is_golden_cross'] == 1]['date']
        last_golden_date = golden_dates.max() if not golden_dates.empty else None
        weeks_since_golden = (analysis_date - as_date(last_golden_date)).days // 7 if last_golden_date else None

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
            'weeks_since_golden': weeks_since_golden,
            'rise_since_golden_pct': rise_since_golden_pct,
            'ma_position': ma_position,
            'net_inflow_week_wan': net_inflow_week / 10000.0,
            'rsi6': rsi6,
            'weekly_golden_strict': weekly_strict,
            'weekly_golden_loose': weekly_loose,
            'top_div_days_since': None,
            'top_div_cooling_penalty': cooling_penalty,
            'is_weekly_macd_death_cross': is_death_cross_today,
            'prev_weekly_gain': prev_weekly_gain,
            'gain_3w': gain_3w,
            'gain_5w': gain_5w,
            'dist_20w_high': dist_20w_high,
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
            'risk_money_outflow': 1 if net_inflow_week < -20000000 else 0,
            # 底背离字段直接使用传入的字典
            'death_date_1st': divergence_fields.get('death_date_1st'),
            'death_date_2nd': divergence_fields.get('death_date_2nd'),
            'low_date_1st': divergence_fields.get('low_date_1st'),
            'low_price_1st': divergence_fields.get('low_price_1st'),
            'low_dif_1st': divergence_fields.get('low_dif_1st'),
            'low_date_2nd': divergence_fields.get('low_date_2nd'),
            'low_price_2nd': divergence_fields.get('low_price_2nd'),
            'low_dif_2nd': divergence_fields.get('low_dif_2nd'),
            'prev_golden_date': divergence_fields.get('prev_golden_date'),
            'death_interval_weeks': divergence_fields.get('death_interval_weeks'),
        }

    # ---- 底背离判定函数（仅返回背离字段） ----
    def compute_weekly_stock_signal(group):
        code = group.iloc[0]['code']
        group = group.sort_values('date').reset_index(drop=True)
        idx = group[group['date'] == pd.Timestamp(analysis_date)].index
        if len(idx) == 0:
            return None

        group['is_bull'] = (group['dif'] > group['dea']).astype(int)
        group['prev_is_bull'] = group['is_bull'].shift(1)
        group['is_golden_cross'] = ((group['prev_is_bull'] == 0) & (group['is_bull'] == 1)).astype(int)
        group['is_death_cross'] = ((group['prev_is_bull'] == 1) & (group['is_bull'] == 0)).astype(int)

        death_crosses = group[group['is_death_cross'] == 1][['date', 'close', 'dif']].copy()
        if len(death_crosses) < 2:
            return None
        death_crosses.columns = ['death_date', 'death_close', 'death_dif']

        band_lows = []
        for i in range(len(death_crosses)-1):
            start = death_crosses.iloc[i]['death_date']
            end = death_crosses.iloc[i+1]['death_date']
            band = group[(group['date'] >= start) & (group['date'] <= end)]
            if not band.empty:
                min_idx = band['close'].idxmin()
                band_lows.append({
                    'death_date': as_date(start),
                    'low_date': as_date(band.loc[min_idx, 'date']),
                    'low_close': band.loc[min_idx, 'close'],
                    'low_dif': band.loc[min_idx, 'dif']
                })

        if len(band_lows) < 2:
            return None
        band_df = pd.DataFrame(band_lows).sort_values('death_date')
        if len(band_df) < 2:
            return None

        prev_band = band_df.iloc[-2]
        latest_band = band_df.iloc[-1]

        if latest_band['low_close'] >= prev_band['low_close'] or latest_band['low_dif'] <= prev_band['low_dif']:
            return None  # 不构成新背离，返回None让主循环处理延续

        # 新背离成立，准备底背离字段
        death_date_1st = as_date(death_crosses.iloc[-2]['death_date'])
        death_date_2nd = as_date(death_crosses.iloc[-1]['death_date'])
        death_interval_weeks = (death_date_2nd - death_date_1st).days // 7

        golden_dates = group[group['is_golden_cross'] == 1]['date']
        first_death = death_crosses.iloc[-2]['death_date']
        second_death = death_crosses.iloc[-1]['death_date']
        golden_between = golden_dates[(golden_dates >= first_death) & (golden_dates <= second_death)].max()
        prev_golden_date = as_date(golden_between) if not pd.isna(golden_between) else None

        dif_rise_pct = (latest_band['low_dif'] - prev_band['low_dif']) / abs(prev_band['low_dif']) * 100 if prev_band['low_dif'] < 0 else 0

        divergence_fields = {
            'death_date_1st': death_date_1st,
            'death_date_2nd': death_date_2nd,
            'death_interval_weeks': death_interval_weeks,
            'low_date_1st': as_date(prev_band['low_date']),
            'low_price_1st': round(prev_band['low_close'], 2),
            'low_dif_1st': round(prev_band['low_dif'], 4),
            'low_date_2nd': as_date(latest_band['low_date']),
            'low_price_2nd': round(latest_band['low_close'], 2),
            'low_dif_2nd': round(latest_band['low_dif'], 4),
            'prev_golden_date': prev_golden_date,
            'dif_rise_pct': dif_rise_pct,
        }
        return divergence_fields

    # ---- 主循环 ----
    results = []
    total_codes = df_weekly['code'].nunique()
    processed = 0
    for code, group in df_weekly.groupby('code'):
        processed += 1
        try:
            group = group.sort_values('date').reset_index(drop=True)
            day_idx = group[group['date'] == pd.Timestamp(analysis_date)].index
            if len(day_idx) == 0:
                continue
            day_idx = day_idx[0]
            latest = group.iloc[day_idx]

            # 关键修复：提前标记金叉死叉，供 build_signal_dict 使用
            group['is_bull'] = (group['dif'] > group['dea']).astype(int)
            group['prev_is_bull'] = group['is_bull'].shift(1)
            group['is_golden_cross'] = ((group['prev_is_bull'] == 0) & (group['is_bull'] == 1)).astype(int)
            group['is_death_cross'] = ((group['prev_is_bull'] == 1) & (group['is_bull'] == 0)).astype(int)

            div_fields = compute_weekly_stock_signal(group)
            if div_fields is not None:
                # 新背离成立，构建信号
                signal = build_signal_dict(code, group, day_idx, latest, div_fields)
                results.append(signal)
            elif code in prev_signal_dict:
                # 不成立但历史有背离，延续
                old = prev_signal_dict[code]
                cont_fields = {
                    'death_date_1st': old.get('death_date_1st'),
                    'death_date_2nd': old.get('death_date_2nd'),
                    'death_interval_weeks': old.get('death_interval_weeks'),
                    'low_date_1st': old.get('low_date_1st'),
                    'low_price_1st': old.get('low_price_1st'),
                    'low_dif_1st': old.get('low_dif_1st'),
                    'low_date_2nd': old.get('low_date_2nd'),
                    'low_price_2nd': old.get('low_price_2nd'),
                    'low_dif_2nd': old.get('low_dif_2nd'),
                    'prev_golden_date': old.get('prev_golden_date'),
                    'dif_rise_pct': None,
                }
                signal = build_signal_dict(code, group, day_idx, latest, cont_fields)
                results.append(signal)
        except Exception as e:
            logger.error(f"计算股票 {code} 周线底背离时出错: {e}", exc_info=True)
        if processed % 100 == 0:
            logger.info(f"周线进度 {processed}/{total_codes}")

    df_result = pd.DataFrame(results)
    if not df_result.empty:
        df_result['created_at'] = datetime.now()

    engine.dispose()
    elapsed = (datetime.now() - start_time).total_seconds()
    logger.info(f"周线处理完成 {analysis_date}，信号 {len(df_result)} 条，耗时 {elapsed:.2f}s")
    return analysis_date, df_result

# =====================================================
# 主程序
# =====================================================
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=str, required=True)
    parser.add_argument('--end', type=str)
    args = parser.parse_args()

    start_date = pd.to_datetime(args.start).date()
    end_date = pd.to_datetime(args.end).date() if args.end else start_date

    engine = get_engine()
    q = f"""SELECT DISTINCT date FROM kline_weekly 
            WHERE is_temporary = 0 AND date BETWEEN '{start_date}' AND '{end_date}' ORDER BY date"""
    dates = read_sql(q, engine)['date'].tolist()
    engine.dispose()

    if not dates:
        logger.info("无周线交易日")
        return

    engine_write = get_engine()
    for d in dates:
        d_str = d  # 已经是字符串
        _, df_signal = process_single_week(d_str)
        with engine_write.connect() as conn:
            conn.execute(text("DELETE FROM weekly_divergence_signal WHERE analysis_date = :d"), {"d": d_str})
            if not df_signal.empty:
                df_signal.to_sql('weekly_divergence_signal', conn, if_exists='append', index=False, schema='dbo')
            conn.commit()
        logger.info(f"写入 {d_str} 完成，{len(df_signal)} 条")

    engine_write.dispose()
    logger.info("周线信号生成结束")

if __name__ == '__main__':
    main()
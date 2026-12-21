# jukuan/generate_weekly_high7_signals.py
# -*- coding: utf-8 -*-
"""
周线高6信号生成脚本（基于周五正式周线，高6即买入）
用法：python generate_weekly_high7_signals.py --date 2026-04-10  （周五日期，可省略 --start --end）
输出表：weekly_high7_signal (analysis_date 为周五日期)
"""
import os
import sys
import argparse
import configparser
import logging
from datetime import datetime, timedelta, date
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text

pd.set_option('future.no_silent_downcasting', True)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ---------- 配置 ----------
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

# ---------- 周线综合评分（8维度，不变）----------
def compute_weekly_total_score(latest_week, prev_dif, prev_dif_2, volume_5w_ago, 
                               net_inflow_week, prev_dif_series, idx):
    # 保持原有逻辑，返回总分和子分
    # ... 省略中间评分的重复代码，实际就是原文的 compute_weekly_total_score，下方直接使用 ...
    # 为简洁，这里直接复用原函数体，注意最后 return total, sub_scores
    is_golden_now = latest_week['dif'] > latest_week['dea']
    latest_dif = latest_week['dif']
    latest_volume = latest_week['volume']

    volume_ratio = (latest_volume / volume_5w_ago) if volume_5w_ago and volume_5w_ago > 0 else 1.0
    is_positive = 1 if latest_week['close'] > latest_week['open'] else 0
    lower_shadow = (latest_week['close'] - latest_week['low']) / (latest_week['high'] - latest_week['low']) if latest_week['high'] > latest_week['low'] else 0.5

    if latest_dif >= 0: score_dif_pos = 15
    elif latest_dif >= -0.15: score_dif_pos = 12
    elif latest_dif >= -0.30: score_dif_pos = 9
    elif latest_dif >= -0.50: score_dif_pos = 5
    else: score_dif_pos = 0

    if is_golden_now:
        dif_rise = latest_dif - prev_dif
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

    score_band = 5
    if latest_week['close'] > latest_week['ma20'] and latest_week['ma20'] > latest_week['ma60']: score_ma = 5
    elif latest_week['close'] > latest_week['ma20']: score_ma = 4
    elif latest_week['close'] > latest_week['ma60']: score_ma = 2
    else: score_ma = 0

    score_div_amp = 5
    if net_inflow_week > 50000000: score_money = 10
    elif net_inflow_week > 20000000: score_money = 7
    elif net_inflow_week > 0: score_money = 4
    elif net_inflow_week > -10000000: score_money = 2
    else: score_money = 0

    if idx >= 2:
        if latest_dif > prev_dif and prev_dif > prev_dif_2: score_turning = 10
        elif latest_dif > prev_dif: score_turning = 5
        else: score_turning = 0
    else: score_turning = 0

    total = (score_dif_pos + score_golden + score_volume + score_band +
             score_ma + score_div_amp + score_money + score_turning)
    sub_scores = {
        'score_dif_pos_w': score_dif_pos,
        'score_golden_w': score_golden,
        'score_volume_w': score_volume,
        'score_band_w': score_band,
        'score_ma_w': score_ma,
        'score_div_amp_w': score_div_amp,
        'score_money_w': score_money,
        'score_turning_w': score_turning,
    }
    return total, sub_scores

# 资金流计算函数，改为区间 [prev_friday+1, friday]
def week_net_inflow(engine, code, prev_week_end_str, friday_str):
    q = f"""
        SELECT SUM(net_inflow_instant) as total
        FROM daily_money_flow
        WHERE code = '{code}'
          AND date > '{prev_week_end_str}'
          AND date <= '{friday_str}'
    """
    df = read_sql(q, engine)
    if df.empty or pd.isna(df['total'].iloc[0]):
        return 0.0
    return float(df['total'].iloc[0])

# ---------- 核心：周五高6信号 ----------
def compute_high6_for_friday(friday_date):
    engine = get_engine()
    friday = as_date(friday_date)
    start_date = friday - timedelta(weeks=60)
    logger.info(f"计算 {friday} 高6...")

    # 1. 找出所有在周五满足 td_count=6 且 dif>dea 的股票（只用正式周线）
    high6_query = f"""
    WITH
    ordered AS (
        SELECT *,
               LAG([close], 4) OVER (PARTITION BY code ORDER BY [date]) AS prev4_close,
               CASE WHEN [date] = '{friday}' THEN 1 ELSE 0 END AS is_target
        FROM kline_weekly
        WHERE is_temporary = 0
          AND dif IS NOT NULL AND dea IS NOT NULL
          AND [date] <= '{friday}'
    ),
    td_step1 AS (
        SELECT *,
               CASE WHEN [close] > prev4_close THEN 1 ELSE 0 END AS up,
               CASE WHEN [close] > prev4_close THEN 0 ELSE 1 END AS reset_flag
        FROM ordered
    ),
    td_step2 AS (
        SELECT *,
               SUM(reset_flag) OVER (PARTITION BY code ORDER BY [date]
                                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS td_seq
        FROM td_step1
    ),
    td_final AS (
        SELECT *,
               SUM(up) OVER (PARTITION BY code, td_seq ORDER BY [date]) AS td_count
        FROM td_step2
    ),
    high6_today AS (
        SELECT *
        FROM td_final
        WHERE is_target = 1
          AND td_count = 6
          AND up = 1
          AND dif > dea
    )
    SELECT * FROM high6_today
    """
    df_high6 = read_sql(high6_query, engine)
    if df_high6.empty:
        logger.info("无高6信号")
        engine.dispose()
        return pd.DataFrame()

    codes = df_high6['code'].tolist()
    codes_str = "','".join(codes)

    # 2. 日线指标（全部基于周五）
    daily_start = friday - timedelta(days=200)
    daily_query = f"""
        SELECT code, [date], [open], [close], high, low, volume, dif, dea, ma20, ma60, rsi6
        FROM kline_daily
        WHERE code IN ('{codes_str}')
          AND [date] BETWEEN '{daily_start}' AND '{friday}'
        ORDER BY code, [date]
    """
    df_daily_all = read_sql(daily_query, engine)
    df_daily_all['date'] = pd.to_datetime(df_daily_all['date'])

    # 周五当日资金流（5日净流入）
    money_flow = read_sql(f"SELECT code, net_inflow_5d FROM daily_money_flow WHERE date = '{friday}'", engine)
    money_dict = dict(zip(money_flow['code'], money_flow['net_inflow_5d']))

    # 周线共振标志（基于正式周线）
    weekly_resonance_query = f"""
        WITH week_with_lag AS (
            SELECT code, date, ma5, ma10, dif, dea,
                   LAG(ma5) OVER (PARTITION BY code ORDER BY date) AS prev_ma5,
                   LAG(ma10) OVER (PARTITION BY code ORDER BY date) AS prev_ma10,
                   LAG(dif) OVER (PARTITION BY code ORDER BY date) AS prev_dif,
                   LAG(dea) OVER (PARTITION BY code ORDER BY date) AS prev_dea
            FROM kline_weekly
            WHERE is_temporary = 0 AND ma5 IS NOT NULL AND ma10 IS NOT NULL
        ),
        latest AS (
            SELECT code, MAX(date) AS max_date
            FROM week_with_lag
            WHERE date <= '{friday}'
            GROUP BY code
        )
        SELECT w.*
        FROM week_with_lag w
        INNER JOIN latest l ON w.code = l.code AND w.date = l.max_date
    """
    df_weekly_res = read_sql(weekly_resonance_query, engine)
    weekly_strict_dict = {}
    weekly_loose_dict = {}
    if not df_weekly_res.empty:
        for _, wr in df_weekly_res.iterrows():
            code = wr['code']
            strict = 0
            loose = 0
            if (wr['prev_ma5'] < wr['prev_ma10']*0.99 and wr['ma5'] >= wr['ma10']*0.99 and
                wr['dif'] > wr['prev_dif'] and wr['dea'] >= wr['prev_dea']):
                strict = 1
            if ((wr['prev_ma5'] < wr['prev_ma10'] and wr['ma5'] >= wr['ma10']) or
                (wr['prev_ma5'] < wr['prev_ma10']*1.01 and wr['ma5'] >= wr['ma10']*1.01) or
                (wr['prev_ma5'] < wr['prev_ma10']*1.02 and wr['ma5'] >= wr['ma10']*1.02)):
                if wr['dif'] > wr['prev_dif'] and wr['dea'] >= wr['prev_dea']:
                    loose = 1
            weekly_strict_dict[code] = strict
            weekly_loose_dict[code] = loose

    # 顶背离惩罚（周五）
    top_div = read_sql(f"SELECT code, second_high_date, top_divergence_score FROM top_divergence_snapshot WHERE analysis_date = '{friday}'", engine)
    top_dict = {}
    if not top_div.empty:
        for _, td in top_div.iterrows():
            second_high_date = as_date(td['second_high_date']) if pd.notna(td['second_high_date']) else None
            if second_high_date:
                days_since = (friday - second_high_date).days
                if days_since <= 10:
                    penalty = -99999
                elif days_since <= 30:
                    top_score = td['top_divergence_score'] if 'top_divergence_score' in td and pd.notna(td['top_divergence_score']) else 0
                    base = -40 if top_score >= 20 else -25
                    decay = 1.0 - (days_since - 10) / 20
                    penalty = base * decay
                else:
                    penalty = 0
            else:
                penalty = 0
            top_dict[td['code']] = (days_since if second_high_date else None, penalty)

    # 逐股填充日线字段
    daily_fields = []
    for code in codes:
        daily_group = df_daily_all[df_daily_all['code'] == code].sort_values('date')
        today_row = daily_group[daily_group['date'] == pd.Timestamp(friday)]
        if today_row.empty:
            daily_fields.append({})
            continue
        today = today_row.iloc[0]

        curr_price = today['close']
        dif_daily = today['dif']
        dea_daily = today['dea']
        rsi6 = today['rsi6'] if 'rsi6' in today and pd.notna(today['rsi6']) else None

        is_golden = dif_daily > dea_daily
        is_death = False
        if len(daily_group) >= 2:
            prev = daily_group.iloc[-2]
            if dif_daily < dea_daily and prev['dif'] >= prev['dea']:
                is_death = True
        signal_phase = '已金叉' if is_golden else '等待金叉'
        if not is_golden and len(daily_group) >= 2:
            prev = daily_group.iloc[-2]
            if (dif_daily >= dea_daily - abs(dea_daily)*0.01) and (prev['dif'] < prev['dea'] - abs(prev['dea'])*0.01):
                signal_phase = '即将金叉'

        last_golden_date = None
        days_since_golden = None
        rise_since_golden_pct = None
        if len(daily_group) >= 2:
            for i in range(len(daily_group)-2, -1, -1):
                prev_row = daily_group.iloc[i]
                curr_row = daily_group.iloc[i+1]
                if curr_row['dif'] > curr_row['dea'] and prev_row['dif'] <= prev_row['dea']:
                    last_golden_date = as_date(curr_row['date'])
                    days_since_golden = (friday - last_golden_date).days
                    golden_close = curr_row['close']
                    if golden_close != 0:
                        rise_since_golden_pct = (curr_price - golden_close) / golden_close * 100
                    break

        ma20 = today['ma20']
        ma60 = today['ma60']
        if curr_price > ma20 and ma20 > ma60:
            ma_position = '多头排列'
        elif curr_price > ma20:
            ma_position = '站上MA20'
        elif curr_price > ma60:
            ma_position = '站上MA60'
        else:
            ma_position = '均线下方'

        net_inflow_5d = money_dict.get(code, 0)
        net_inflow_5d_wan = net_inflow_5d / 10000.0 if net_inflow_5d else 0.0

        weekly_strict = weekly_strict_dict.get(code, 0)
        weekly_loose = weekly_loose_dict.get(code, 0)

        top_days_since, top_cooling_penalty = top_dict.get(code, (None, 0))

        close_series = daily_group['close']
        prev_daily_gain = None
        gain_3d = None
        gain_5d = None
        if len(close_series) >= 2:
            prev_daily_gain = (close_series.iloc[-1] - close_series.iloc[-2]) / close_series.iloc[-2]
        if len(close_series) >= 4:
            gain_3d = (close_series.iloc[-1] - close_series.iloc[-4]) / close_series.iloc[-4]
        if len(close_series) >= 6:
            gain_5d = (close_series.iloc[-1] - close_series.iloc[-6]) / close_series.iloc[-6]

        risk_count = 0
        risk_dif_deep = 1 if dif_daily < -0.50 else 0
        risk_below_ma60 = 1 if curr_price < ma60 else 0
        risk_no_golden = 1 if (not is_golden and dif_daily < dea_daily) else 0
        volume_ratio = 1.0
        if len(daily_group) >= 6:
            vol_5d_ago = daily_group.iloc[-6]['volume']
            today_vol = daily_group.iloc[-1]['volume']
            volume_ratio = today_vol / vol_5d_ago if vol_5d_ago and vol_5d_ago > 0 else 1.0
            is_positive_today = 1 if today['close'] > today['open'] else 0
            risk_volume_shrink = 1 if (volume_ratio < 0.5 and not is_positive_today) else 0
        else:
            risk_volume_shrink = 0
        risk_money_outflow = 1 if net_inflow_5d < -20000000 else 0
        risk_count = sum([risk_dif_deep, risk_below_ma60, risk_no_golden, risk_volume_shrink, risk_money_outflow])

        daily_fields.append({
            'signal_phase': signal_phase,
            'total_score_core': None,
            'quality_grade': None,
            'risk_count': risk_count,
            'curr_price': curr_price,
            'curr_dif_daily': dif_daily,
            'curr_dea_daily': dea_daily,
            'last_golden_date': last_golden_date,
            'days_since_golden': days_since_golden,
            'rise_since_golden_pct': rise_since_golden_pct,
            'ma_position': ma_position,
            'net_inflow_5d_wan': net_inflow_5d_wan,
            'rsi6': rsi6,
            'weekly_golden_strict': weekly_strict,
            'weekly_golden_loose': weekly_loose,
            'top_div_days_since': top_days_since,
            'top_div_cooling_penalty': top_cooling_penalty,
            'is_daily_macd_death_cross': 1 if is_death else 0,
            'prev_daily_gain': prev_daily_gain,
            'gain_3d': gain_3d,
            'gain_5d': gain_5d,
            'risk_dif_deep': risk_dif_deep,
            'risk_below_ma60': risk_below_ma60,
            'risk_no_golden': risk_no_golden,
            'risk_volume_shrink': risk_volume_shrink,
            'risk_money_outflow': risk_money_outflow,
        })

    df_daily_calc = pd.DataFrame(daily_fields, index=codes)
    df_daily_calc.index.name = 'code'
    df = df_high6.merge(df_daily_calc, left_on='code', right_index=True, how='left')

    # 3. 补全名称和行业
    stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic", engine)
    sector_info = read_sql("SELECT code, sector_name FROM stock_sector_mapping WHERE sector_type = 'industry'", engine)
    df['code_name'] = df['code'].map(stock_info.set_index('code_with_prefix')['code_name'])
    df['short_code'] = df['code'].apply(extract_short_code)
    df['sector_name'] = df['short_code'].map(sector_info.set_index('code')['sector_name'])
    df.drop(columns=['short_code'], inplace=True)

    # 4. 周线金叉周期加分（基于周五）
    bonus_dict = {}
    for code in codes:
        q = f"""
        SELECT TOP 1 [date] AS last_weekly_golden
        FROM (
            SELECT [date], dif, dea,
                   CASE WHEN dif > dea AND LAG(dif) OVER (PARTITION BY code ORDER BY [date]) <= LAG(dea) OVER (PARTITION BY code ORDER BY [date]) THEN 1 ELSE 0 END AS golden
            FROM kline_weekly
            WHERE code = '{code}' AND is_temporary = 0 AND [date] <= '{friday}'
        ) sub
        WHERE golden = 1
        ORDER BY [date] DESC
        """
        gdf = read_sql(q, engine)
        if not gdf.empty:
            last_golden = as_date(gdf.iloc[0]['last_weekly_golden'])
            weeks = (friday - last_golden).days // 7
            if weeks <= 2: bonus = 20
            elif weeks <= 5: bonus = 15
            elif weeks <= 10: bonus = 10
            else: bonus = 5
        else:
            bonus = 0
        bonus_dict[code] = bonus
    df['weekly_golden_bonus'] = df['code'].map(bonus_dict)

    # 5. 本周涨幅（当周周五相对于前周五）
    pivot_pct = {}
    for code in codes:
        q = f"""
        SELECT TOP 1 pctChg FROM kline_weekly
        WHERE code = '{code}' AND is_temporary = 0 AND [date] = '{friday}'
        """
        res = read_sql(q, engine)
        pivot_pct[code] = res.iloc[0]['pctChg'] if not res.empty else None
    df['prev_weekly_gain'] = df['code'].map(pivot_pct)   # 字段名不变，但含义变为当周涨幅

    # 6. 周线综合评分（基于周五的正式周线）
    total_scores = []
    detail_scores_list = []
    for code in codes:
        wq = f"""
        SELECT [date], dif, dea, [open], [close], high, low, volume, ma20, ma60
        FROM kline_weekly
        WHERE code = '{code}' AND is_temporary = 0 AND [date] <= '{friday}'
        ORDER BY [date]
        """
        wdf = read_sql(wq, engine)
        if wdf.empty:
            total_scores.append(0)
            detail_scores_list.append({k:0 for k in ['score_dif_pos_w','score_golden_w','score_volume_w','score_band_w','score_ma_w','score_div_amp_w','score_money_w','score_turning_w']})
            continue
        wdf['date'] = pd.to_datetime(wdf['date'])
        idx_list = wdf.index[wdf['date'] == pd.Timestamp(friday)].tolist()
        if not idx_list:
            total_scores.append(0)
            detail_scores_list.append({k:0 for k in ['score_dif_pos_w','score_golden_w','score_volume_w','score_band_w','score_ma_w','score_div_amp_w','score_money_w','score_turning_w']})
            continue
        idx = idx_list[0]
        latest = wdf.iloc[idx]
        prev_dif = wdf.iloc[idx-1]['dif'] if idx >= 1 else 0
        prev_dif_2 = wdf.iloc[idx-2]['dif'] if idx >= 2 else 0
        volume_5w_ago = wdf.iloc[idx-5]['volume'] if idx >= 5 else None
        if idx >= 1:
            prev_week_end = wdf.iloc[idx-1]['date'].strftime('%Y-%m-%d')
        else:
            prev_week_end = (pd.Timestamp(friday) - timedelta(days=7)).strftime('%Y-%m-%d')
        net_inflow_week = week_net_inflow(engine, code, prev_week_end, friday.strftime('%Y-%m-%d'))
        latest_series = pd.Series({
            'dif': latest['dif'], 'dea': latest['dea'],
            'close': latest['close'], 'open': latest['open'],
            'high': latest['high'], 'low': latest['low'],
            'volume': latest['volume'], 'ma20': latest['ma20'], 'ma60': latest['ma60']
        })
        total_score, detail_scores = compute_weekly_total_score(
            latest_week=latest_series,
            prev_dif=prev_dif,
            prev_dif_2=prev_dif_2,
            volume_5w_ago=volume_5w_ago or latest['volume'],
            net_inflow_week=net_inflow_week,
            prev_dif_series=None,
            idx=idx
        )
        total_scores.append(total_score)
        detail_scores_list.append(detail_scores)
    df['total_score_weekly'] = total_scores
    detail_df = pd.DataFrame(detail_scores_list, index=codes)
    detail_df.index.name = 'code'
    df = df.merge(detail_df, left_on='code', right_index=True, how='left')

    # 7. 重命名周线 dif/dea
    df.rename(columns={
        'curr_dif': 'curr_dif_daily', 'curr_dea': 'curr_dea_daily',
        'dif': 'curr_dif_weekly', 'dea': 'curr_dea_weekly'
    }, inplace=True)

    # 8. 最终字段选择
    final_cols = [
        'analysis_date', 'code', 'code_name', 'sector_name',
        'signal_phase', 'total_score_core', 'quality_grade', 'risk_count',
        'curr_price', 'curr_dif_daily', 'curr_dea_daily',
        'curr_dif_weekly', 'curr_dea_weekly',
        'last_golden_date', 'days_since_golden', 'rise_since_golden_pct',
        'ma_position', 'net_inflow_5d_wan', 'rsi6',
        'weekly_golden_strict', 'weekly_golden_loose',
        'top_div_days_since', 'top_div_cooling_penalty',
        'is_daily_macd_death_cross',
        'prev_daily_gain', 'gain_3d', 'gain_5d',
        'risk_dif_deep', 'risk_below_ma60', 'risk_no_golden',
        'risk_volume_shrink', 'risk_money_outflow',
        'weekly_golden_bonus', 'total_score_weekly',
        'prev_weekly_gain',      # 实际存的是当周涨幅
        'score_dif_pos_w', 'score_golden_w', 'score_volume_w',
        'score_band_w', 'score_ma_w', 'score_div_amp_w',
        'score_money_w', 'score_turning_w',
        'created_at'
    ]
    for col in final_cols:
        if col not in df.columns:
            df[col] = None
    df['analysis_date'] = friday
    df['created_at'] = datetime.now()
    df = df[final_cols]

    engine.dispose()
    return df

# ---------- 主函数（改为接受周五日期）----------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', type=str, help='单个周五日期')
    parser.add_argument('--start', type=str, help='起始周五')
    parser.add_argument('--end', type=str, help='结束周五')
    args = parser.parse_args()

    # 确定要处理的周五日期列表
    if args.date:
        target = as_date(args.date)
        if target.weekday() != 4:
            logger.warning("给定日期不是周五，将自动调整为当周周五")
            # 找到本周周五
            target = target + timedelta(days=(4 - target.weekday()))
        fridays = [target]
    elif args.start and args.end:
        start = as_date(args.start)
        end = as_date(args.end)
        fridays = []
        d = start
        while d <= end:
            if d.weekday() == 4:
                fridays.append(d)
            d += timedelta(days=1)
        if not fridays:
            logger.warning("区间内无周五")
            return
    else:
        # 默认取最近一个周五（从 high7 signal 表取最大日期？但我们刚改造，可以取上周五）
        engine = get_engine()
        q = "SELECT MAX(analysis_date) FROM weekly_high7_signal"
        df = read_sql(q, engine)
        engine.dispose()
        if not df.empty and pd.notna(df.iloc[0,0]):
            last_date = as_date(df.iloc[0,0])
            fridays = [last_date]
        else:
            # 如果没有信号，取最近一个周五
            today = date.today()
            fridays = [today - timedelta(days=(today.weekday()-4)%7)]
        logger.info(f"使用默认周五: {fridays[0]}")

    engine_write = get_engine()
    for fri in fridays:
        logger.info(f"处理周五 {fri}")
        df_res = compute_high6_for_friday(fri)
        with engine_write.connect() as conn:
            conn.execute(text("DELETE FROM weekly_high7_signal WHERE analysis_date = :d"), {"d": fri})
            if not df_res.empty:
                df_res.to_sql('weekly_high7_signal', conn, if_exists='append', index=False, schema='dbo')
                conn.commit()
                logger.info(f"  写入 {len(df_res)} 条")
            else:
                logger.info("  无信号")
    engine_write.dispose()
    logger.info("周线高6信号生成结束")

if __name__ == '__main__':
    main()
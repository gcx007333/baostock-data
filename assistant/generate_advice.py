# assistant/generate_advice.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
半自动交易建议生成器
用法：python generate_advice.py [--date YYYY-MM-DD] [--next-date YYYY-MM-DD]
"""

import os
import sys
import argparse
import configparser
from datetime import datetime, timedelta, date

import pandas as pd
import pymssql
from sqlalchemy import create_engine

# =====================================================
# 加载配置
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

CONFIG = load_config()
ENGINE = create_engine(
    f"mssql+pymssql://{CONFIG['user']}:{CONFIG['password']}@{CONFIG['host']}:{CONFIG['port']}/{CONFIG['database']}"
)

PARAMS = {
    'max_positions': 7,
    'base_pct': 0.10,
    'enhanced_pct': 0.15,
    'stop_loss_pct': -0.08,
    'take_profit_pct': 0.12,
    'trailing_stop_active': 0.10,
    'trailing_retrace': 0.05,
    'max_hold_days': 15,
    'cooldown_days': 5,
    'min_score': 50,
    'min_score_non_res': 60,
    'max_risk': 0,
    'max_gain_3d': 0.08,
    'max_gain_5d': 0.10,
    'min_dist_20d': 0.03,
    'max_rsi6': 70,
    'max_daily_gain': 0.04,
    'allowed_phases': ['即将金叉', '已金叉']
}

# =====================================================
# 工具函数
# =====================================================
def read_sql(query):
    return pd.read_sql(query, ENGINE)

def execute_sql(sql, params=None):
    conn = pymssql.connect(**CONFIG, charset='utf8')
    cursor = conn.cursor()
    cursor.execute(sql, params or ())
    conn.commit()
    conn.close()

def as_date(d):
    if d is None or pd.isna(d):
        return None
    return pd.to_datetime(d).date()

def get_latest_trade_date():
    df = read_sql("SELECT MAX(date) AS d FROM kline_daily WHERE code='sh.000001'")
    if not df.empty and not pd.isna(df['d'].iloc[0]):
        return as_date(df['d'].iloc[0])
    df = read_sql("SELECT MAX(date) AS d FROM kline_daily")
    if not df.empty and not pd.isna(df['d'].iloc[0]):
        return as_date(df['d'].iloc[0])
    print("警告：无法获取最近交易日，使用当前日期。")
    return date.today()

def get_next_trade_date(signal_date, manual_next_date=None):
    """获取下一个交易日，支持手动指定"""
    signal_date = as_date(signal_date)
    
    # 如果手动指定了，直接返回
    if manual_next_date:
        return as_date(manual_next_date)
    
    # 自动查找
    # 方法1：通过上证指数
    query = f"SELECT MIN(date) AS next_date FROM kline_daily WHERE code='sh.000001' AND date > '{signal_date}'"
    df = read_sql(query)
    if not df.empty and not pd.isna(df['next_date'].iloc[0]):
        return as_date(df['next_date'].iloc[0])
    # 方法2：任意股票
    query = f"SELECT MIN(date) AS next_date FROM kline_daily WHERE date > '{signal_date}'"
    df = read_sql(query)
    if not df.empty and not pd.isna(df['next_date'].iloc[0]):
        return as_date(df['next_date'].iloc[0])
    
    # 自动查找失败，询问用户
    print(f"警告：无法在数据库中找到 {signal_date} 之后的下一个交易日。")
    next_day = signal_date + timedelta(days=1)
    user_input = input(f"请输入下一个交易日期 (格式 YYYY-MM-DD)，直接回车则默认使用 {next_day}：").strip()
    if user_input:
        return as_date(user_input)
    else:
        print(f"将使用 {next_day} 作为下一个交易日。")
        return next_day

# =====================================================
# 卖出建议
# =====================================================
def generate_sell_advice(signal_date, trade_date, signals_df, positions_df):
    sells = []
    if positions_df.empty:
        return sells
    close_df = read_sql(f"SELECT code, [close] FROM kline_daily WHERE date = '{signal_date}'")
    close_dict = dict(zip(close_df['code'], close_df['close']))
    for _, pos in positions_df.iterrows():
        code = pos['code']
        cost = pos['cost_price']
        current_price = close_dict.get(code)
        if current_price is None:
            continue
        profit = (current_price - cost) / cost
        hold_days = (signal_date - as_date(pos['buy_date'])).days
        sig = signals_df[signals_df['code'] == code]
        is_death = sig.iloc[0]['is_daily_macd_death_cross'] if not sig.empty else 0
        reason = None
        if profit <= PARAMS['stop_loss_pct']:
            reason = f'硬止损 ({profit*100:.1f}%)'
        elif profit >= PARAMS['take_profit_pct']:
            reason = f'硬止盈 ({profit*100:.1f}%)'
        elif hold_days >= PARAMS['max_hold_days']:
            reason = f'持有{PARAMS["max_hold_days"]}天'
        elif hold_days > 5 and is_death == 1:
            reason = '日线MACD死叉'
        if reason:
            sells.append({
                'code': code, 'code_name': pos['code_name'], 'reason': reason,
                'current_price': current_price, 'cost_price': cost,
                'profit_pct': profit, 'hold_days': hold_days
            })
    return sells

# =====================================================
# 买入建议
# =====================================================
def generate_buy_advice(signals_df, positions_df, sell_history_df):
    hold_codes = set(positions_df['code']) if not positions_df.empty else set()
    candidates = []
    for _, row in signals_df.iterrows():
        code = row['code']
        debug = (code == 'sh.605228')
        if debug:
            print(f"\n=== 调试 神通科技 (sh.605228) ===")
        
        # 1. 已持仓检查
        if code in hold_codes:
            if debug: print("拦截：已持仓")
            continue
        if debug: print("✅ 未持仓")
        
        # 2. 信号阶段
        if row['signal_phase'] not in PARAMS['allowed_phases']:
            if debug: print(f"拦截：信号阶段 {row['signal_phase']} 不在允许列表")
            continue
        if debug: print(f"✅ 信号阶段: {row['signal_phase']}")
        
        # 3. 风险计数
        if row['risk_count'] > PARAMS['max_risk']:
            if debug: print(f"拦截：风险计数 {row['risk_count']} > {PARAMS['max_risk']}")
            continue
        if debug: print(f"✅ 风险计数: {row['risk_count']}")
        
        # 4. 追高过滤 - gain_3d
        if row.get('gain_3d') is None:
            if debug: print("拦截：gain_3d 为 None")
            continue
        if row['gain_3d'] >= PARAMS['max_gain_3d']:
            if debug: print(f"拦截：gain_3d {row['gain_3d']:.4f} >= {PARAMS['max_gain_3d']}")
            continue
        if debug: print(f"✅ gain_3d: {row['gain_3d']:.4f}")
        
        # 5. 追高过滤 - gain_5d
        if row.get('gain_5d') is None:
            if debug: print("拦截：gain_5d 为 None")
            continue
        if row['gain_5d'] >= PARAMS['max_gain_5d']:
            if debug: print(f"拦截：gain_5d {row['gain_5d']:.4f} >= {PARAMS['max_gain_5d']}")
            continue
        if debug: print(f"✅ gain_5d: {row['gain_5d']:.4f}")
        
        # 6. 追高过滤 - dist_20d_high
        if row.get('dist_20d_high') is None:
            if debug: print("拦截：dist_20d_high 为 None")
            continue
        if row['dist_20d_high'] < PARAMS['min_dist_20d']:
            if debug: print(f"拦截：dist_20d_high {row['dist_20d_high']:.4f} < {PARAMS['min_dist_20d']}")
            continue
        if debug: print(f"✅ dist_20d_high: {row['dist_20d_high']:.4f}")
        
        # 7. 追高过滤 - rsi6
        if row.get('rsi6') is None:
            if debug: print("拦截：rsi6 为 None")
            continue
        if row['rsi6'] >= PARAMS['max_rsi6']:
            if debug: print(f"拦截：rsi6 {row['rsi6']:.2f} >= {PARAMS['max_rsi6']}")
            continue
        if debug: print(f"✅ rsi6: {row['rsi6']:.2f}")
        
        # 8. 追高过滤 - prev_daily_gain
        if row.get('prev_daily_gain') is None:
            if debug: print("拦截：prev_daily_gain 为 None")
            continue
        if row['prev_daily_gain'] > PARAMS['max_daily_gain']:
            if debug: print(f"拦截：prev_daily_gain {row['prev_daily_gain']:.4f} > {PARAMS['max_daily_gain']}")
            continue
        if debug: print(f"✅ prev_daily_gain: {row['prev_daily_gain']:.4f}")
        
        # 9. 顶背离冷却
        penalty = row.get('top_div_cooling_penalty') or 0
        if penalty <= -99999:
            if debug: print(f"拦截：顶背离冷却期 (penalty={penalty})")
            continue
        if debug: print(f"✅ 冷却扣分: {penalty}")
        
        # 10. 共振与质量等级
        has_res = (row.get('weekly_golden_strict') == 1) or (row.get('weekly_golden_loose') == 1)
        if debug: print(f"共振状态: strict={row.get('weekly_golden_strict')}, loose={row.get('weekly_golden_loose')}, has_res={has_res}")
        if has_res:
            if row['quality_grade'] not in ['A级', 'B级']:
                if debug: print(f"拦截：有共振但质量等级为 {row['quality_grade']}，要求 A/B 级")
                continue
            if row['total_score_core'] < PARAMS['min_score']:
                if debug: print(f"拦截：有共振但得分 {row['total_score_core']} < {PARAMS['min_score']}")
                continue
            if debug: print(f"✅ 共振质量通过: {row['quality_grade']}, 得分 {row['total_score_core']}")
        else:
            if row['quality_grade'] != 'A级':
                if debug: print(f"拦截：无共振要求 A 级，实际 {row['quality_grade']}")
                continue
            if row['total_score_core'] < PARAMS['min_score_non_res']:
                if debug: print(f"拦截：无共振得分 {row['total_score_core']} < {PARAMS['min_score_non_res']}")
                continue
            if debug: print(f"✅ 无共振质量通过: A级, 得分 {row['total_score_core']}")
        
        # 11. 卖出冷却期（简化，如有需要可从 sell_history_df 获取）
        # 注意：这里可根据实际 sell_history_df 结构实现，暂时跳过
        if debug: print("✅ 冷却期通过（未实现详细检查）")
        
        # 通过所有过滤，计算排序分并加入候选
        if debug: print("🎉 通过所有过滤！加入候选池")
        resonance = 120 if row.get('weekly_golden_strict') else (80 if row.get('weekly_golden_loose') else 0)
        base = row['total_score_core'] * 0.5
        phase = 20 if row['signal_phase'] == '已金叉' else 10
        score = resonance + base + phase + penalty
        pct = PARAMS['base_pct']
        if row['quality_grade'] == 'A级' and row.get('weekly_golden_strict') == 1 and row['risk_count'] == 0:
            pct = PARAMS['enhanced_pct']
        candidates.append((score, row, pct))
    
    # 排序与截取（保持原有逻辑）
    candidates.sort(key=lambda x: x[0], reverse=True)
    slots = PARAMS['max_positions'] - len(hold_codes)
    if slots < 0:
        slots = 0
    buys = [{'score': c[0], 'code': c[1]['code'], 'code_name': c[1]['code_name'],
             'signal_phase': c[1]['signal_phase'], 'total_score': c[1]['total_score_core'],
             'quality': c[1]['quality_grade'], 'resonance': '严格' if c[1].get('weekly_golden_strict') else ('宽松' if c[1].get('weekly_golden_loose') else '无'),
             'suggested_pct': c[2], 'penalty': c[1].get('top_div_cooling_penalty'),
             'gain_3d': c[1].get('gain_3d'), 'rsi6': c[1].get('rsi6')} for c in candidates[:slots]]
    watches = [{'code': c[1]['code'], 'code_name': c[1]['code_name'],
                'signal_phase': c[1]['signal_phase'], 'total_score': c[1]['total_score_core'],
                'quality': c[1]['quality_grade'], 'resonance': '严格' if c[1].get('weekly_golden_strict') else ('宽松' if c[1].get('weekly_golden_loose') else '无'),
                'penalty': c[1].get('top_div_cooling_penalty'),
                'gain_3d': c[1].get('gain_3d'), 'rsi6': c[1].get('rsi6')} for c in candidates[slots:slots+5]]
    
    print("\n=== 最终候选池（按排序分降序）===")
    for i, (score, row, pct) in enumerate(candidates, 1):
        resonance_type = '严格' if row.get('weekly_golden_strict') else ('宽松' if row.get('weekly_golden_loose') else '无')
        print(f"{i}. {row['code']} {row['code_name']} 得分={score:.2f} 共振={resonance_type}")
    print("===================================\n")
    return buys, watches
# =====================================================
# 保存建议
# =====================================================
def save_advice_to_db(signal_date, trade_date, sells, buys, watches):
    execute_sql("DELETE FROM dbo.daily_advice WHERE signal_date = %s", (signal_date,))
    for i, s in enumerate(sells, 1):
        execute_sql("""
            INSERT INTO dbo.daily_advice (signal_date, trade_date, advice_type, priority, code, code_name, sell_reason)
            VALUES (%s, %s, 'SELL', %s, %s, %s, %s)
        """, (signal_date, trade_date, i, s['code'], s['code_name'], s['reason']))
    for i, b in enumerate(buys, 1):
        execute_sql("""
            INSERT INTO dbo.daily_advice (signal_date, trade_date, advice_type, priority, code, code_name,
                signal_phase, total_score_core, quality_grade, resonance_level, suggested_position_pct,
                top_div_cooling_penalty, gain_3d, rsi6)
            VALUES (%s, %s, 'BUY', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (signal_date, trade_date, i, b['code'], b['code_name'],
              b['signal_phase'], b['total_score'], b['quality'], b['resonance'],
              b['suggested_pct']*100, b['penalty'], b['gain_3d'], b['rsi6']))
    for i, w in enumerate(watches, 1):
        execute_sql("""
            INSERT INTO dbo.daily_advice (signal_date, trade_date, advice_type, priority, code, code_name,
                signal_phase, total_score_core, quality_grade, resonance_level,
                top_div_cooling_penalty, gain_3d, rsi6)
            VALUES (%s, %s, 'WATCH', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (signal_date, trade_date, i, w['code'], w['code_name'],
              w['signal_phase'], w['total_score'], w['quality'], w['resonance'],
              w['penalty'], w['gain_3d'], w['rsi6']))

# =====================================================
# 打印Markdown
# =====================================================
def print_markdown(sells, buys, watches, signal_date, trade_date):
    print(f"\n## 📅 交易建议报告\n")
    print(f"**信号日期**：{signal_date}  \n**建议交易日期**：{trade_date}\n")
    if sells:
        print("### 🚨 建议卖出\n")
        print("| 代码 | 名称 | 卖出原因 | 当前价 | 成本价 | 盈亏% | 持有天数 |")
        print("|------|------|----------|--------|--------|-------|----------|")
        for s in sells:
            print(f"| {s['code']} | {s['code_name']} | {s['reason']} | {s['current_price']:.2f} | {s['cost_price']:.2f} | {s['profit_pct']*100:.1f}% | {s['hold_days']} |")
    else:
        print("### 🚨 建议卖出：无\n")
    if buys:
        print("\n### 🛒 建议买入\n")
        print("| 优先级 | 代码 | 名称 | 信号 | 总分 | 质量 | 共振 | 建议仓位 | 扣分 | 3日涨幅 | RSI6 |")
        print("|--------|------|------|------|------|------|------|----------|------|---------|-------|")
        for i, b in enumerate(buys, 1):
            print(f"| {i} | {b['code']} | {b['code_name']} | {b['signal_phase']} | {b['total_score']} | {b['quality']} | {b['resonance']} | {b['suggested_pct']*100:.0f}% | {b['penalty']:.0f} | {b['gain_3d']*100:.1f}% | {b['rsi6']:.1f} |")
    else:
        print("\n### 🛒 建议买入：无\n")
    if watches:
        print("\n### 👀 备选观察\n")
        print("| 代码 | 名称 | 信号 | 总分 | 质量 | 共振 | 扣分 | 3日涨幅 | RSI6 |")
        print("|------|------|------|------|------|------|------|---------|-------|")
        for w in watches:
            print(f"| {w['code']} | {w['code_name']} | {w['signal_phase']} | {w['total_score']} | {w['quality']} | {w['resonance']} | {w['penalty']:.0f} | {w['gain_3d']*100:.1f}% | {w['rsi6']:.1f} |")
    else:
        print("\n### 👀 备选观察：无\n")

# =====================================================
# 主函数
# =====================================================
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', type=str, help='信号日期 YYYY-MM-DD')
    parser.add_argument('--next-date', type=str, help='手动指定下一个交易日 YYYY-MM-DD（当自动查找失败时）')
    args = parser.parse_args()
    print("脚本开始执行...")
    if args.date:
        signal_date = as_date(args.date)
    else:
        signal_date = get_latest_trade_date()
        print(f"自动获取最近交易日：{signal_date}")
    try:
        trade_date = get_next_trade_date(signal_date, args.next_date)
    except ValueError as e:
        print(e)
        return
    print(f"信号日期: {signal_date}, 建议交易日期: {trade_date}")
    signals = read_sql(f"""
        SELECT code, code_name, signal_phase, total_score_core, quality_grade, risk_count,
               weekly_golden_strict, weekly_golden_loose,
               gain_3d, gain_5d, dist_20d_high, rsi6, prev_daily_gain,
               top_div_cooling_penalty, is_daily_macd_death_cross
        FROM dbo.divergence_signal_history_v2
        WHERE analysis_date = '{signal_date}'
    """)
    if signals.empty:
        print(f"警告：{signal_date} 没有信号数据，请先生成信号。")
    else:
        print(f"读取到 {len(signals)} 条信号记录。")
    positions = read_sql("SELECT * FROM dbo.my_positions")
    print(f"当前持仓 {len(positions)} 只股票。")
    sell_history = read_sql("""
        SELECT code, MAX(trade_date) AS last_sell_date
        FROM dbo.backtest_trade_records
        WHERE trade_type = 'SELL' AND backtest_id = 'local_sim'
        GROUP BY code
    """)
    sells = generate_sell_advice(signal_date, trade_date, signals, positions)
    buys, watches = generate_buy_advice(signals, positions, sell_history)
    save_advice_to_db(signal_date, trade_date, sells, buys, watches)
    print_markdown(sells, buys, watches, signal_date, trade_date)
    print("\n✅ 建议已存入 daily_advice 表。")

if __name__ == '__main__':
    main()
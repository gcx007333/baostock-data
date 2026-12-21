# src/backtesting/daily_signal_test.py
# -*- coding: utf-8 -*-
"""
日线金叉策略回测（方案B - 等比缩放版）
- 周线MA5/10 → 日线ma5/50
- 买入价：次日开盘价
- 卖出价：持仓期满第2天收盘价（kline_daily）
- 记录原始收益率和扣除成本后的净收益率
"""

import configparser
import sqlite3
import datetime
import argparse
import numpy as np

# ==================== 配置读取 ====================
config = configparser.ConfigParser()
config.read('config.ini')
DB_PATH = config.get('database', 'path', fallback='data/database/BaoStockData.db')

# ==================== 全局常量 ====================
INDEX_CODE = 'sh.000001'               # 上证指数代码
COMMISSION_RATE = 0.0003                # 佣金费率 万三
STAMP_DUTY_RATE = 0.001                 # 印花税税率 千一（卖出单边）
INITIAL_CAPITAL = 3_000_000             # 初始资金 300万元

# ==================== 辅助函数 ====================
def get_daily_dates(conn, start_date, end_date):
    """获取指定日期范围内的所有交易日"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT date
        FROM kline_daily
        WHERE date BETWEEN ? AND ?
        ORDER BY date
    """, (start_date, end_date))
    return [row[0] for row in cursor.fetchall()]

def get_nth_trading_day(conn, code, start_date, n):
    """获取 start_date 之后第 n 个交易日"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT date
        FROM kline_daily
        WHERE code = ? AND date > ?
        ORDER BY date
        LIMIT 1 OFFSET ?
    """, (code, start_date, n-1))
    row = cursor.fetchone()
    return row[0] if row else None

def get_index_price_daily(conn, code, date):
    """获取指定日期的日线收盘价"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT close
        FROM kline_daily
        WHERE code = ? AND date = ?
    """, (code, date))
    row = cursor.fetchone()
    return row[0] if row else None

def get_stock_price_daily(conn, code, date):
    """获取指定日期的日线收盘价"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT close
        FROM kline_daily
        WHERE code = ? AND date = ?
    """, (code, date))
    row = cursor.fetchone()
    return row[0] if row else None

def get_next_trading_day_open(conn, code, start_date):
    """获取 start_date 之后第一个交易日的开盘价及日期"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT open, date
        FROM kline_daily
        WHERE code = ? AND date > ?
        ORDER BY date
        LIMIT 1
    """, (code, start_date))
    row = cursor.fetchone()
    return (row[0], row[1]) if row else (None, None)

def get_nth_trading_day_from_date(conn, code, start_date, n):
    """
    从 start_date 开始，找第 n 个交易日的日期
    n 为持仓天数（≥1），返回的日期有日线数据，否则返回 None
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT date
        FROM kline_daily
        WHERE code = ? AND date > ?
        ORDER BY date
        LIMIT 1 OFFSET ?
    """, (code, start_date, n-1))
    row = cursor.fetchone()
    return row[0] if row else None

def count_trading_days_between(conn, code, start_date, end_date):
    """计算某股票在 start_date 和 end_date 之间的交易日个数（不包括 start_date，包括 end_date）"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*) FROM kline_daily
        WHERE code = ? AND date > ? AND date <= ?
    """, (code, start_date, end_date))
    return cursor.fetchone()[0]

def build_strategy_sql(target_date):
    """
    构造日线策略查询语句（方案B - 等比缩放）
    返回“即将金叉_一般信号”且过去4日涨幅跑赢大盘的股票
    """
    sql = f"""
WITH 
target_date AS (
    SELECT '{target_date}' as analysis_date
),

-- 1. 日线LAG（用于日线金叉判断）
daily_with_lag AS (
    SELECT 
        code,
        date,
        ma5,
        ma10,
		ma30,
		open,
        close,
		high,
        low,
        volume,
        turn,
		dif,
		dea,
		macd,
        LAG(ma5) OVER (PARTITION BY code ORDER BY date) as prev_ma5,
        LAG(ma10) OVER (PARTITION BY code ORDER BY date) as prev_ma10,
        LAG(volume) OVER (PARTITION BY code ORDER BY date) as prev_volume,
		LAG(dif) OVER (PARTITION BY code ORDER BY date) as prev_dif,    -- 前一周dif
        LAG(dea) OVER (PARTITION BY code ORDER BY date) as prev_dea,    -- 前一周dea
        LAG(macd) OVER (PARTITION BY code ORDER BY date) as prev_macd,   -- 前一周macd柱
		LAG(close) OVER (PARTITION BY code ORDER BY date) as prev_close,
		LAG(open) OVER (PARTITION BY code ORDER BY date) as prev_open,
		LAG(high) OVER (PARTITION BY code ORDER BY date) as prev_high,
		LAG(low) OVER (PARTITION BY code ORDER BY date) as prev_low
    FROM kline_daily
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),

current_day AS (
    SELECT *
    FROM daily_with_lag
    WHERE date = (SELECT analysis_date FROM target_date)
),

-- 2. 从预计算表获取股票20日涨幅
stock_ret AS (
    SELECT code, ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE date = t.analysis_date
),

-- 3. 获取指数20日涨幅
index_ret_sh AS (
    SELECT ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE code = 'sh.000001' AND date = t.analysis_date
),
index_ret_sz AS (
    SELECT ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE code = 'sz.399001' AND date = t.analysis_date
),

-- 4. 获取指数当日收盘价和30日均线
index_sh_today AS (
    SELECT close, ma30
    FROM kline_daily
    WHERE code = 'sh.000001' AND date = (SELECT analysis_date FROM target_date)
),
index_sz_today AS (
    SELECT close, ma30
    FROM kline_daily
    WHERE code = 'sz.399001' AND date = (SELECT analysis_date FROM target_date)
),

-- 5. 计算“即将金叉”信号（日线版）
golden_cross_before AS (
    SELECT 
        cd.code,
        cd.date,
        cd.ma5,
        cd.ma10,
        cd.ma30,
        cd.close,
        cd.low,
        cd.high,
        cd.volume,
        cd.prev_ma5,
        cd.prev_ma10,
        cd.dif,
        cd.dea,
        cd.prev_dif,
        cd.prev_dea,
        CASE 
            WHEN cd.ma5 >= cd.ma10 * 0.997 
                 AND cd.prev_ma5 < cd.prev_ma10 * 0.997
            THEN 1 ELSE 0 
        END as is_before_cross,
        -- MACD即将死叉判断（与周线逻辑一致）
        CASE 
            WHEN cd.dif <= cd.prev_dif AND cd.dea >= cd.prev_dea THEN 1
            ELSE 0 
        END as is_macd_death_risk,
        -- 异常波动（阈值降低：日线波动一般小于周线）
        CASE 
            WHEN (cd.high - cd.low)/cd.close > 0.10 AND cd.open > cd.close THEN 1
            ELSE 0
        END as is_irregular_wave,
        -- 连续下跌并创新低
        CASE
            WHEN cd.prev_open > cd.prev_close 
                 AND cd.open < cd.close 
                 AND cd.close < cd.prev_close
            THEN 1
            ELSE 0
        END as is_continuous_fall,
        -- 收在均线下
        CASE
            WHEN cd.close < cd.ma5 * 0.99  -- 适当放宽条件
            THEN 1
            ELSE 0
        END as is_under_ma5,
        -- 低价股（条件不变）
        CASE
            WHEN cd.close < 4 
            THEN 1
            ELSE 0
        END as is_cheep,
        ROUND((cd.ma5 - cd.ma10) / cd.ma10 * 100, 3) as ma_diff_percent,
        ROUND((cd.ma5 - cd.prev_ma5) / NULLIF(cd.prev_ma5, 0) * 100, 3) as ma5_growth_rate
    FROM current_day cd
),

-- 6. 合并数据
final_candidates AS (
    SELECT 
        gcb.*,
        sr.ret_20d as stock_ret_20d,
        CASE 
            WHEN SUBSTR(gcb.code, 1, 2) = 'sh' THEN ir_sh.ret_20d
            WHEN SUBSTR(gcb.code, 1, 2) = 'sz' THEN ir_sz.ret_20d
            ELSE NULL
        END as index_ret_20d,
        CASE 
            WHEN SUBSTR(gcb.code, 1, 2) = 'sh' THEN ish.close
            WHEN SUBSTR(gcb.code, 1, 2) = 'sz' THEN isz.close
            ELSE NULL
        END as index_close,
        CASE 
            WHEN SUBSTR(gcb.code, 1, 2) = 'sh' THEN ish.ma30
            WHEN SUBSTR(gcb.code, 1, 2) = 'sz' THEN isz.ma30
            ELSE NULL
        END as index_ma30
    FROM golden_cross_before gcb
    LEFT JOIN stock_ret sr ON gcb.code = sr.code
    LEFT JOIN index_ret_sh ir_sh ON 1=1
    LEFT JOIN index_ret_sz ir_sz ON 1=1
    CROSS JOIN index_sh_today ish
    CROSS JOIN index_sz_today isz
    WHERE gcb.is_before_cross = 1
      AND gcb.is_macd_death_risk = 0
      AND gcb.is_irregular_wave = 0
      AND gcb.is_continuous_fall = 0
      AND gcb.is_under_ma5 = 0
      AND gcb.is_cheep = 0
)

-- 最终输出
SELECT 
    sb.code_name,
    fc.code,
    fc.date,
    fc.ma5,
    fc.ma10,
    fc.close,
    fc.low,
    fc.ma_diff_percent,
    fc.ma5_growth_rate,
    ROUND((fc.close - fc.ma5) / fc.ma5 * 100, 3) as price_to_ma5_pct,
    '即将金叉' as signal_type,
    CASE 
        WHEN fc.ma5_growth_rate > 0 AND fc.close > fc.ma5 THEN '强势信号'
        ELSE '一般信号'
    END as signal_strength,
    fc.stock_ret_20d,
    fc.index_ret_20d,
    fc.index_close,
    fc.index_ma30,
    CASE 
        WHEN fc.stock_ret_20d > fc.index_ret_20d THEN 1 
        ELSE 0 
    END as beat_index
FROM final_candidates fc 
LEFT JOIN stock_basic sb ON sb.code = fc.code
WHERE 1=1
  AND sb.code_name NOT LIKE '%ST%'
  AND fc.ma10 < fc.prev_ma10  -- ma10仍在下降（保持原逻辑）
  AND signal_strength = '一般信号'
  AND fc.stock_ret_20d > fc.index_ret_20d
  AND fc.stock_ret_20d IS NOT NULL
  AND fc.index_ret_20d IS NOT NULL
  -- 市场过滤：指数 > 20日均线
  AND fc.index_close > fc.index_ma30
  -- 股票过滤
  AND fc.code NOT LIKE 'sh.688%'
  AND fc.code NOT LIKE 'sz.300%'
  AND fc.code NOT LIKE 'sz.399%';
"""
    return sql

# ==================== 绩效指标函数（与周线版本相同） ====================
def calculate_drawdown(equity_curve):
    """计算最大回撤（输入为净值序列）"""
    peak = np.maximum.accumulate(equity_curve)
    drawdown = (peak - equity_curve) / peak
    return np.max(drawdown)

def calculate_metrics(asset_values, index_values, dates, risk_free=0.0):
    """
    计算绩效指标
    asset_values: 策略每日资产序列（包括起始点）
    index_values: 指数每日价格序列（与资产序列日期对齐）
    dates: 对应日期列表（第一个为起始日期，后面为每日结束日期）
    """
    # 日收益率序列
    asset_returns = [asset_values[i]/asset_values[i-1] - 1 for i in range(1, len(asset_values))]
    index_returns = [index_values[i]/index_values[i-1] - 1 for i in range(1, len(index_values))]
    excess_returns = [a - i for a, i in zip(asset_returns, index_returns)]

    # 总收益率
    total_return = asset_values[-1] / asset_values[0] - 1
    index_total_return = index_values[-1] / index_values[0] - 1
    excess_total = total_return - index_total_return

    # 年化收益率（实际天数）
    start_date = datetime.datetime.strptime(dates[0], '%Y-%m-%d')
    end_date = datetime.datetime.strptime(dates[-1], '%Y-%m-%d')
    days = (end_date - start_date).days
    years = days / 365.0
    annual_return = (1 + total_return) ** (1 / years) - 1 if years > 0 else 0

    # 年化波动率（日度数据年化乘√252）
    annual_vol = np.std(asset_returns, ddof=1) * np.sqrt(252) if len(asset_returns) > 1 else 0

    # 夏普比率
    sharpe = (annual_return - risk_free) / annual_vol if annual_vol > 0 else 0

    # 最大回撤
    max_drawdown = calculate_drawdown(asset_values)

    # 超额收益相关
    excess_annual_return = (1 + excess_total) ** (1 / years) - 1 if years > 0 else 0
    excess_annual_vol = np.std(excess_returns, ddof=1) * np.sqrt(252) if len(excess_returns) > 1 else 0
    info_ratio = (np.mean(excess_returns) / np.std(excess_returns, ddof=1)) * np.sqrt(252) if np.std(excess_returns, ddof=1) > 0 else 0

    # 胜率
    win_rate = np.mean(np.array(asset_returns) > 0) if asset_returns else 0
    excess_win_rate = np.mean(np.array(excess_returns) > 0) if excess_returns else 0
    beat_market_ratio = np.mean(np.array(asset_returns) > np.array(index_returns)) if asset_returns else 0

    metrics = {
        'start_date': dates[0],
        'end_date': dates[-1],
        'initial_capital': asset_values[0],
        'final_capital': asset_values[-1],
        'total_return': f'{total_return*100:.2f}%',
        'index_total_return': f'{index_total_return*100:.2f}%',
        'excess_total_return': f'{excess_total*100:.2f}%',
        'annual_return': f'{annual_return*100:.2f}%',
        'annual_volatility': f'{annual_vol*100:.2f}%',
        'sharpe_ratio': f'{sharpe:.2f}',
        'max_drawdown': f'{max_drawdown*100:.2f}%',
        'win_rate': f'{win_rate*100:.2f}%',
        'excess_win_rate': f'{excess_win_rate*100:.2f}%',
        'beat_market_ratio': f'{beat_market_ratio*100:.2f}%',
        'info_ratio': f'{info_ratio:.2f}',
    }
    return metrics

def create_summary_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS backtest_summary_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_date TEXT,
            end_date TEXT,
            hold_days INTEGER,
            initial_capital REAL,
            final_capital REAL,
            total_return REAL,
            index_total_return REAL,
            excess_total_return REAL,
            annual_return REAL,
            annual_volatility REAL,
            sharpe_ratio REAL,
            max_drawdown REAL,
            win_rate REAL,
            excess_win_rate REAL,
            beat_market_ratio REAL,
            info_ratio REAL,
            update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()

def create_trade_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trade_details_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER,
            buy_date TEXT,
            sell_date TEXT,
            code TEXT,
            stock_name TEXT,
            buy_open REAL,
            sell_close REAL,
            shares INTEGER,
            invested REAL,
            proceeds REAL,
            net_profit REAL,
            raw_return REAL,
            net_return REAL,
            hold_days INTEGER,
            update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(run_id) REFERENCES backtest_summary_daily(id)
        )
    """)
    conn.commit()

def insert_summary(conn, metrics, hold_days):
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO backtest_summary_daily (
            start_date, end_date, hold_days, initial_capital, final_capital,
            total_return, index_total_return, excess_total_return,
            annual_return, annual_volatility, sharpe_ratio, max_drawdown,
            win_rate, excess_win_rate, beat_market_ratio, info_ratio
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        metrics['start_date'],
        metrics['end_date'],
        hold_days,
        metrics['initial_capital'],
        metrics['final_capital'],
        float(metrics['total_return'].rstrip('%')) / 100,
        float(metrics['index_total_return'].rstrip('%')) / 100,
        float(metrics['excess_total_return'].rstrip('%')) / 100,
        float(metrics['annual_return'].rstrip('%')) / 100,
        float(metrics['annual_volatility'].rstrip('%')) / 100,
        float(metrics['sharpe_ratio']),
        float(metrics['max_drawdown'].rstrip('%')) / 100,
        float(metrics['win_rate'].rstrip('%')) / 100,
        float(metrics['excess_win_rate'].rstrip('%')) / 100,
        float(metrics['beat_market_ratio'].rstrip('%')) / 100,
        float(metrics['info_ratio'])
    ))
    conn.commit()
    return cursor.lastrowid

# ==================== 主回测函数 ====================
def main(start_date, end_date, hold_days):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # 扩展日期范围，确保有足够的前后数据
    start_dt = datetime.datetime.strptime(start_date, '%Y-%m-%d')
    extended_start = (start_dt - datetime.timedelta(days=120)).strftime('%Y-%m-%d')  # 需要更多历史数据计算均线
    end_dt = datetime.datetime.strptime(end_date, '%Y-%m-%d')
    extended_end = (end_dt + datetime.timedelta(days=hold_days+30)).strftime('%Y-%m-%d')

    # 获取所有交易日日期（作为时间轴）
    all_daily_dates = get_daily_dates(conn, extended_start, extended_end)
    if len(all_daily_dates) < 2:
        print("日线数据不足，无法回测")
        return

    # 预获取指数每日价格（用于后续计算）
    index_prices = {}
    for d in all_daily_dates:
        price = get_index_price_daily(conn, INDEX_CODE, d)
        if price is not None:
            index_prices[d] = price

    # 获取信号日期（仅限用户指定区间）
    signal_dates = [d for d in all_daily_dates if start_date <= d <= end_date]
    signal_dict = {}  # 日期 -> [(code, name), ...]
    for sd in signal_dates:
        sql = build_strategy_sql(sd)
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall()
        stocks = [(row['code'], row['code_name']) for row in rows]
        signal_dict[sd] = stocks
        if stocks:
            print(f"{sd}: {len(stocks)}个信号")

    # 初始化子账户（日线版本使用hold_days个子账户轮转）
    N = hold_days
    sub_accounts = [{'cash': INITIAL_CAPITAL / N, 'holdings': []} for _ in range(N)]
    current_sub_idx = 0

    # 用于收集交易明细和资产曲线
    trades = []
    asset_history = []   # (date, total_asset)
    index_history = []   # (date, index_price)

    # 构建前一日日期映射（信号日 -> 买入日）
    # 信号日是T日，买入日是T+1日
    date_to_prev = {all_daily_dates[i]: all_daily_dates[i-1] for i in range(1, len(all_daily_dates))}

    # 遍历每个交易日（cur_date 作为买入日/卖出日/估值日）
    for cur_date in all_daily_dates:
        # 1. 卖出到期的股票
        for sub in sub_accounts:
            to_remove = []
            for holding in sub['holdings']:
                if holding['sell_date'] == cur_date:
                    sell_close = get_stock_price_daily(conn, holding['code'], cur_date)
                    if sell_close is None:
                        # 停牌无法卖出，跳过
                        continue

                    shares = holding['shares']
                    buy_open = holding['buy_open']
                    # 计算成本与回收
                    cost = shares * buy_open
                    commission_buy = cost * COMMISSION_RATE
                    total_cost = cost + commission_buy
                    proceeds = shares * sell_close
                    commission_sell = proceeds * COMMISSION_RATE
                    stamp_duty = proceeds * STAMP_DUTY_RATE
                    net_proceeds = proceeds - commission_sell - stamp_duty
                    net_profit = net_proceeds - total_cost
                    net_return = net_profit / total_cost if total_cost > 0 else 0
                    raw_return = (sell_close - buy_open) / buy_open if buy_open > 0 else 0

                    trades.append({
                        'buy_date': holding['buy_date'],
                        'sell_date': cur_date,
                        'code': holding['code'],
                        'stock_name': holding['stock_name'],
                        'buy_open': buy_open,
                        'sell_close': sell_close,
                        'shares': shares,
                        'invested': total_cost,
                        'proceeds': net_proceeds,
                        'net_profit': net_profit,
                        'raw_return': raw_return,
                        'net_return': net_return,
                        'hold_days': hold_days
                    })

                    sub['cash'] += net_proceeds
                    to_remove.append(holding)

            for h in to_remove:
                sub['holdings'].remove(h)

        # 2. 买入：如果当前日期有前一天的信号
        prev_date = date_to_prev.get(cur_date)
        if prev_date and prev_date in signal_dict:
            stocks = signal_dict[prev_date]
            if stocks:
                sub = sub_accounts[current_sub_idx]
                cash_available = sub['cash']
                if cash_available > 0:
                    # 过滤出可买入的股票：有今日开盘价且能确定卖出日
                    valid_stocks = []
                    for code, name in stocks:
                        buy_open, buy_date = get_next_trading_day_open(conn, code, prev_date)
                        if buy_open is None or buy_date != cur_date:  # 确保买入日就是当前日期
                            continue
                        # 计算卖出日（持有hold_days个交易日）
                        sell_date = get_nth_trading_day_from_date(conn, code, buy_date, hold_days)
                        if sell_date is None:
                            continue
                        # 确认卖出日有日线收盘价
                        if get_stock_price_daily(conn, code, sell_date) is None:
                            continue
                        valid_stocks.append((code, name, buy_open, sell_date))

                    if valid_stocks:
                        amount_per_stock = cash_available / len(valid_stocks)
                        for code, name, buy_open, sell_date in valid_stocks:
                            shares = int(amount_per_stock // (buy_open * 100)) * 100
                            if shares == 0:
                                continue
                            cost = shares * buy_open
                            commission = cost * COMMISSION_RATE
                            total_cost = cost + commission
                            if total_cost > sub['cash']:
                                continue
                            sub['cash'] -= total_cost
                            sub['holdings'].append({
                                'code': code,
                                'stock_name': name,
                                'shares': shares,
                                'buy_open': buy_open,
                                'buy_date': cur_date,
                                'sell_date': sell_date
                            })
                # 轮换子账户
                current_sub_idx = (current_sub_idx + 1) % N

        # 3. 计算当前总资产（现金 + 持仓市值）
        total_asset = 0.0
        for sub in sub_accounts:
            total_asset += sub['cash']
            for h in sub['holdings']:
                price = get_stock_price_daily(conn, h['code'], cur_date)
                if price is None:
                    # 若停牌，用买入价作为近似
                    price = h['buy_open']
                total_asset += h['shares'] * price

        asset_history.append((cur_date, total_asset))
        # 记录指数价格
        index_history.append((cur_date, index_prices.get(cur_date, np.nan)))

    # 回测结束，剔除指数缺失的日期
    valid_indices = [i for i, (_, idx) in enumerate(index_history) if not np.isnan(idx)]
    if len(valid_indices) < 2:
        print("指数数据不足，无法计算")
        return
    first_valid = valid_indices[0]
    last_valid = valid_indices[-1]
    asset_history = asset_history[first_valid:last_valid+1]
    index_history = index_history[first_valid:last_valid+1]

    dates = [d for d, _ in asset_history]
    asset_values = [a for _, a in asset_history]
    index_values = [idx for _, idx in index_history]

    # 计算绩效指标
    metrics = calculate_metrics(asset_values, index_values, dates)

    # 打印结果
    print("\n" + "="*50)
    print("日线策略回测结果分析")
    print("="*50)
    for key, value in metrics.items():
        print(f"{key}: {value}")

    # 保存到数据库
    create_summary_table(conn)
    create_trade_table(conn)
    run_id = insert_summary(conn, metrics, hold_days)

    # 插入交易明细
    for trade in trades:
        conn.execute("""
            INSERT INTO trade_details_daily (
                run_id, buy_date, sell_date, code, stock_name,
                buy_open, sell_close, shares, invested, proceeds,
                net_profit, raw_return, net_return, hold_days
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            run_id,
            trade['buy_date'],
            trade['sell_date'],
            trade['code'],
            trade['stock_name'],
            trade['buy_open'],
            trade['sell_close'],
            trade['shares'],
            trade['invested'],
            trade['proceeds'],
            trade['net_profit'],
            trade['raw_return'],
            trade['net_return'],
            trade['hold_days']
        ))
    conn.commit()

    print(f"\n回测结果已保存，共 {len(trades)} 笔交易。")
    conn.close()

# ==================== 程序入口 ====================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='日线金叉策略回测（方案B - 等比缩放版）')
    parser.add_argument('--start', default='2024-01-01', help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', default='2026-02-13', help='结束日期 YYYY-MM-DD')
    parser.add_argument('--hold-days', type=int, default=2, help='持仓天数（对应周线持仓2周=2个交易日，默认2）')
    args = parser.parse_args()
    main(args.start, args.end, args.hold_days)
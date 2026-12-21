# src/backtesting/weekly_signal_test8.py
# -*- coding: utf-8 -*-
"""
周线金叉策略回测（完整版）
- 买入价：次周周一开盘价（kline_daily）
- 卖出价：持仓期满周五收盘价（kline_weekly）
- 记录原始收益率和扣除成本后的净收益率
"""

import configparser
import pymssql  # 从 sqlite3 改为 pymssql
import datetime
import argparse
import numpy as np

# ==================== 配置读取 ====================
config = configparser.ConfigParser()
config.read('config.ini')
# 改为 SQL Server 配置
DB_SERVER = config.get('sqlserver', 'server', fallback='localhost')
DB_NAME = config.get('sqlserver', 'database', fallback='BaoStockData')
# 使用 Windows 身份验证，不需要用户名密码

# ==================== 全局常量 ====================
INDEX_CODE = 'sh.000001'               # 上证指数代码
COMMISSION_RATE = 0.0003                # 佣金费率 万三
STAMP_DUTY_RATE = 0.001                 # 印花税税率 千一（卖出单边）
INITIAL_CAPITAL = 3_000_000             # 初始资金 300万元

# ==================== 原有辅助函数（保持不变）====================
def get_weekly_dates(conn, start_date, end_date):
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT [date]
        FROM kline_weekly
        WHERE [date] BETWEEN %s AND %s
        ORDER BY [date]
    """, (start_date, end_date))
    return [row[0] for row in cursor.fetchall()]

def get_nth_weekly_date(conn, code, start_date, n):
    cursor = conn.cursor()
    cursor.execute("""
        SELECT [date]
        FROM kline_weekly
        WHERE [code] = %s AND [date] > %s
        ORDER BY [date]
        OFFSET %s ROWS FETCH NEXT 1 ROWS ONLY
    """, (code, start_date, n-1))
    row = cursor.fetchone()
    return row[0] if row else None

def get_index_price(conn, code, date):
    cursor = conn.cursor()
    cursor.execute("""
        SELECT [close]
        FROM kline_weekly
        WHERE [code] = %s AND [date] = %s
    """, (code, date))
    row = cursor.fetchone()
    return row[0] if row else None

def get_stock_price_weekly(conn, code, date):
    """获取指定日期的周线收盘价"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT [close]
        FROM kline_weekly
        WHERE [code] = %s AND [date] = %s
    """, (code, date))
    row = cursor.fetchone()
    return row[0] if row else None

def get_next_monday_open(conn, code, start_date):
    """获取 start_date 之后第一个周一的开盘价及日期"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT [open], [date]
        FROM kline_daily
        WHERE [code] = %s AND [date] > %s AND DATEPART(weekday, [date]) = 2  -- 周一
        ORDER BY [date]
        OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY
    """, (code, start_date))
    row = cursor.fetchone()
    return (row[0], row[1]) if row else (None, None)

def get_nth_friday_from_date(conn, code, start_date, n):
    """
    从 start_date（周一）开始，找第 n 个周五的周线日期
    n 为持仓周数（≥1），返回的日期有周线数据，否则返回 None
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT [date]
        FROM kline_weekly
        WHERE [code] = %s AND [date] > %s
        ORDER BY [date]
        OFFSET %s ROWS FETCH NEXT 1 ROWS ONLY
    """, (code, start_date, n-1))
    row = cursor.fetchone()
    return row[0] if row else None

def count_weekly_dates_between(conn, code, start_date, end_date):
    """计算某股票在 start_date 和 end_date 之间的周线日期个数（不包括 start_date，包括 end_date）"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*) FROM kline_weekly
        WHERE [code] = %s AND [date] > %s AND [date] <= %s
    """, (code, start_date, end_date))
    return cursor.fetchone()[0]

def build_strategy_sql(target_date):
    """
    构造查询语句：返回“即将金叉_一般信号”且过去20日涨幅跑赢大盘的股票
    （与原脚本完全一致，只保留有效信号）
    """
    sql = f"""
WITH 
target_date AS (
    SELECT '{target_date}' as analysis_date
),

-- 1. 周线LAG（用于周线金叉判断，数据量小无需预计算）
week_with_lag AS (
    SELECT 
        [code],
        [date],
        [ma5],
        [ma10],
		[ma30],
		[open],
        [close],
		[high],
        [low],
        [volume],
        [turn],
		[dif],
		[dea],
		[macd],
        LAG([ma5]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_ma5,
        LAG([ma10]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_ma10,
        LAG([volume]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_volume,
		LAG([dif]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_dif,    -- 前一周dif
        LAG([dea]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_dea,    -- 前一周dea
        LAG([macd]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_macd,   -- 前一周macd柱
		LAG([close]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_close,
		LAG([open]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_open,
		LAG([high]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_high,
		LAG([low]) OVER (PARTITION BY [code] ORDER BY [date]) as prev_low
    FROM kline_weekly
    WHERE [ma5] IS NOT NULL AND [ma10] IS NOT NULL
),

current_week AS (
    SELECT *
    FROM week_with_lag
    WHERE [date] = (SELECT analysis_date FROM target_date)
),

-- 2. 从预计算表获取股票20日涨幅
stock_ret AS (
    SELECT [code], [ret_20d]
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE [date] = t.analysis_date
),

-- 3. 获取指数20日涨幅（同样从预计算表获取）
index_ret_sh AS (
    SELECT [ret_20d]
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE [code] = 'sh.000001' AND [date] = t.analysis_date
),
index_ret_sz AS (
    SELECT [ret_20d]
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE [code] = 'sz.399001' AND [date] = t.analysis_date
),

-- 4. 获取指数当日收盘价和30日均线（直接从kline_daily取，单行很快）
index_sh_today AS (
    SELECT [close], [ma30]
    FROM kline_daily
    WHERE [code] = 'sh.000001' AND [date] = (SELECT analysis_date FROM target_date)
),
index_sz_today AS (
    SELECT [close], [ma30]
    FROM kline_daily
    WHERE [code] = 'sz.399001' AND [date] = (SELECT analysis_date FROM target_date)
),

-- 5. 计算“即将金叉”信号
golden_cross_before AS (
    SELECT 
        cw.[code],
        cw.[date],
        cw.[ma5],
        cw.[ma10],
		cw.[ma30],
        cw.[close],
        cw.[low],
		cw.[high],
        cw.[volume],
        cw.[prev_ma5],
        cw.[prev_ma10],
		cw.[dif],
        cw.[dea],
        cw.[prev_dif],
        cw.[prev_dea],
        CASE 
            WHEN cw.[ma5] >= cw.[ma10] * 0.99 
                 AND cw.[prev_ma5] < cw.[prev_ma10] * 0.99
            THEN 1 ELSE 0 
        END as is_before_cross,
		-- MACD即将死叉判断（1表示有死叉风险，需排除）
        CASE 
            WHEN cw.[dif] <= cw.[prev_dif] AND cw.[dea] >= cw.[prev_dea] THEN 1  -- 即将死叉（差值小且dif下降）
            ELSE 0 
        END as is_macd_death_risk,	
		-- 异常波动
		CASE 
		    WHEN (cw.[high] - cw.[low])/cw.[close] > 0.1 AND cw.[open] > cw.[close] THEN 1
			ELSE 0
		END as is_irregular_wave,
		-- 连续下跌并创新低
		CASE
			WHEN cw.[prev_open] > cw.[prev_close] 
			 AND cw.[open] < cw.[close] 
			 AND cw.[close] < cw.[prev_close]
			THEN 1
			ELSE 0
		END as is_continuous_fall,
		-- 收在均线下
		CASE
			WHEN cw.[close] < cw.[ma5]*0.98  -- 适当放宽条件，允许略微在均线附近
			THEN 1
			ELSE 0
		END as is_under_ma5,
		-- 低价股
		CASE
			WHEN cw.[close] < 4 
			THEN 1
			ELSE 0
		END as is_cheep,
        ROUND((cw.[ma5] - cw.[ma10]) / cw.[ma10] * 100, 3) as ma_diff_percent,
        ROUND((cw.[ma5] - cw.[prev_ma5]) / NULLIF(cw.[prev_ma5], 0) * 100, 3) as ma5_growth_rate
    FROM current_week cw
),

-- 6. 合并数据
final_candidates AS (
    SELECT 
        gcb.*,
        sr.[ret_20d] as stock_ret_20d,
        CASE 
            WHEN SUBSTRING(gcb.[code], 1, 2) = 'sh' THEN ir_sh.[ret_20d]
            WHEN SUBSTRING(gcb.[code], 1, 2) = 'sz' THEN ir_sz.[ret_20d]
            ELSE NULL
        END as index_ret_20d,
        CASE 
            WHEN SUBSTRING(gcb.[code], 1, 2) = 'sh' THEN ish.[close]
            WHEN SUBSTRING(gcb.[code], 1, 2) = 'sz' THEN isz.[close]
            ELSE NULL
        END as index_close,
        CASE 
            WHEN SUBSTRING(gcb.[code], 1, 2) = 'sh' THEN ish.[ma30]
            WHEN SUBSTRING(gcb.[code], 1, 2) = 'sz' THEN isz.[ma30]
            ELSE NULL
        END as index_ma30
    FROM golden_cross_before gcb
    LEFT JOIN stock_ret sr ON gcb.[code] = sr.[code]
    LEFT JOIN index_ret_sh ir_sh ON 1=1
    LEFT JOIN index_ret_sz ir_sz ON 1=1
    CROSS JOIN index_sh_today ish
    CROSS JOIN index_sz_today isz
    WHERE gcb.is_before_cross = 1
	  AND gcb.is_macd_death_risk = 0       -- **新增：排除MACD有死叉风险的股票**
	  AND gcb.is_irregular_wave = 0
	  AND gcb.is_continuous_fall = 0
	  AND gcb.is_under_ma5 = 0
	  AND gcb.is_cheep = 0
)

-- 最终输出
SELECT 
	sb.[code_name],
    fc.[code],
    fc.[date],
    fc.[ma5],
    fc.[ma10],
    fc.[close],
    fc.[low],
    fc.ma_diff_percent,
    fc.ma5_growth_rate,
    ROUND((fc.[close] - fc.[ma5]) / fc.[ma5] * 100, 3) as price_to_ma5_pct,
    '即将金叉' as signal_type,
    CASE 
        WHEN fc.ma5_growth_rate > 0 AND fc.[close] > fc.[ma5] THEN '强势信号'
        ELSE '一般信号'
    END as signal_strength,
    NULL as distance_last_cross,
    fc.stock_ret_20d,
    fc.index_ret_20d,
    fc.index_close,
    fc.index_ma30,
    CASE 
        WHEN fc.stock_ret_20d > fc.index_ret_20d THEN 1 
        ELSE 0 
    END as beat_index
FROM final_candidates fc 
LEFT JOIN stock_basic sb ON sb.[code] = fc.[code]
WHERE 1=1
  AND sb.[code_name] NOT Like '%ST%'
  AND fc.[ma10] < fc.[prev_ma10]
  AND signal_strength = '一般信号'
  AND fc.stock_ret_20d > fc.index_ret_20d
  AND fc.stock_ret_20d IS NOT NULL
  AND fc.index_ret_20d IS NOT NULL
  -- 市场过滤：指数 > 30日均线
  AND fc.index_close > fc.index_ma30
  -- 股票过滤
  AND fc.[code] NOT LIKE 'sh.688%'
  AND fc.[code] NOT LIKE 'sz.300%'
  AND fc.[code] NOT LIKE 'sz.399%';
"""
    return sql

# ==================== 新增辅助函数 ====================
def calculate_drawdown(equity_curve):
    """计算最大回撤（输入为净值序列）"""
    peak = np.maximum.accumulate(equity_curve)
    drawdown = (peak - equity_curve) / peak
    return np.max(drawdown)

def calculate_metrics(asset_values, index_values, dates, risk_free=0.0):
    """
    计算绩效指标
    asset_values: 策略每周资产序列（包括起始点）
    index_values: 指数每周价格序列（与资产序列日期对齐）
    dates: 对应日期列表（第一个为起始日期，后面为每周结束日期）
    """
    # 周收益率序列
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

    # 年化波动率（周度数据年化乘√52）
    annual_vol = np.std(asset_returns, ddof=1) * np.sqrt(52) if len(asset_returns) > 1 else 0

    # 夏普比率
    sharpe = (annual_return - risk_free) / annual_vol if annual_vol > 0 else 0

    # 最大回撤
    max_drawdown = calculate_drawdown(asset_values)

    # 超额收益相关
    excess_annual_return = (1 + excess_total) ** (1 / years) - 1 if years > 0 else 0
    excess_annual_vol = np.std(excess_returns, ddof=1) * np.sqrt(52) if len(excess_returns) > 1 else 0
    info_ratio = (np.mean(excess_returns) / np.std(excess_returns, ddof=1)) * np.sqrt(52) if np.std(excess_returns, ddof=1) > 0 else 0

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
        CREATE TABLE backtest_summary (
            id INT IDENTITY(1,1) PRIMARY KEY,
            start_date NVARCHAR(20),
            end_date NVARCHAR(20),
            hold_weeks INT,
            initial_capital DECIMAL(18,4),
            final_capital DECIMAL(18,4),
            total_return DECIMAL(18,6),
            index_total_return DECIMAL(18,6),
            excess_total_return DECIMAL(18,6),
            annual_return DECIMAL(18,6),
            annual_volatility DECIMAL(18,6),
            sharpe_ratio DECIMAL(18,6),
            max_drawdown DECIMAL(18,6),
            win_rate DECIMAL(10,4),
            excess_win_rate DECIMAL(10,4),
            beat_market_ratio DECIMAL(10,4),
            info_ratio DECIMAL(18,6),
            update_time DATETIME DEFAULT GETDATE()
        )
    """)
    conn.commit()

def create_trade_table(conn):
    conn.execute("""
        CREATE TABLE trade_details (
            id INT IDENTITY(1,1) PRIMARY KEY,
            run_id INT,
            buy_date NVARCHAR(20),
            sell_date NVARCHAR(20),
            code NVARCHAR(20),
            stock_name NVARCHAR(100),
            buy_open DECIMAL(18,4),
            sell_close DECIMAL(18,4),
            shares INT,
            invested DECIMAL(18,4),
            proceeds DECIMAL(18,4),
            net_profit DECIMAL(18,4),
            raw_return DECIMAL(18,6),
            net_return DECIMAL(18,6),
            hold_weeks INT,
            update_time DATETIME DEFAULT GETDATE()
            -- 外键约束稍后添加
        )
    """)
    conn.commit()

def insert_summary(conn, metrics, hold_weeks):
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO backtest_summary (
            start_date, end_date, hold_weeks, initial_capital, final_capital,
            total_return, index_total_return, excess_total_return,
            annual_return, annual_volatility, sharpe_ratio, max_drawdown,
            win_rate, excess_win_rate, beat_market_ratio, info_ratio
        ) OUTPUT INSERTED.id VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        metrics['start_date'],
        metrics['end_date'],
        hold_weeks,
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
    run_id = cursor.fetchone()[0]
    conn.commit()
    return run_id

# ==================== 主回测函数 ====================
def main(start_date, end_date, hold_weeks):
    # 使用 Windows 身份验证连接 SQL Server
    conn = pymssql.connect(
        server=DB_SERVER,
        database=DB_NAME,
        trusted_connection=True,
        as_dict=True
    )

    # 扩展日期范围，确保有足够的前后数据
    start_dt = datetime.datetime.strptime(start_date, '%Y-%m-%d')
    extended_start = (start_dt - datetime.timedelta(days=60)).strftime('%Y-%m-%d')
    end_dt = datetime.datetime.strptime(end_date, '%Y-%m-%d')
    extended_end = (end_dt + datetime.timedelta(days=hold_weeks*7+30)).strftime('%Y-%m-%d')

    # 获取所有周线日期（作为时间轴，均为周五）
    all_weekly_dates = get_weekly_dates(conn, extended_start, extended_end)
    if len(all_weekly_dates) < 2:
        print("周线数据不足，无法回测")
        return

    # 预获取指数每日价格（用于后续计算）
    index_prices = {}
    for d in all_weekly_dates:
        price = get_index_price(conn, INDEX_CODE, d)
        if price is not None:
            index_prices[d] = price

    # 获取信号日期（仅限用户指定区间）
    signal_dates = [d for d in all_weekly_dates if start_date <= d <= end_date]
    signal_dict = {}  # 日期 -> [(code, name), ...]
    for sd in signal_dates:
        sql = build_strategy_sql(sd)
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall()
        stocks = [(row['code'], row['code_name']) for row in rows]  # 假设code_name字段存在
        signal_dict[sd] = stocks
        if stocks:
            print(f"{sd}: {len(stocks)}个信号")

    # 初始化子账户
    N = hold_weeks
    sub_accounts = [{'cash': INITIAL_CAPITAL / N, 'holdings': []} for _ in range(N)]
    current_sub_idx = 0

    # 用于收集交易明细和资产曲线
    trades = []
    asset_history = []   # (date, total_asset)
    index_history = []   # (date, index_price)

    # 构建前一周日期映射（信号日 -> 买入日）
    # 信号日是上周五，买入日是本周一（即当前遍历的日期cur_date），但我们需要用cur_date去取周一开盘价
    # 所以直接使用 all_weekly_dates 的索引关系：prev_date = all_weekly_dates[i-1]，cur_date = all_weekly_dates[i]
    date_to_prev = {all_weekly_dates[i]: all_weekly_dates[i-1] for i in range(1, len(all_weekly_dates))}

    # 遍历每个周线日期（cur_date 作为买入日/卖出日/估值日）
    for cur_date in all_weekly_dates:
        # 1. 卖出到期的股票
        for sub in sub_accounts:
            to_remove = []
            for holding in sub['holdings']:
                if holding['sell_date'] == cur_date:
                    sell_close = get_stock_price_weekly(conn, holding['code'], cur_date)
                    if sell_close is None:
                        # 停牌无法卖出，跳过（资金继续冻结，暂不处理）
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
                        'hold_weeks': hold_weeks
                    })

                    sub['cash'] += net_proceeds
                    to_remove.append(holding)

            for h in to_remove:
                sub['holdings'].remove(h)

        # 2. 买入：如果当前日期有前一周的信号
        prev_date = date_to_prev.get(cur_date)
        if prev_date and prev_date in signal_dict:
            stocks = signal_dict[prev_date]  # [(code, name), ...]
            if stocks:
                sub = sub_accounts[current_sub_idx]
                cash_available = sub['cash']
                if cash_available > 0:
                    # 过滤出可买入的股票：有周一开盘价且能确定卖出日
                    valid_stocks = []
                    for code, name in stocks:
                        buy_open, buy_monday = get_next_monday_open(conn, code, prev_date)
                        if buy_open is None:
                            continue
                        # 用真实的买入日（周一）计算卖出日
                        sell_date = get_nth_friday_from_date(conn, code, buy_monday, hold_weeks)
                        if sell_date is None:
                            continue
                        # 确认卖出日有周线收盘价（一般已保证，可保留）
                        if get_stock_price_weekly(conn, code, sell_date) is None:
                            continue
                        valid_stocks.append((code, name, buy_open, sell_date, buy_monday))

                    if valid_stocks:
                        amount_per_stock = cash_available / len(valid_stocks)
                        for code, name, buy_open, sell_date, buy_monday in valid_stocks:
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
                                'buy_date': buy_monday,      # 关键修改：存入真实的周一日期
                                'sell_date': sell_date
                            })
                # 轮换子账户
                current_sub_idx = (current_sub_idx + 1) % N

        # 3. 计算当前总资产（现金 + 持仓市值）
        total_asset = 0.0
        for sub in sub_accounts:
            total_asset += sub['cash']
            for h in sub['holdings']:
                price = get_stock_price_weekly(conn, h['code'], cur_date)
                if price is None:
                    # 若停牌，用买入价作为近似（保守）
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
    print("回测结果分析")
    print("="*50)
    for key, value in metrics.items():
        print(f"{key}: {value}")

    # 保存到数据库
    create_summary_table(conn)
    create_trade_table(conn)
    run_id = insert_summary(conn, metrics, hold_weeks)

    # 插入交易明细
    for trade in trades:
        conn.execute("""
            INSERT INTO trade_details (
                run_id, buy_date, sell_date, code, stock_name,
                buy_open, sell_close, shares, invested, proceeds,
                net_profit, raw_return, net_return, hold_weeks
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
            trade['hold_weeks']
        ))
    conn.commit()

    print(f"\n回测结果已保存，共 {len(trades)} 笔交易。")
    conn.close()

# ==================== 程序入口 ====================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='周线金叉策略回测（完整版）')
    parser.add_argument('--start', default='2025-01-01', help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', default='2026-02-13', help='结束日期 YYYY-MM-DD')
    parser.add_argument('--hold-weeks', type=int, default=2, help='持仓周数（默认2）')
    args = parser.parse_args()
    main(args.start, args.end, args.hold_weeks)
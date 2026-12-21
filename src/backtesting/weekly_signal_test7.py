# src/backtesting/weekly_signal_test7.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
周线金叉策略回测脚本（支持多周持仓）
使用 weekly_signal_optimized 的查询逻辑，对每个周线交易日进行回测。
结果存入表 backtest_results，并输出统计指标。
"""
# sys.argv = ['weekly_signal_test3.py', '--start', '2025-01-01', '--end', '2026-02-12', '--hold-weeks', '2']
import configparser
import sqlite3
import datetime
import argparse
from collections import defaultdict

# 数据库路径（请根据实际情况修改）
config = configparser.ConfigParser()
config.read('config.ini')
DB_PATH = config.get('database', 'path', fallback='data/database/BaoStockData.db')

# 上证指数代码
INDEX_CODE = 'sh.000001'

# 回测结果表名
RESULT_TABLE = 'backtest_results'


def get_weekly_dates(conn, start_date, end_date):
    """
    获取指定日期范围内的所有周线日期（按升序）
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT date
        FROM kline_weekly
        WHERE date BETWEEN ? AND ?
        ORDER BY date
    """, (start_date, end_date))
    dates = [row[0] for row in cursor.fetchall()]
    return dates


def get_nth_weekly_date(conn, code, start_date, n):
    """
    获取某只股票在 start_date 之后的第 n 个周线日期（n >= 1）
    若不存在则返回 None
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT date
        FROM kline_weekly
        WHERE code = ? AND date > ?
        ORDER BY date
        LIMIT 1 OFFSET ?
    """, (code, start_date, n-1))
    row = cursor.fetchone()
    return row[0] if row else None


def get_index_price(conn, code, date):
    """
    获取指数在指定日期的收盘价
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT close
        FROM kline_weekly
        WHERE code = ? AND date = ?
    """, (code, date))
    row = cursor.fetchone()
    return row[0] if row else None


def get_stock_price(conn, code, date):
    """
    获取股票在指定日期的收盘价
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT close
        FROM kline_weekly
        WHERE code = ? AND date = ?
    """, (code, date))
    row = cursor.fetchone()
    return row[0] if row else None


def build_strategy_sql(target_date):
    """
    构造查询语句：返回“即将金叉_一般信号”且过去20日涨幅跑赢大盘的股票
    """
    sql = f"""
WITH 
target_date AS (
    SELECT '{target_date}' as analysis_date
),

-- 1. 周线LAG（用于周线金叉判断，数据量小无需预计算）
week_with_lag AS (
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
		LAG(low) OVER (PARTITION BY code ORDER BY date) as prev_low
    FROM kline_weekly
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),

current_week AS (
    SELECT *
    FROM week_with_lag
    WHERE date = (SELECT analysis_date FROM target_date)
),

-- 2. 从预计算表获取股票20日涨幅
stock_ret AS (
    SELECT code, ret_20d
    FROM daily_ret_20d
    CROSS JOIN target_date t
    WHERE date = t.analysis_date
),

-- 3. 获取指数20日涨幅（同样从预计算表获取）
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

-- 4. 获取指数当日收盘价和30日均线（直接从kline_daily取，单行很快）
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

-- 5. 计算“即将金叉”信号
golden_cross_before AS (
    SELECT 
        cw.code,
        cw.date,
        cw.ma5,
        cw.ma10,
		cw.ma30,
        cw.close,
        cw.low,
		cw.high,
        cw.volume,
        cw.prev_ma5,
        cw.prev_ma10,
		cw.dif,
        cw.dea,
        cw.prev_dif,
        cw.prev_dea,
        CASE 
            WHEN cw.ma5 >= cw.ma10 * 0.99 
                 AND cw.prev_ma5 < cw.prev_ma10 * 0.99
            THEN 1 ELSE 0 
        END as is_before_cross,
		-- MACD即将死叉判断（1表示有死叉风险，需排除）
        CASE 
            WHEN cw.dif <= cw.prev_dif AND cw.dea >= cw.prev_dea THEN 1  -- 即将死叉（差值小且dif下降）
            ELSE 0 
        END as is_macd_death_risk,	
		-- 异常波动
		CASE 
		    WHEN (cw.high - cw.low)/cw.close > 0.1 THEN 1
			ELSE 0
		END as is_irregular_wave,
		-- 连续下跌
		CASE
			WHEN cw.open > cw.close 
			 AND cw.prev_open > cw.prev_close 
			 AND cw.open < cw.prev_open 
			 AND cw.close < cw.prev_close
			 AND cw.low < cw.prev_low
			THEN 1
			ELSE 0
		END as is_continuous_fall,
        ROUND((cw.ma5 - cw.ma10) / cw.ma10 * 100, 3) as ma_diff_percent,
        ROUND((cw.ma5 - cw.prev_ma5) / NULLIF(cw.prev_ma5, 0) * 100, 3) as ma5_growth_rate
    FROM current_week cw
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
	  AND gcb.is_macd_death_risk = 0       -- **新增：排除MACD有死叉风险的股票**
	  AND gcb.is_irregular_wave = 0
	  AND gcb.is_continuous_fall = 0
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
LEFT JOIN stock_basic sb ON sb.code = fc.code
WHERE 1=1
  AND fc.ma10 < fc. prev_ma10
  AND signal_strength = '一般信号'
  AND fc.stock_ret_20d > fc.index_ret_20d
  AND fc.stock_ret_20d IS NOT NULL
  AND fc.index_ret_20d IS NOT NULL
  -- 市场过滤：指数 > 30日均线
  AND fc.index_close > fc.index_ma30
  -- 股票过滤
  AND fc.code NOT LIKE 'sh.688%'
  AND fc.code NOT LIKE 'sz.300%'
  AND fc.close < 100;
"""
    return sql

def create_result_table(conn):
    """
    创建结果表（如果不存在），增加 hold_weeks 字段
    """
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {RESULT_TABLE} (
            buy_date TEXT,
            sell_date TEXT,
            stock_count INTEGER,
            avg_stock_return REAL,
            index_return REAL,
            excess_return REAL,
            signal_type TEXT,
            signal_strength TEXT,
            hold_weeks INTEGER,
            update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()


def insert_result(conn, buy_date, sell_date, stock_count, avg_ret, idx_ret, excess, signal_type, signal_strength, hold_weeks):
    """
    插入一条回测结果
    """
    conn.execute(f"""
        INSERT INTO {RESULT_TABLE}
        (buy_date, sell_date, stock_count, avg_stock_return, index_return, excess_return, signal_type, signal_strength, hold_weeks)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (buy_date, sell_date, stock_count, avg_ret, idx_ret, excess, signal_type, signal_strength, hold_weeks))
    conn.commit()


def calculate_stats(results):
    """
    根据结果表数据计算统计指标
    results: 列表，每个元素为 (avg_stock_return, index_return, excess_return, signal_type, signal_strength)
    """
    # 按信号类型和强度分组
    groups = defaultdict(list)
    for avg_ret, idx_ret, excess, sig_type, sig_strength in results:
        groups[(sig_type, sig_strength)].append((avg_ret, idx_ret, excess))

    overall = []
    for sig in groups.values():
        overall.extend(sig)

    stats = {}

    def _compute(returns):
        if not returns:
            return {}
        import numpy as np
        arr = np.array(returns)
        mean = np.mean(arr)
        std = np.std(arr, ddof=1)
        total = np.sum(arr)
        win_rate = np.mean(arr > 0)
        # 最大回撤（简单计算：累计收益曲线）
        cum = np.cumsum(arr)
        running_max = np.maximum.accumulate(cum)
        drawdown = running_max - cum
        max_drawdown = np.max(drawdown)
        return {
            'count': len(arr),
            'mean': mean,
            'std': std,
            'total': total,
            'win_rate': win_rate,
            'max_drawdown': max_drawdown,
            'sharpe': (mean / std) * np.sqrt(52) if std > 0 else 0  # 假设周度，年化约52周
        }

    # 股票平均收益 vs 指数收益
    stats['股票平均收益'] = _compute([r[0] for r in overall])
    stats['超额收益'] = _compute([r[2] for r in overall])
    stats['指数'] = _compute([r[1] for r in overall])

    # 分组
    for (sig_type, sig_strength), data in groups.items():
        key = f"{sig_type}_{sig_strength}"
        stats[key + '_股票收益'] = _compute([r[0] for r in data])
        stats[key + '_超额收益'] = _compute([r[2] for r in data])

    return stats


def main(start_date, end_date, hold_weeks):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # 便于列名访问

    # 获取所有周线日期
    weekly_dates = get_weekly_dates(conn, start_date, end_date)
    print(f"共获取 {len(weekly_dates)} 个周线交易日")

    create_result_table(conn)

    # 用于存储所有结果以便最后统计
    all_results = []

    for i, buy_date in enumerate(weekly_dates):
        if i % 10 == 0:
            print(f"处理第 {i+1}/{len(weekly_dates)} 个日期: {buy_date}")

        # 获取策略股票池
        sql = build_strategy_sql(buy_date)
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = cursor.fetchall()

        # 按信号类型和强度分组
        groups = defaultdict(list)
        for row in rows:
            code = row['code']
            signal_type = row['signal_type']
            signal_strength = row['signal_strength']
            groups[(signal_type, signal_strength)].append(code)

        # 对每组分别计算
        for (sig_type, sig_strength), codes in groups.items():
            returns = []
            valid_codes = []
            # 获取每只股票的卖出日期和收益率
            for code in codes:
                sell_date = get_nth_weekly_date(conn, code, buy_date, hold_weeks)
                if sell_date is None:
                    continue
                buy_price = get_stock_price(conn, code, buy_date)
                sell_price = get_stock_price(conn, code, sell_date)
                if buy_price is None or sell_price is None:
                    continue
                ret = (sell_price - buy_price) / buy_price
                returns.append(ret)
                valid_codes.append(code)
            if not returns:
                continue

            avg_ret = sum(returns) / len(returns)

            # 计算指数收益（同样使用第N周）
            idx_buy = get_index_price(conn, INDEX_CODE, buy_date)
            idx_sell_date = get_nth_weekly_date(conn, INDEX_CODE, buy_date, hold_weeks)
            idx_sell = get_index_price(conn, INDEX_CODE, idx_sell_date) if idx_sell_date else None
            if idx_buy is None or idx_sell is None:
                # 如果指数数据缺失，跳过该期
                continue
            idx_ret = (idx_sell - idx_buy) / idx_buy
            excess = avg_ret - idx_ret

            # 保存结果
            insert_result(conn, buy_date, idx_sell_date, len(returns),
                          avg_ret, idx_ret, excess, sig_type, sig_strength, hold_weeks)

            # 记录用于统计
            all_results.append((avg_ret, idx_ret, excess, sig_type, sig_strength))

    print("回测完成。开始统计...")

    # 统计
    stats = calculate_stats(all_results)
    for key, value in stats.items():
        print(f"\n=== {key} ===")
        for k, v in value.items():
            if isinstance(v, float):
                print(f"{k}: {v:.4f}")
            else:
                print(f"{k}: {v}")

    conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='周线金叉策略回测（支持多周持仓）')
    parser.add_argument('--start', default='2025-01-01', help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', default='2026-02-13', help='结束日期 YYYY-MM-DD')
    parser.add_argument('--hold-weeks', type=int, default=2, help='持仓周数（默认2）')
    args = parser.parse_args()
    main(args.start, args.end, args.hold_weeks)
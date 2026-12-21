# src/backtesting/weekly_signal_test.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
周线金叉策略回测脚本
使用 weekly_signal_optimized 的查询逻辑，对每个周线交易日进行回测。
结果存入表
 backtest_results，并输出统计指标。
"""
# sys.argv = ['src/backtesting/weekly_signal_test.py', '--start', '2025-01-01', '--end', '2026-02-12']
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


def get_next_weekly_date(conn, code, current_date):
    """
    获取某只股票在 current_date 之后的下一个周线日期（即下一周收盘日）
    若不存在则返回 None
    """
    cursor = conn.cursor()
    cursor.execute("""
        SELECT date
        FROM kline_weekly
        WHERE code = ? AND date > ?
        ORDER BY date
        LIMIT 1
    """, (code, current_date))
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
    构造与 weekly_signal_optimized 完全相同的查询语句，但 target_date 改为参数。
    返回 SQL 字符串（可直接执行，返回股票代码、信号类型、信号强度）。
    注意：此函数直接从 weekly_signal_optimized 视图定义复制并修改。
    """
    # 从视图定义中提取 WITH 部分，并将 target_date 的固定值替换为参数占位符 ?
    sql = f"""
WITH 
target_date AS (
    SELECT '{target_date}' as analysis_date
),
-- 1. 先计算LAG（全表一次窗口函数）
week_with_lag AS (
    SELECT 
        code,
        date,
        ma5,
        ma10,
        close,
        low,
        volume,
        turn,
        LAG(ma5) OVER (PARTITION BY code ORDER BY date) as prev_ma5,
        LAG(ma10) OVER (PARTITION BY code ORDER BY date) as prev_ma10,
        LAG(volume) OVER (PARTITION BY code ORDER BY date) as prev_volume
    FROM kline_weekly
    WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL
),
-- 2. 筛选目标日期
current_week AS (
    SELECT *
    FROM week_with_lag
    WHERE date = (SELECT analysis_date FROM target_date)
),
-- 3. 计算“即将金叉”信号
golden_cross_before AS (
    SELECT 
        cw.code,
        cw.date,
        cw.ma5,
        cw.ma10,
        cw.close,
        cw.low,
        cw.volume,
        cw.prev_ma5,
        cw.prev_ma10,
        -- 金叉前条件
        CASE 
            WHEN cw.ma5 >= cw.ma10 * 0.99 
                 AND cw.prev_ma5 < cw.prev_ma10 * 0.99
            THEN 1 ELSE 0 
        END as is_before_cross,
        ROUND((cw.ma5 - cw.ma10) / cw.ma10 * 100, 3) as ma_diff_percent,
        ROUND((cw.ma5 - cw.prev_ma5) / NULLIF(cw.prev_ma5, 0) * 100, 3) as ma5_growth_rate
    FROM current_week cw
),
-- 4. 计算“金叉后回踩”信号（依赖预计算的历史金叉标记表）
pullback_after_cross AS (
    SELECT 
        cw.code,
        cw.date,
        cw.ma5,
        cw.ma10,
        cw.close,
        cw.low,
        cw.volume,
        cw.prev_ma5,
        cw.prev_volume,
        wch.ever_crossed,
        wch.last_cross_date,
        -- 回踩信号条件
        CASE 
            WHEN wch.ever_crossed = 1
                 AND cw.low BETWEEN cw.ma5 * 1.01 AND cw.ma5 * 1.05
                 AND cw.ma5 > cw.prev_ma5
                 AND cw.volume < cw.prev_volume * 0.9
            THEN 1 ELSE 0 
        END as is_pullback,
        ROUND((cw.close - cw.ma5) / cw.ma5 * 100, 3) as close_deviation_pct
    FROM current_week cw
    LEFT JOIN weekly_cross_history wch ON cw.code = wch.code
)
-- ========== 最终合并输出 ==========
SELECT 
    gcb.code,
    gcb.date,
    gcb.ma5,
    gcb.ma10,
    gcb.close,
    gcb.low,
    gcb.ma_diff_percent,
    gcb.ma5_growth_rate,
    ROUND((gcb.close - gcb.ma5) / gcb.ma5 * 100, 3) as price_to_ma5_pct,
    '即将金叉' as signal_type,
    CASE 
        WHEN gcb.ma5_growth_rate > 0 AND gcb.close > gcb.ma5 THEN '强势信号'
        ELSE '一般信号'
    END as signal_strength,
    NULL as distance_last_cross
FROM golden_cross_before gcb
WHERE gcb.is_before_cross = 1

UNION ALL

SELECT 
    pbc.code,
    pbc.date,
    pbc.ma5,
    pbc.ma10,
    pbc.close,
    pbc.low,
    NULL,
    ROUND((pbc.ma5 / pbc.prev_ma5 - 1) * 100, 3) as ma5_growth_rate,
    pbc.close_deviation_pct,
    '金叉后回踩' as signal_type,
    CASE 
        WHEN pbc.close_deviation_pct BETWEEN -1 AND 1 THEN '强势信号'
        ELSE '一般信号'
    END as signal_strength,
    ROUND(JULIANDAY(pbc.date) - JULIANDAY(pbc.last_cross_date)) / 7 as distance_last_cross
FROM pullback_after_cross pbc
WHERE pbc.is_pullback = 1
"""
    return sql


def create_result_table(conn):
    """
    创建结果表（如果不存在）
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
            signal_strength TEXT
        )
    """)
    conn.commit()


def insert_result(conn, buy_date, sell_date, stock_count, avg_ret, idx_ret, excess, signal_type, signal_strength):
    """
    插入一条回测结果
    """
    conn.execute(f"""
        INSERT INTO {RESULT_TABLE}
        (buy_date, sell_date, stock_count, avg_stock_return, index_return, excess_return, signal_type, signal_strength)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (buy_date, sell_date, stock_count, avg_ret, idx_ret, excess, signal_type, signal_strength))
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
        max_drawdown = np.max(np.maximum.accumulate(cum) - cum)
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
    for name, data in [('整体', overall), ('指数', [r[1] for r in overall])]:
        if name == '指数':
            stats[name] = _compute(data)
        else:
            # 对于整体，我们关心股票平均收益
            stats['股票平均收益'] = _compute([r[0] for r in overall])
            stats['超额收益'] = _compute([r[2] for r in overall])

    # 分组
    for (sig_type, sig_strength), data in groups.items():
        key = f"{sig_type}_{sig_strength}"
        stats[key + '_股票收益'] = _compute([r[0] for r in data])
        stats[key + '_超额收益'] = _compute([r[2] for r in data])

    return stats


def main(start_date, end_date):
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
            # 获取卖出日期（下一周）
            sell_date = get_next_weekly_date(conn, codes[0], buy_date)  # 假设所有股票下一周日期相同，否则需逐个
            # 但如果股票停牌，可能有差异，我们按实际每个股票找下一周
            # 重新计算每只股票的收益率
            returns = []
            valid_codes = []
            for code in codes:
                next_date = get_next_weekly_date(conn, code, buy_date)
                if next_date is None:
                    continue
                buy_price = get_stock_price(conn, code, buy_date)
                sell_price = get_stock_price(conn, code, next_date)
                if buy_price is None or sell_price is None:
                    continue
                ret = (sell_price - buy_price) / buy_price
                returns.append(ret)
                valid_codes.append(code)
            if not returns:
                continue

            avg_ret = sum(returns) / len(returns)

            # 计算指数收益（使用第一个股票的下一个卖出日期，或者统一用大盘的下一周？）
            # 简单用大盘在下一周的收益
            # 获取大盘在买入日和卖出日的收盘价
            idx_buy = get_index_price(conn, INDEX_CODE, buy_date)
            # 确定指数卖出日：取大盘在买入日后的下一个周线日期
            idx_sell_date = get_next_weekly_date(conn, INDEX_CODE, buy_date)
            idx_sell = get_index_price(conn, INDEX_CODE, idx_sell_date) if idx_sell_date else None
            if idx_buy is None or idx_sell is None:
                # 如果指数数据缺失，跳过该期
                continue
            idx_ret = (idx_sell - idx_buy) / idx_buy
            excess = avg_ret - idx_ret

            # 保存结果
            insert_result(conn, buy_date, idx_sell_date, len(returns),
                          avg_ret, idx_ret, excess, sig_type, sig_strength)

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
    parser = argparse.ArgumentParser(description='周线金叉策略回测')
    parser.add_argument('--start', default='2025-01-01', help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', default='2026-02-13', help='结束日期 YYYY-MM-DD')
    args = parser.parse_args()
    main(args.start, args.end)
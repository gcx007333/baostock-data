# jukuan\generate_weekly_high6.py
# -*- coding: utf-8 -*-
"""
周线高6信号生成脚本（直接写入 weekly_high7_signal 表）
支持自动添加涨幅字段，并在信号表中记录信号当周最近3周涨幅。
用法：python generate_weekly_high6.py --date 2026-05-08          # 指定单个周五
      python generate_weekly_high6.py --start 2026-04-03 --end 2026-05-08  # 批量区间
"""

import os
import sys
import argparse
import configparser
import logging
from datetime import datetime, timedelta, date
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text, inspect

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

# ---------- 自动添加涨幅字段 ----------
def ensure_weekly_signal_table_columns(engine):
    """检查 weekly_high7_signal 表是否包含涨幅字段，若无则自动添加"""
    inspector = inspect(engine)
    columns = [col['name'] for col in inspector.get_columns('weekly_high7_signal', schema='dbo')]
    need_add = []
    for col in ['week1_return', 'week2_return', 'week3_return', 'total_3week_return']:
        if col not in columns:
            need_add.append(col)
    if need_add:
        with engine.connect() as conn:
            for col in need_add:
                sql = f"ALTER TABLE dbo.weekly_high7_signal ADD {col} DECIMAL(10,4) NULL"
                conn.execute(text(sql))
                logger.info(f"已为 weekly_high7_signal 表添加字段: {col}")
            conn.commit()

# ---------- 核心计算（包含前三周涨幅）----------
def compute_high6_with_returns(target_date, engine):
    """
    计算在 target_date 这一天首次形成高6的股票，并获取该股票信号日前最近3周的涨幅。
    返回 DataFrame，包含原有字段 + week1_return, week2_return, week3_return, total_3week_return
    """
    query = f"""
    WITH ordered AS (
        SELECT *,
               LAG([close], 4) OVER (PARTITION BY code ORDER BY [date]) AS prev4_close
        FROM kline_weekly
        WHERE is_temporary = 0
          AND dif IS NOT NULL AND dea IS NOT NULL
          AND [date] <= '{target_date}'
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
    with_first_high AS (
        SELECT *,
               MIN(CASE WHEN td_count >= 6 THEN [date] END) OVER (PARTITION BY code) AS first_high_date
        FROM td_final
    ),
    signals AS (
        SELECT *
        FROM with_first_high
        WHERE [date] = '{target_date}'
          AND td_count = 6
          AND up = 1
          AND dif > dea
          --AND [date] = first_high_date
    ),
    -- 计算每个信号股票最近3周的涨跌幅
    weekly_returns AS (
        SELECT 
            code,
            [date],
            [close],
            LAG([close]) OVER (PARTITION BY code ORDER BY [date]) AS prev_close,
            -- 涨跌幅（百分比）
            CASE 
                WHEN LAG([close]) OVER (PARTITION BY code ORDER BY [date]) IS NOT NULL 
                     AND LAG([close]) OVER (PARTITION BY code ORDER BY [date]) != 0
                THEN ([close] - LAG([close]) OVER (PARTITION BY code ORDER BY [date])) 
                     * 100.0 / LAG([close]) OVER (PARTITION BY code ORDER BY [date])
                ELSE NULL
            END AS pct_change
        FROM kline_weekly
        WHERE is_temporary = 0
    ),
    recent_weekly AS (
        SELECT 
            s.code,
            w.[date],
            w.pct_change,
            ROW_NUMBER() OVER (PARTITION BY s.code ORDER BY w.[date] DESC) AS rn
        FROM signals s
        INNER JOIN weekly_returns w 
            ON s.code = w.code 
            AND w.[date] <= s.[date]   -- 修改点：<= 包含信号当周
    ),
    pivoted AS (
        SELECT 
            code,
            MAX(CASE WHEN rn = 1 THEN pct_change END) AS week1_return,   -- 信号周涨幅
            MAX(CASE WHEN rn = 2 THEN pct_change END) AS week2_return,   -- 前一周
            MAX(CASE WHEN rn = 3 THEN pct_change END) AS week3_return,   -- 前两周
            SUM(CASE WHEN rn <= 3 THEN pct_change ELSE 0 END) AS total_3week_return
        FROM recent_weekly
        WHERE rn <= 3
        GROUP BY code
    )
    SELECT 
        s.*,
        p.week1_return,
        p.week2_return,
        p.week3_return,
        p.total_3week_return
    FROM signals s
    LEFT JOIN pivoted p ON s.code = p.code
    """
    df = read_sql(query, engine)
    return df

def enrich_signals(df, engine):
    """补充 code_name, sector_name 等，并设置固定字段，包含涨幅列"""
    if df.empty:
        return df

    codes = df['code'].tolist()
    stock_info = read_sql("SELECT code AS code_with_prefix, code_name FROM stock_basic", engine)
    sector_info = read_sql("SELECT code, sector_name FROM stock_sector_mapping WHERE sector_type = 'industry'", engine)

    df['code_name'] = df['code'].map(stock_info.set_index('code_with_prefix')['code_name'])
    df['short_code'] = df['code'].apply(extract_short_code)
    df['sector_name'] = df['short_code'].map(sector_info.set_index('code')['sector_name'])
    df.drop(columns=['short_code'], inplace=True)

    # 定义最终输出列（原有列 + 新增涨幅列）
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
        'prev_weekly_gain',
        # 新增涨幅字段
        'week1_return', 'week2_return', 'week3_return', 'total_3week_return',
        'created_at'
    ]
    for col in final_cols:
        if col not in df.columns:
            df[col] = None

    df['analysis_date'] = pd.to_datetime(df['date']).dt.date
    df['created_at'] = datetime.now()
    return df[final_cols]

# ---------- 主函数 ----------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', type=str, help='指定某个周五（用于确定目标周）')
    parser.add_argument('--start', type=str, help='起始周五日期')
    parser.add_argument('--end', type=str, help='结束周五日期')
    args = parser.parse_args()

    engine = get_engine()
    # 自动添加涨幅字段（如果表结构缺少）
    ensure_weekly_signal_table_columns(engine)

    # ---------- 1. 确定需要处理的日期区间（用户传入的周五范围） ----------
    if args.date:
        target = as_date(args.date)
        if target.weekday() != 4:
            logger.warning("给定日期不是周五，将自动调整为当周周五")
            target = target + timedelta(days=(4 - target.weekday()))
        start_date = target
        end_date = target
    elif args.start and args.end:
        start_date = as_date(args.start)
        end_date = as_date(args.end)
        if start_date > end_date:
            logger.error("起始日期不能晚于结束日期")
            engine.dispose()
            return
    else:
        # 默认：最近一个有周线数据的周五
        q = "SELECT MAX([date]) FROM kline_weekly WHERE is_temporary = 0"
        df_last = read_sql(q, engine)
        if not df_last.empty and pd.notna(df_last.iloc[0,0]):
            last_kline_date = as_date(df_last.iloc[0,0])
            start_date = last_kline_date
            end_date = last_kline_date
        else:
            today = date.today()
            start_date = today - timedelta(days=(today.weekday()-4)%7)
            end_date = start_date
        logger.info(f"使用默认日期: {start_date}")

    # ---------- 2. 获取区间内所有非临时周线的实际日期列表 ----------
    date_list_query = f"""
    SELECT DISTINCT [date]
    FROM kline_weekly
    WHERE is_temporary = 0
      AND [date] >= '{start_date}'
      AND [date] <= '{end_date}'
    ORDER BY [date]
    """
    date_df = read_sql(date_list_query, engine)
    if date_df.empty:
        logger.warning(f"区间 {start_date} ~ {end_date} 内无周线数据")
        engine.dispose()
        return

    target_dates = [as_date(d) for d in date_df['date'].tolist()]
    logger.info(f"共找到 {len(target_dates)} 个实际周线日期待处理")

    engine_write = get_engine()
    total_inserted = 0

    # ---------- 3. 按日期循环处理 ----------
    for d in target_dates:
        logger.info(f"正在处理周线日期: {d}")

        # 计算该日期首次达到高6的股票（包含周涨幅）
        df_raw = compute_high6_with_returns(d, engine)
        df_final = enrich_signals(df_raw, engine)

        with engine_write.connect() as conn:
            # 删除该日期的旧信号
            conn.execute(text("DELETE FROM weekly_high7_signal WHERE analysis_date = :d"), {"d": d})
            if not df_final.empty:
                df_final.to_sql('weekly_high7_signal', conn, if_exists='append', index=False, schema='dbo')
                conn.commit()
                logger.info(f"  -> 写入 {len(df_final)} 条高6信号 (已包含近3周涨幅)")
                total_inserted += len(df_final)
            else:
                logger.info(f"  -> 无信号，已清理旧数据")

    engine_write.dispose()
    engine.dispose()
    logger.info(f"处理完成，共新增高6信号 {total_inserted} 条")

if __name__ == '__main__':
    main()
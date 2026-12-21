# fetch_margin_north.py
"""
融资融券 + 北向资金 每日数据拉取脚本（修正版）
用法: 
  python fetch_margin_north.py              # 拉取最近60个交易日
  python fetch_margin_north.py 2026-07-20   # 拉取指定日期
"""

import pymssql
import configparser
import os
import time
import logging
from datetime import datetime, timedelta
import akshare as ak
import pandas as pd
import numpy as np

# ============ 配置区 ============
CONFIG_PATH = r"D:\projects\Baostock-data\src\config.ini"
LOG_DIR = r"D:\projects\Baostock-data\logs"

REQUEST_INTERVAL = 0.5
DEFAULT_LOOKBACK = 20


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, f"fetch_margin_north_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    
    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)
    
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)
    
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("%(asctime)s %(message)s", datefmt="%H:%M:%S"))
    logger.addHandler(ch)
    
    return log_file


def load_db_config(config_path):
    config = configparser.ConfigParser()
    config.read(config_path, encoding="utf-8")
    section = config["sqlserver"]
    return {
        "server": section.get("server", "localhost"),
        "database": section.get("database", "BaostockData"),
        "user": section.get("username", ""),
        "password": section.get("password", ""),
    }


def get_trade_dates(conn, lookback):
    sql = """
    SELECT DISTINCT TOP %d [date]
    FROM kline_daily
    ORDER BY [date] DESC
    """ % lookback
    cursor = conn.cursor()
    cursor.execute(sql)
    dates = [row[0] for row in cursor.fetchall()]
    cursor.close()
    return sorted(dates)


def format_date(d):
    if isinstance(d, datetime):
        return d.strftime("%Y%m%d")
    if isinstance(d, str):
        return d.replace("-", "")
    return str(d)


def fetch_margin_sse(date_str):
    """沪市融资融券"""
    try:
        df = ak.stock_margin_detail_sse(date=date_str)
        if df is None or df.empty:
            return None
        
        df = df.rename(columns={
            "标的证券代码": "stock_code",
            "融资买入额": "margin_buy_amount",
            "融资偿还额": "margin_repay_amount",
            "融资余额": "margin_balance",
            "融券卖出量": "short_sell_volume",
            "融券偿还量": "short_repay_volume",
            "融券余量": "short_balance",
        })
        
        if "stock_code" in df.columns:
            df["stock_code"] = "sh." + df["stock_code"].astype(str).str.strip()
            df = df[df["stock_code"].str.match(r"^sh\.\d{6}$", na=False)]
        
        keep_cols = ["stock_code", "margin_buy_amount", "margin_repay_amount",
                      "margin_balance", "short_sell_volume", "short_repay_volume",
                      "short_balance"]
        df = df[[c for c in keep_cols if c in df.columns]].copy()
        df["date"] = datetime.strptime(date_str, "%Y%m%d").date()
        
        return df
    except Exception as e:
        logging.warning(f"  沪市融资融券 {date_str}: {e}")
        return None


def fetch_margin_szse(date_str):
    """深市融资融券（无偿还额字段）"""
    try:
        df = ak.stock_margin_detail_szse(date=date_str)
        if df is None or df.empty:
            return None
        
        df = df.rename(columns={
            "证券代码": "stock_code",
            "融资买入额": "margin_buy_amount",
            "融资余额": "margin_balance",
            "融券卖出量": "short_sell_volume",
            "融券余量": "short_balance",
            "融券余额": "short_balance_amount",
        })
        
        if "stock_code" in df.columns:
            df["stock_code"] = "sz." + df["stock_code"].astype(str).str.strip()
            df = df[df["stock_code"].str.match(r"^sz\.\d{6}$", na=False)]
        
        keep_cols = ["stock_code", "margin_buy_amount", "margin_balance",
                      "short_sell_volume", "short_balance", "short_balance_amount"]
        df = df[[c for c in keep_cols if c in df.columns]].copy()
        df["date"] = datetime.strptime(date_str, "%Y%m%d").date()
        
        return df
    except Exception as e:
        logging.warning(f"  深市融资融券 {date_str}: {e}")
        return None


def fetch_margin(date_str):
    """拉取沪深两市融资融券，合并返回"""
    df_sse = fetch_margin_sse(date_str)
    df_szse = fetch_margin_szse(date_str)
    
    frames = [f for f in [df_sse, df_szse] if f is not None and not f.empty]
    if not frames:
        return None
    
    return pd.concat(frames, ignore_index=True)


def fetch_north_bound(date_str):
    """拉取北向资金个股持仓明细"""
    try:
        frames = []
        
        for market, prefix in [("沪股通", "sh"), ("深股通", "sz")]:
            try:
                df = ak.stock_hsgt_individual_detail_em(symbol=market, start_date=date_str, end_date=date_str)
            except Exception as e:
                logging.debug(f"  {market} {date_str}: 接口调用失败 - {e}")
                continue
            
            if df is None or df.empty:
                continue
            
            df = df.rename(columns={
                "股票代码": "stock_code",
                "持股数量": "hold_shares",
                "持股比例": "hold_ratio",
                "买入金额": "buy_amount",
                "卖出金额": "sell_amount",
                "净买入金额": "net_inflow",
            })
            
            if "stock_code" in df.columns:
                df["stock_code"] = prefix + "." + df["stock_code"].astype(str).str.strip()
                df = df[df["stock_code"].str.match(r"^(sh|sz)\.\d{6}$", na=False)]
            
            keep_cols = ["stock_code", "hold_shares", "hold_ratio",
                          "buy_amount", "sell_amount", "net_inflow"]
            df = df[[c for c in keep_cols if c in df.columns]].copy()
            df["date"] = datetime.strptime(date_str, "%Y%m%d").date()
            
            frames.append(df)
        
        if not frames:
            return None
        
        return pd.concat(frames, ignore_index=True)
    
    except Exception as e:
        logging.warning(f"  北向资金 {date_str}: {e}")
        return None


def save_margin_to_db(conn, df):
    if df is None or df.empty:
        return 0, 0
    
    df = df[df["stock_code"].notna()].copy()
    if df.empty:
        return 0, 0
    
    cursor = conn.cursor()
    inserted = 0
    skipped = 0
    
    # 按表结构排列，缺失列填NULL
    all_columns = ["stock_code", "date", "margin_buy_amount", "margin_repay_amount",
                   "margin_balance", "short_sell_volume", "short_repay_volume",
                   "short_balance", "short_balance_amount"]
    available_cols = [c for c in all_columns if c in df.columns]
    
    placeholders = ", ".join(["%s"] * len(available_cols))
    col_names = ", ".join(available_cols)
    sql = f"INSERT INTO margin_daily ({col_names}) VALUES ({placeholders})"
    
    for _, row in df.iterrows():
        values = tuple(
            None if (c not in df.columns or (isinstance(row.get(c), float) and pd.isna(row.get(c))))
            else row.get(c)
            for c in available_cols
        )
        try:
            cursor.execute(sql, values)
            inserted += 1
        except Exception as e:
            error_msg = str(e)
            if "PRIMARY KEY" in error_msg.upper() or "UNIQUE" in error_msg.upper():
                skipped += 1
            else:
                logging.warning(f"  融资融券入库异常: {e}")
                skipped += 1
    
    conn.commit()
    cursor.close()
    return inserted, skipped


def save_north_to_db(conn, df):
    if df is None or df.empty:
        return 0, 0
    
    df = df[df["stock_code"].notna()].copy()
    if df.empty:
        return 0, 0
    
    cursor = conn.cursor()
    inserted = 0
    skipped = 0
    
    all_columns = ["stock_code", "date", "hold_shares", "hold_ratio",
                   "buy_amount", "sell_amount", "net_inflow"]
    available_cols = [c for c in all_columns if c in df.columns]
    
    placeholders = ", ".join(["%s"] * len(available_cols))
    col_names = ", ".join(available_cols)
    sql = f"INSERT INTO north_bound_daily ({col_names}) VALUES ({placeholders})"
    
    for _, row in df.iterrows():
        values = tuple(
            None if (c not in df.columns or (isinstance(row.get(c), float) and pd.isna(row.get(c))))
            else row.get(c)
            for c in available_cols
        )
        try:
            cursor.execute(sql, values)
            inserted += 1
        except Exception as e:
            error_msg = str(e)
            if "PRIMARY KEY" in error_msg.upper() or "UNIQUE" in error_msg.upper():
                skipped += 1
            else:
                logging.warning(f"  北向资金入库异常: {e}")
                skipped += 1
    
    conn.commit()
    cursor.close()
    return inserted, skipped


def main():
    log_file = setup_logging()
    
    logging.info("=" * 60)
    logging.info("融资融券 + 北向资金数据拉取脚本（修正版）")
    logging.info(f"日志文件: {log_file}")
    logging.info("=" * 60)
    
    db_config = load_db_config(CONFIG_PATH)
    logging.info(f"数据库: {db_config['server']}/{db_config['database']}")
    
    try:
        conn = pymssql.connect(**db_config)
        logging.info("数据库连接成功\n")
    except Exception as e:
        logging.error(f"数据库连接失败: {e}")
        return
    
    trade_dates = get_trade_dates(conn, DEFAULT_LOOKBACK)
    total_days = len(trade_dates)
    logging.info(f"待处理交易日: {total_days} 天 ({trade_dates[0]} ~ {trade_dates[-1]})")
    logging.info(f"请求间隔: {REQUEST_INTERVAL}秒\n")
    
    margin_inserted = 0
    margin_skipped = 0
    north_inserted = 0
    north_skipped = 0
    start_time = time.time()
    
    for i, dt in enumerate(trade_dates, 1):
        date_str = format_date(dt)
        
        elapsed = time.time() - start_time
        eta = (elapsed / i) * (total_days - i) if i > 0 else 0
        
        # 融资融券（每次独立try，一个日期失败不影响下一个）
        try:
            df_margin = fetch_margin(date_str)
            if df_margin is not None:
                ins, skip = save_margin_to_db(conn, df_margin)
                margin_inserted += ins
                margin_skipped += skip
        except Exception as e:
            logging.error(f"  融资融券 {date_str}: 处理异常 - {e}")
        
        # 北向资金
        try:
            df_north = fetch_north_bound(date_str)
            if df_north is not None:
                ins, skip = save_north_to_db(conn, df_north)
                north_inserted += ins
                north_skipped += skip
        except Exception as e:
            logging.error(f"  北向资金 {date_str}: 处理异常 - {e}")
        
        if i % 10 == 0 or i == 1:
            logging.info(
                f"[{i}/{total_days}] {date_str}  "
                f"融资:{margin_inserted} 北向:{north_inserted}  "
                f"耗时:{elapsed:.0f}s ETA:{eta:.0f}s"
            )
        
        time.sleep(REQUEST_INTERVAL)
    
    conn.close()
    
    elapsed_total = time.time() - start_time
    logging.info("\n" + "=" * 60)
    logging.info(f"拉取完成！")
    logging.info(f"  总耗时: {elapsed_total:.0f}秒 ({elapsed_total/60:.1f}分钟)")
    logging.info(f"  融资融券: 插入 {margin_inserted} 条, 跳过 {margin_skipped} 条")
    logging.info(f"  北向资金: 插入 {north_inserted} 条, 跳过 {north_skipped} 条")
    logging.info(f"  详细日志: {log_file}")
    logging.info("=" * 60)


if __name__ == "__main__":
    main()
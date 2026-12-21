# fetch_financial_data.py
"""
季度财务数据拉取脚本（最终版）
从AKShare获取A股财务数据，存入fin_quarterly表
用法: python fetch_financial_data.py
"""

import pymssql
import configparser
import os
import time
import logging
from datetime import datetime
import akshare as ak
import pandas as pd
import numpy as np

# ============ 配置区 ============
CONFIG_PATH = r"D:\projects\Baostock-data\src\config.ini"
SCRIPT_DIR = r"D:\projects\Baostock-data\scripts"
LOG_DIR = r"D:\projects\Baostock-data\logs"

REQUEST_INTERVAL = 0.1
PROGRESS_EVERY = 50
MAX_RETRIES = 3


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, f"fetch_financial_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    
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


def get_stock_list(conn):
    sql = """
    SELECT DISTINCT stock_code 
    FROM stock_industry_sw 
    WHERE stock_code LIKE 'sz.%' OR stock_code LIKE 'sh.%'
    ORDER BY stock_code
    """
    cursor = conn.cursor()
    cursor.execute(sql)
    stocks = [row[0] for row in cursor.fetchall()]
    cursor.close()
    return stocks


def stock_code_to_aksymbol(db_code):
    return db_code.split(".")[-1]


def parse_chinese_number(value):
    """
    解析带中文单位的数值字符串，返回float或None
    支持：6.29亿, 53.28亿, 4216.00万, 97.57%, 3.14, False, None
    """
    if value is None:
        return None
    
    if isinstance(value, bool):
        return None
    
    if isinstance(value, (int, float)):
        if np.isnan(value):
            return None
        return float(value)
    
    s = str(value).strip()
    
    if not s or s.lower() in ("false", "none", "nan", ""):
        return None
    
    # 百分号
    is_percent = s.endswith("%")
    if is_percent:
        s = s[:-1].strip()
    
    # 中文单位
    multipliers = {"万亿": 1e12, "千亿": 1e11, "亿": 1e8, "千万": 1e7, "万": 1e4, "千": 1e3}
    multiplier = 1.0
    for unit, mult in multipliers.items():
        if s.endswith(unit):
            s = s[:-len(unit)].strip()
            multiplier = mult
            break
    
    s = s.replace(",", "")
    
    try:
        num = float(s)
        result = num * multiplier
        if is_percent:
            return num  # 百分比返回原始数值
        return result
    except ValueError:
        return None


def fetch_financial_data(aksymbol, max_retries=MAX_RETRIES):
    """从AKShare获取单只股票的财务摘要数据"""
    for attempt in range(max_retries):
        try:
            df = ak.stock_financial_abstract_ths(symbol=aksymbol, indicator="按报告期")
            
            if df is None or df.empty:
                return None
            
            # 完整列名映射
            column_map = {
                "报告期": "report_date",
                "净利润": "net_profit",
                "净利润同比增长率": "net_profit_yoy",
                "扣非净利润": "deducted_profit",
                "营业总收入": "revenue",
                "营业总收入同比增长率": "revenue_yoy",
                "基本每股收益": "eps",
                "每股净资产": "bps",
                "每股经营现金流": "ocf_per_share",
                "净资产收益率": "roe",
                "净资产收益率-摊薄": "roe_diluted",
                "销售净利率": "sales_net_profit_ratio",
                "资产负债率": "debt_ratio",
                "流动比率": "current_ratio",
                "速动比率": "quick_ratio",
            }
            
            rename_dict = {k: v for k, v in column_map.items() if k in df.columns}
            df = df.rename(columns=rename_dict)
            
            keep_cols = list(column_map.values())
            df = df[[c for c in keep_cols if c in df.columns]].copy()
            
            # 转换日期
            if "report_date" in df.columns:
                df["report_date"] = pd.to_datetime(df["report_date"], errors="coerce").dt.date
            
            # 数值列：用自定义解析器处理中文单位和百分号
            for col in keep_cols:
                if col in df.columns and col != "report_date":
                    df[col] = df[col].apply(parse_chinese_number)
            
            # 去空日期、排序、只保留最近8个季度
            if "report_date" in df.columns:
                df = df.dropna(subset=["report_date"])
                df = df.sort_values("report_date", ascending=False).head(8)
            
            return df
            
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(REQUEST_INTERVAL * 2)
    
    logging.warning(f"{aksymbol}: {max_retries}次重试后仍失败")
    return None


def save_to_db(conn, stock_code, df):
    if df is None or df.empty:
        return 0, 0
    
    cursor = conn.cursor()
    inserted = 0
    skipped = 0
    
    columns = [
        "stock_code", "report_date",
        "net_profit", "net_profit_yoy", "deducted_profit",
        "revenue", "revenue_yoy",
        "eps", "bps", "ocf_per_share",
        "roe", "roe_diluted", "sales_net_profit_ratio",
        "debt_ratio", "current_ratio", "quick_ratio"
    ]
    
    placeholders = ", ".join(["%s"] * len(columns))
    col_names = ", ".join(columns)
    
    sql = f"INSERT INTO fin_quarterly ({col_names}) VALUES ({placeholders})"
    
    for _, row in df.iterrows():
        report_date = row.get("report_date")
        
        if report_date is None or (isinstance(report_date, float) and pd.isna(report_date)):
            skipped += 1
            continue
        
        def safe_val(col_name):
            """安全取值，NaN转None"""
            val = row.get(col_name)
            if val is None:
                return None
            if isinstance(val, float) and np.isnan(val):
                return None
            return val
        
        values = (
            stock_code,
            report_date,
            safe_val("net_profit"),
            safe_val("net_profit_yoy"),
            safe_val("deducted_profit"),
            safe_val("revenue"),
            safe_val("revenue_yoy"),
            safe_val("eps"),
            safe_val("bps"),
            safe_val("ocf_per_share"),
            safe_val("roe"),
            safe_val("roe_diluted"),
            safe_val("sales_net_profit_ratio"),
            safe_val("debt_ratio"),
            safe_val("current_ratio"),
            safe_val("quick_ratio"),
        )
        
        try:
            cursor.execute(sql, values)
            inserted += 1
        except Exception as e:
            error_msg = str(e)
            if "PRIMARY KEY" in error_msg.upper() or "UNIQUE" in error_msg.upper():
                skipped += 1
            else:
                logging.warning(f"  {stock_code} {report_date}: 入库异常 - {e}")
                skipped += 1
    
    conn.commit()
    cursor.close()
    return inserted, skipped


def main():
    log_file = setup_logging()
    
    logging.info("=" * 60)
    logging.info("季度财务数据拉取脚本（最终版）")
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
    
    stocks = get_stock_list(conn)
    total = len(stocks)
    logging.info(f"待处理股票数量: {total}")
    logging.info(f"请求间隔: {REQUEST_INTERVAL}秒")
    
    success_count = 0
    empty_count = 0
    fail_count = 0
    total_inserted = 0
    total_skipped = 0
    start_time = time.time()
    
    for i, stock in enumerate(stocks, 1):
        aksymbol = stock_code_to_aksymbol(stock)
        
        try:
            df = fetch_financial_data(aksymbol)
            
            if df is None or df.empty:
                empty_count += 1
            else:
                n_insert, n_skip = save_to_db(conn, stock, df)
                total_inserted += n_insert
                total_skipped += n_skip
                
                if n_insert > 0:
                    success_count += 1
                else:
                    empty_count += 1
        
        except Exception as e:
            fail_count += 1
            logging.error(f"{stock}: 未捕获异常 - {e}")
        
        if i % PROGRESS_EVERY == 0 or i == 1:
            elapsed = time.time() - start_time
            eta = (elapsed / i) * (total - i) if i > 0 else 0
            logging.info(
                f"[{i}/{total}] {stock} ({aksymbol})  "
                f"成功:{success_count} 失败:{fail_count} 空:{empty_count}  "
                f"入库:{total_inserted} 跳过:{total_skipped}  "
                f"耗时:{elapsed:.0f}s ETA:{eta:.0f}s"
            )
        
        time.sleep(REQUEST_INTERVAL)
    
    conn.close()
    
    elapsed_total = time.time() - start_time
    logging.info("\n" + "=" * 60)
    logging.info(f"拉取完成！")
    logging.info(f"  总耗时: {elapsed_total:.0f}秒 ({elapsed_total/60:.1f}分钟)")
    logging.info(f"  总股票数: {total}")
    logging.info(f"  成功入库: {success_count}")
    logging.info(f"  接口失败: {fail_count}")
    logging.info(f"  无数据/空: {empty_count}")
    logging.info(f"  插入记录数: {total_inserted}")
    logging.info(f"  跳过记录数: {total_skipped}")
    logging.info(f"  详细日志: {log_file}")
    logging.info("=" * 60)


if __name__ == "__main__":
    main()
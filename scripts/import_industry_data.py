# import_industry_data.py
"""
申万行业每日行情数据导入脚本（支持单日或日期区间）
用法: python import_industry_data.py 20260720                 # 单日
      python import_industry_data.py 20260720 20260725         # 日期区间
"""

import pandas as pd
import pymssql
import configparser
import os
import re
import sys
from datetime import datetime, timedelta

# ============ 配置区 ============
DATA_DIR = r"D:\projects\Baostock-data\data\boarddata"
SCRIPT_DIR = r"D:\projects\Baostock-data\scripts"
CONFIG_PATH = r"D:\projects\Baostock-data\src\config.ini"

FILE_TEMPLATES = {
    "SWL1_Board_daily_{date}.xlsx": "industry_sw1_daily",
    "SWL2_Board_daily_{date}.xlsx": "industry_sw2_daily",
}

COLUMN_MAPPING = {
    "代码": "board_code",
    "名称": "board_name",
    "涨幅%": "pct_chg",
    "成交量": "volume",
    "换手%": "turn",
    "涨速%": "pct_chg_speed",
    "成交额": "amount",
    "振幅%": "amplitude",
    "涨停家数": "limit_up_count",
    "跌停家数": "limit_down_count",
    "上涨家数": "up_count",
    "下跌家数": "down_count",
    "5日涨幅%": "pct_chg_5d",
    "10日涨幅%": "pct_chg_10d",
    "20日涨幅%": "pct_chg_20d",
    "60日涨幅%": "pct_chg_60d",
    "120日涨幅%": "pct_chg_120d",
    "250日涨幅%": "pct_chg_250d",
    "年初至今涨幅%": "pct_chg_ytd",
    "周涨幅%": "pct_chg_1w",
    "月涨幅%": "pct_chg_1m",
}


def parse_date(date_str):
    date_str = date_str.replace("-", "").strip()
    if len(date_str) != 8 or not date_str.isdigit():
        raise ValueError(f"日期格式错误: {date_str}，应为 YYYYMMDD 或 YYYY-MM-DD")
    return datetime.strptime(date_str, "%Y%m%d").date()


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


def read_choice_excel(filepath):
    df = pd.read_excel(filepath, dtype={"代码": str})
    if "序号" in df.columns:
        df = df.drop(columns=["序号"])
    code_col = df.columns[0]
    df = df[df[code_col].notna()]
    df = df[~df[code_col].astype(str).str.contains("数据来源")]
    return df


def clean_data(df):
    df = df.rename(columns=COLUMN_MAPPING)
    keep_cols = [c for c in COLUMN_MAPPING.values() if c in df.columns]
    df = df[keep_cols].copy()
    if "board_code" in df.columns:
        df["board_code"] = df["board_code"].astype(str).str.strip()
    if "board_name" in df.columns:
        df["board_name"] = df["board_name"].astype(str).str.strip()
    for col in df.columns:
        if col not in ["board_code", "board_name", "date"]:
            df[col] = df[col].where(pd.notna(df[col]), None)
    return df


def delete_existing_data(cursor, table_name, trade_date):
    sql = f"DELETE FROM {table_name} WHERE date = %s"
    cursor.execute(sql, (trade_date,))


def import_to_db(df, table_name, conn, trade_date):
    cursor = conn.cursor()
    df["date"] = trade_date
    df["update_time"] = datetime.now()
    delete_existing_data(cursor, table_name, trade_date)

    columns_order = [
        "date", "board_code", "board_name",
        "pct_chg", "volume", "turn", "pct_chg_speed",
        "amount", "amplitude",
        "up_count", "down_count", "limit_up_count", "limit_down_count",
        "pct_chg_5d", "pct_chg_10d", "pct_chg_20d",
        "pct_chg_60d", "pct_chg_120d", "pct_chg_250d",
        "pct_chg_ytd", "pct_chg_1w", "pct_chg_1m",
        "update_time"
    ]
    available_cols = [c for c in columns_order if c in df.columns]
    col_names = ", ".join(available_cols)
    placeholders = ", ".join(["%s"] * len(available_cols))
    sql = f"INSERT INTO {table_name} ({col_names}) VALUES ({placeholders})"

    rows = []
    for _, row in df[available_cols].iterrows():
        row_values = tuple(
            None if (isinstance(v, float) and pd.isna(v)) else v
            for v in row
        )
        rows.append(row_values)

    cursor.executemany(sql, rows)
    conn.commit()
    cursor.close()
    print(f"  ✓ {len(rows)} 条")


def import_date(conn, trade_date):
    """导入单日数据"""
    date_str = trade_date.strftime("%Y%m%d")
    success = 0
    fail = 0

    for file_template, table_name in FILE_TEMPLATES.items():
        filename = file_template.format(date=date_str)
        filepath = os.path.join(DATA_DIR, filename)
        print(f"  {filename}")
        if not os.path.exists(filepath):
            print(f"    ⚠ 文件不存在")
            fail += 1
            continue
        try:
            df = read_choice_excel(filepath)
            if df.empty:
                print(f"    ⚠ 无有效数据")
                fail += 1
                continue
            df = clean_data(df)
            import_to_db(df, table_name, conn, trade_date)
            success += 1
        except Exception as e:
            print(f"    ✗ {e}")
            fail += 1

    return success, fail


def main():
    if len(sys.argv) < 2:
        print("用法: python import_industry_data.py <开始日期> [结束日期]")
        print("示例: python import_industry_data.py 20260720")
        print("      python import_industry_data.py 20260720 20260725")
        sys.exit(1)

    start_date = parse_date(sys.argv[1])
    if len(sys.argv) >= 3:
        end_date = parse_date(sys.argv[2])
    else:
        end_date = start_date

    if end_date < start_date:
        start_date, end_date = end_date, start_date

    print("=" * 60)
    print(f"申万行业每日行情数据导入")
    print(f"日期区间: {start_date} ~ {end_date}")
    print("=" * 60)

    db_config = load_db_config(CONFIG_PATH)
    print(f"数据库: {db_config['server']}/{db_config['database']}")

    conn = pymssql.connect(**db_config)
    print("数据库连接成功\n")

    total_success = 0
    total_fail = 0
    current = start_date
    while current <= end_date:
        print(f"[{current}]")
        s, f = import_date(conn, current)
        total_success += s
        total_fail += f
        current += timedelta(days=1)

    conn.close()
    print(f"\n完成！成功: {total_success}, 失败: {total_fail}")


if __name__ == "__main__":
    main()
# scripts/import_industry_board.py
"""
从Choice导出的申万行业列表Excel导入industry_board_sw表
文件目录: D:\projects\Baostock-data\data\boarddata\
"""

import pandas as pd
import pymssql
import configparser
import os

CONFIG_PATH = r"D:\projects\Baostock-data\src\config.ini"
DATA_DIR = r"D:\projects\Baostock-data\data\boarddata"

FILES = {
    "申万一级-行情报价（板块监控）.xlsx": 1,
    "申万二级-行情报价（板块监控）.xlsx": 2,
}

def load_db_config():
    config = configparser.ConfigParser()
    config.read(CONFIG_PATH, encoding="utf-8")
    section = config["sqlserver"]
    return {
        "server": section.get("server", "localhost"),
        "database": section.get("database", "BaostockData"),
        "user": section.get("username", ""),
        "password": section.get("password", ""),
    }

def import_industry_boards():
    conn = pymssql.connect(**load_db_config())
    cursor = conn.cursor()

    for filename, level in FILES.items():
        filepath = os.path.join(DATA_DIR, filename)
        if not os.path.exists(filepath):
            print(f"  ⚠️ 文件不存在: {filename}")
            continue

        df = pd.read_excel(filepath, dtype={"代码": str})
        df = df[df["代码"].notna() & (df["代码"] != "")]
        print(f"\n处理: {filename} ({len(df)} 行)")

        for _, row in df.iterrows():
            board_code = str(row["代码"]).strip()
            board_name = str(row["名称"]).strip()

            try:
                cursor.execute("""
                    INSERT INTO industry_board_sw (board_code, board_name, parent_code, level)
                    VALUES (%s, %s, NULL, %s)
                """, (board_code, board_name, level))
            except:
                pass

        print(f"  ✓ 导入完成")

    conn.commit()
    cursor.close()
    conn.close()
    print("\n全部完成")

if __name__ == "__main__":
    import_industry_boards()
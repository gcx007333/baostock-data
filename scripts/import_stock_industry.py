# scripts/import_stock_industry.py
"""
从Choice导出的行业个股Excel文件导入stock_industry_sw表
同时导入一级和二级行业映射，并自动设定二级行业的parent_code
文件目录: D:\projects\Baostock-data\data\boarddata\申万一级
          D:\projects\Baostock-data\data\boarddata\申万二级
"""

import pandas as pd
import pymssql
import configparser
import os

DATA_DIR = r"D:\projects\Baostock-data\data\boarddata"
CONFIG_PATH = r"D:\projects\Baostock-data\src\config.ini"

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

def get_board_map(conn, level):
    """获取行业 名称→board_code 映射"""
    cursor = conn.cursor()
    cursor.execute(f"SELECT board_name, board_code FROM industry_board_sw WHERE level = {level}")
    rows = cursor.fetchall()
    cursor.close()
    return {row[0]: row[1] for row in rows}

def guess_stock_code(code):
    code = str(code).strip()
    if len(code) != 6 or not code.isdigit():
        return None
    if code.startswith(('6', '5', '9')):
        return f"sh.{code}"
    elif code.startswith(('0', '3', '1', '2')):
        return f"sz.{code}"
    return None

def import_level(conn, sub_dir, level):
    """导入一个层级的行业个股映射，返回(插入数, 未匹配行业列表)"""
    data_dir = os.path.join(DATA_DIR, sub_dir)
    if not os.path.exists(data_dir):
        print(f"  ⚠️ 目录不存在: {data_dir}")
        return 0, []

    board_map = get_board_map(conn, level)
    files = [f for f in os.listdir(data_dir) if f.endswith('.xlsx') and f != '行情报价（板块监控）.xlsx']
    total = 0
    skipped = []

    for filename in files:
        industry_name = filename.split('-')[0].strip()

        # 如果直接匹配不上，尝试去掉Ⅱ后缀再匹配
        if industry_name not in board_map:
            alt_name = industry_name.replace('Ⅱ', '')
            if alt_name in board_map:
                industry_name = alt_name

        if industry_name not in board_map:
            skipped.append(industry_name)
            continue

        board_code = board_map[industry_name]
        filepath = os.path.join(data_dir, filename)

        try:
            df = pd.read_excel(filepath, dtype={"代码": str})
            df = df[df["代码"].notna() & (df["代码"] != "")]
            if "代码" not in df.columns:
                continue

            cursor = conn.cursor()
            count = 0
            for _, row in df.iterrows():
                stock_code = guess_stock_code(row["代码"])
                if stock_code is None:
                    continue
                try:
                    cursor.execute("""
                        INSERT INTO stock_industry_sw (stock_code, board_code, board_level)
                        VALUES (%s, %s, %s)
                    """, (stock_code, board_code, level))
                    count += 1
                except:
                    pass
            conn.commit()
            cursor.close()
            total += count
        except Exception as e:
            print(f"  ✗ {filename}: {e}")

    return total, skipped

def set_parent_codes(conn):
    """根据股票的一级和二级映射，反推二级行业的parent_code"""
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE industry_board_sw
        SET parent_code = (
            SELECT TOP 1 l1.board_code
            FROM stock_industry_sw l2
            JOIN stock_industry_sw l1 ON l2.stock_code = l1.stock_code AND l1.board_level = 1
            WHERE l2.board_code = industry_board_sw.board_code AND l2.board_level = 2
        )
        WHERE level = 2 AND parent_code IS NULL
    """)
    updated = cursor.rowcount
    conn.commit()
    cursor.close()
    return updated

def import_stock_industry():
    conn = pymssql.connect(**load_db_config())

    print("导入一级行业个股...")
    l1_total, l1_skipped = import_level(conn, "申万一级", 1)
    print(f"  一级: {l1_total} 条")

    print("导入二级行业个股...")
    l2_total, l2_skipped = import_level(conn, "申万二级", 2)
    print(f"  二级: {l2_total} 条")

    print("设定二级行业parent_code...")
    updated = set_parent_codes(conn)
    print(f"  更新: {updated} 个")

    conn.close()

    if l1_skipped:
        print(f"\n一级未匹配行业: {l1_skipped}")
    if l2_skipped:
        print(f"二级未匹配行业: {l2_skipped}")

    print(f"\n完成: 一级{l1_total}条, 二级{l2_total}条, parent_code{updated}个")

if __name__ == "__main__":
    import_stock_industry()
#scripts/update_daily_spot.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全市场快照数据更新脚本
- 每天收盘后运行一次
- 保存东方财富所有字段
- 股票代码自动加前缀
- 处理NaN值
"""
import os
import akshare as ak
import pandas as pd
import numpy as np
import pymssql
import configparser
from datetime import datetime
import sys
import logging

def get_project_root():
    """获取项目根目录"""
    # 当前文件路径: D:\projects\Baostock-data\scripts\update_daily_spot.py
    current_file = os.path.abspath(__file__)
    # 上一级目录: D:\projects\Baostock-data\scripts
    scripts_dir = os.path.dirname(current_file)
    # 上两级目录: D:\projects\Baostock-data
    project_root = os.path.dirname(scripts_dir)
    return project_root

# ========== 配置读取 ==========
config = configparser.ConfigParser()
config.read(os.path.join(get_project_root(), 'src', 'config.ini'), encoding='utf-8')

server = config.get('sqlserver', 'server')
database = config.get('sqlserver', 'database')
username = config.get('sqlserver', 'username')
password = config.get('sqlserver', 'password')

# ========== 设置日志 ==========
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(get_project_root(), 'results', 'logs', 'market_snapshot.log'), encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# ========== 连接SQL Server ==========
try:
    conn = pymssql.connect(
        server=server,
        user=username,
        password=password,
        database=database,
        charset='UTF-8'
    )
    cursor = conn.cursor()
    logging.info("✅ 数据库连接成功")
except Exception as e:
    logging.error(f"❌ 数据库连接失败: {e}")
    sys.exit(1)

# ========== 连接SQL Server ==========
try:
    conn = pymssql.connect(
        server=server,
        user=username,
        password=password,
        database=database,
        charset='UTF-8'
    )
    cursor = conn.cursor()
    logging.info("✅ 数据库连接成功")
except Exception as e:
    logging.error(f"❌ 数据库连接失败: {e}")
    sys.exit(1)

# ========== 1. 获取当天日期 ==========
today = datetime.now().date()
logging.info(f"📅 当前日期: {today}")

# ========== 2. 检查今天是否已有数据 ==========
cursor.execute("SELECT COUNT(*) FROM daily_market_snapshot WHERE [date] = %s", (today,))
count = cursor.fetchone()[0]
if count > 0:
    logging.info(f"✅ 今天 ({today}) 已有 {count} 条数据，跳过")
    sys.exit(0)

# ========== 3. 获取全市场实时数据 ==========
logging.info("📥 正在从东方财富获取A股实时数据...")

try:
    df = ak.stock_zh_a_spot_em()
    logging.info(f"✅ 获取成功，共 {len(df)} 只股票")
except Exception as e:
    logging.error(f"❌ 获取失败: {e}")
    sys.exit(1)

# ========== 4. 转换股票代码格式 ==========
def format_code(raw_code):
    try:
        code_str = str(raw_code).zfill(6)
        if code_str.startswith('6'):
            return f"sh.{code_str}"
        elif code_str.startswith(('0', '3')):
            return f"sz.{code_str}"
        return None
    except:
        return None

# ========== 5. 安全转换函数 ==========
def safe_float(value):
    try:
        if pd.isna(value) or value is None:
            return None
        return float(value)
    except:
        return None

def safe_int(value):
    try:
        if pd.isna(value) or value is None:
            return None
        return int(float(value))
    except:
        return None

def safe_str(value):
    try:
        if pd.isna(value) or value is None:
            return None
        return str(value).strip()
    except:
        return None

# ========== 6. 准备数据 ==========
logging.info("🔄 正在处理数据...")

records = []
invalid_count = 0
total = len(df)

for idx, row in df.iterrows():
    try:
        raw_code = safe_str(row.get('代码'))
        if not raw_code:
            invalid_count += 1
            continue
            
        code = format_code(raw_code)
        if not code:
            invalid_count += 1
            continue
        
        record = [
            code, today,
            safe_str(row.get('名称')),
            safe_float(row.get('最新价')),
            safe_float(row.get('涨跌幅')),
            safe_float(row.get('涨跌额')),
            safe_int(row.get('成交量')),
            safe_float(row.get('成交额')),
            safe_float(row.get('振幅')),
            safe_float(row.get('最高')),
            safe_float(row.get('最低')),
            safe_float(row.get('今开')),
            safe_float(row.get('昨收')),
            safe_float(row.get('量比')),
            safe_float(row.get('换手率')),
            safe_float(row.get('市盈率-动态')),
            safe_float(row.get('市净率')),
            safe_float(row.get('总市值')),
            safe_float(row.get('流通市值')),
            safe_float(row.get('涨速')),
            safe_float(row.get('5分钟涨跌')),
            safe_float(row.get('60日涨跌幅')),
            safe_float(row.get('年初至今涨跌幅'))
        ]
        records.append(tuple(record))
        
        if (idx + 1) % 1000 == 0:
            logging.info(f"  已处理 {idx + 1}/{total} 条")
        
    except Exception as e:
        invalid_count += 1
        continue

logging.info(f"✅ 有效数据: {len(records)} 条")
logging.info(f"⚠️ 无效数据: {invalid_count} 条")

if len(records) == 0:
    logging.warning("⚠️ 没有有效数据，退出")
    sys.exit(0)

# ========== 7. 写入数据库（所有字段名加方括号）==========
logging.info(f"💾 正在写入 {len(records)} 条记录到数据库...")

inserted = 0
updated = 0
failed = 0
batch_size = 500

# 所有字段名加方括号，避免关键字冲突
insert_sql = """
INSERT INTO daily_market_snapshot (
    [code], [date], [name], [latest_price], [change_percent], [change_amount],
    [volume], [turnover], [amplitude], [high], [low], [open], [pre_close],
    [volume_ratio], [turnover_rate], [pe_ttm], [pb], [market_cap],
    [circulating_cap], [speed], [change_5min], [change_60day], [change_ytd]
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
)
"""

update_sql = """
UPDATE daily_market_snapshot SET
    [name] = %s, [latest_price] = %s, [change_percent] = %s, [change_amount] = %s,
    [volume] = %s, [turnover] = %s, [amplitude] = %s, [high] = %s, [low] = %s,
    [open] = %s, [pre_close] = %s, [volume_ratio] = %s, [turnover_rate] = %s,
    [pe_ttm] = %s, [pb] = %s, [market_cap] = %s, [circulating_cap] = %s,
    [speed] = %s, [change_5min] = %s, [change_60day] = %s, [change_ytd] = %s,
    [update_time] = GETDATE()
WHERE [code] = %s AND [date] = %s
"""

for i in range(0, len(records), batch_size):
    batch = records[i:i+batch_size]
    
    for record in batch:
        try:
            cursor.execute(insert_sql, record)
            inserted += 1
        except pymssql.IntegrityError:
            # 主键冲突，执行更新
            update_params = record[2:] + (record[0], record[1])
            cursor.execute(update_sql, update_params)
            updated += 1
        except Exception as e:
            failed += 1
            if failed <= 10:
                logging.error(f"    处理失败 {record[0]}: {e}")
    
    conn.commit()
    logging.info(f"  已处理 {i + len(batch)} / {len(records)} 条")

logging.info(f"\n✅ 成功插入: {inserted} 条")
logging.info(f"✅ 成功更新: {updated} 条")
if failed > 0:
    logging.warning(f"⚠️ 处理失败: {failed} 条")

# ========== 8. 关闭连接 ==========
cursor.close()
conn.close()
logging.info("\n🎉 市场快照数据更新完成!")
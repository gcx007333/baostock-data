#scripts/update_dividend_fhps.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
更新分红数据 - 使用东方财富分红配送接口
接口: stock_fhps_em
- 按报告期获取全市场分红数据
- 直接包含股息率字段
- 支持历史数据初始化
"""

import akshare as ak
import pandas as pd
import numpy as np
import pymssql
import configparser
from datetime import datetime, timedelta
import sys
import logging
import os
import time

def get_project_root():
    """获取项目根目录"""
    current_file = os.path.abspath(__file__)
    scripts_dir = os.path.dirname(current_file)
    project_root = os.path.dirname(scripts_dir)
    return project_root

# ========== 配置读取 ==========
config = configparser.ConfigParser()
config.read(os.path.join(get_project_root(), 'src', 'config.ini'), encoding='utf-8')

server = config.get('sqlserver', 'server')
database = config.get('sqlserver', 'database')
username = config.get('sqlserver', 'username')
password = config.get('sqlserver', 'password')

# ========== 确保日志目录存在 ==========
log_dir = os.path.join(get_project_root(), 'results', 'logs')
if not os.path.exists(log_dir):
    os.makedirs(log_dir, exist_ok=True)

# ========== 设置日志 ==========
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(log_dir, 'dividend_fhps.log'), encoding='utf-8'),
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

# ========== 1. 创建分红表 ==========
cursor.execute("""
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='dividend_fhps' AND xtype='U')
CREATE TABLE dividend_fhps (
    [code] VARCHAR(20) NOT NULL,
    [report_date] DATE NOT NULL,           -- 报告期 (如 2023-12-31)
    [name] NVARCHAR(50),
    [cash_per_10] DECIMAL(10,2),           -- 每10股派息(元)
    [cash_per_share] DECIMAL(10,4),        -- 每股派息(元)
    [dividend_yield] DECIMAL(10,4),        -- 股息率%
    [eps] DECIMAL(10,4),                   -- 每股收益
    [bps] DECIMAL(10,4),                   -- 每股净资产
    [reserve] DECIMAL(10,4),               -- 每股公积金
    [retained] DECIMAL(10,4),               -- 每股未分配利润
    [profit_growth] DECIMAL(10,4),          -- 净利润同比增长%
    [total_shares] DECIMAL(20,2),           -- 总股本(亿)
    [announce_date] DATE,                   -- 预案公告日
    [ex_date] DATE,                          -- 除权除息日
    [progress] NVARCHAR(50),                 -- 方案进度
    [update_time] DATETIME DEFAULT GETDATE(),
    CONSTRAINT PK_dividend_fhps PRIMARY KEY ([code], [report_date])
)
""")
conn.commit()
logging.info("✅ 表 dividend_fhps 已就绪")

# ========== 2. 创建每日股息率表（方便查询）==========
cursor.execute("""
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='daily_dividend' AND xtype='U')
CREATE TABLE daily_dividend (
    [code] VARCHAR(20) NOT NULL,
    [date] DATE NOT NULL,
    [dividend_yield] DECIMAL(10,4),
    [dividend_per_share] DECIMAL(10,4),
    [ex_date] DATE,
    [report_date] DATE,
    [update_time] DATETIME DEFAULT GETDATE(),
    CONSTRAINT PK_daily_dividend PRIMARY KEY ([code], [date])
)
""")
conn.commit()
logging.info("✅ 表 daily_dividend 已就绪")

# ========== 3. 转换股票代码格式 ==========
def format_code(raw_code):
    """转换股票代码格式"""
    try:
        code_str = str(raw_code).zfill(6)
        if code_str.startswith('6'):
            return f"sh.{code_str}"
        elif code_str.startswith(('0', '3')):
            return f"sz.{code_str}"
        elif code_str.startswith('8'):
            return f"bj.{code_str}"
        return None
    except:
        return None

# ========== 4. 安全转换函数 ==========
def safe_float(value):
    """安全转换为float，NaN转为None"""
    try:
        if pd.isna(value) or value is None:
            return None
        val = pd.to_numeric(value, errors='coerce')
        if pd.isna(val):
            return None
        return float(val)
    except:
        return None

def safe_date(value):
    """安全转换日期"""
    try:
        if pd.isna(value) or value is None or value == 'NaT':
            return None
        return pd.to_datetime(value).date()
    except:
        return None

def safe_str(value):
    """安全转换为字符串"""
    try:
        if pd.isna(value) or value is None:
            return None
        return str(value).strip()
    except:
        return None

# ========== 5. 获取已存在的报告期 ==========
def get_existing_report_dates():
    """获取数据库中已有的报告期"""
    cursor.execute("SELECT DISTINCT [report_date] FROM dividend_fhps")
    return {row[0] for row in cursor.fetchall()}

existing_dates = get_existing_report_dates()
logging.info(f"📅 数据库中已有 {len(existing_dates)} 个报告期")

def generate_report_dates():
    today = datetime.now().date()
    y = today.year

    candidates = []
    for year in range(y, y - 3, -1):
        if today >= datetime(year + 1, 4, 30).date():
            candidates.append(f"{year}1231")
        if today >= datetime(year, 10, 31).date():
            candidates.append(f"{year}0930")
        if today >= datetime(year, 8, 31).date():
            candidates.append(f"{year}0630")
        if today >= datetime(year, 4, 30).date():
            candidates.append(f"{year}0331")

    candidates.sort(reverse=True)
    dates = candidates[:3]

    # 补上一年年报，保证实施进度更新
    last_year_annual = f"{y - 1}1231"
    if last_year_annual not in dates:
        dates.append(last_year_annual)

    return dates

dates_to_fetch = generate_report_dates()
logging.info(f"📅 需要获取的报告期: {len(dates_to_fetch)} 个")

if not dates_to_fetch:
    logging.info("✨ 所有分红数据已是最新，无需更新")
else:
    # ========== 7. 分批获取分红数据 ==========
    all_records = []
    failed_dates = []

    for i, date_str in enumerate(dates_to_fetch):
        logging.info(f"\n📦 [{i+1}/{len(dates_to_fetch)}] 获取报告期: {date_str}")

        try:
            # 获取分红数据
            df = ak.stock_fhps_em(date=date_str)
            logging.info(f"  原始数据: {len(df)} 条")

            if df.empty:
                logging.info(f"  ⏭️ 无数据")
                continue

            # 处理每一条数据
            date_records = 0
            for _, row in df.iterrows():
                try:
                    # 股票代码
                    raw_code = safe_str(row.get('代码'))
                    if not raw_code:
                        continue
                    code = format_code(raw_code)
                    if not code:
                        continue

                    # 报告期
                    report_date = datetime.strptime(date_str, "%Y%m%d").date()

                    # 现金分红比例 (每10股)
                    cash_per_10 = safe_float(row.get('现金分红-现金分红比例'))

                    # 每股派息
                    cash_per_share = cash_per_10 / 10 if cash_per_10 else None

                    # 股息率
                    div_yield = safe_float(row.get('现金分红-股息率'))

                    # 其他财务指标
                    eps = safe_float(row.get('每股收益'))
                    bps = safe_float(row.get('每股净资产'))
                    reserve = safe_float(row.get('每股公积金'))
                    retained = safe_float(row.get('每股未分配利润'))
                    profit_growth = safe_float(row.get('净利润同比增长'))
                    total_shares = safe_float(row.get('总股本'))

                    # 日期字段
                    announce_date = safe_date(row.get('预案公告日'))
                    ex_date = safe_date(row.get('除权除息日'))
                    progress = safe_str(row.get('方案进度'))

                    record = (
                        code,
                        report_date,
                        safe_str(row.get('名称')),
                        cash_per_10,
                        cash_per_share,
                        div_yield,
                        eps,
                        bps,
                        reserve,
                        retained,
                        profit_growth,
                        total_shares,
                        announce_date,
                        ex_date,
                        progress
                    )
                    all_records.append(record)
                    date_records += 1

                except Exception as e:
                    logging.debug(f"    处理行失败: {e}")
                    continue

            logging.info(f"  ✅ 有效数据: {date_records} 条")
            time.sleep(0.5)  # 礼貌性延迟

        except Exception as e:
            logging.error(f"  ❌ 获取失败: {e}")
            failed_dates.append(date_str)
            time.sleep(2)

    # ========== 8. 写入数据库 ==========
    if all_records:
        logging.info(f"\n💾 正在写入 {len(all_records)} 条记录到 dividend_fhps...")

        inserted = 0
        failed = 0
        batch_size = 500

        for i in range(0, len(all_records), batch_size):
            batch = all_records[i:i+batch_size]

            for record in batch:
                try:
                    cursor.execute("""
                    MERGE dividend_fhps AS target
                    USING (SELECT 
                        %s AS [code], %s AS [report_date], %s AS [name],
                        %s AS [cash_per_10], %s AS [cash_per_share], %s AS [dividend_yield],
                        %s AS [eps], %s AS [bps], %s AS [reserve], %s AS [retained],
                        %s AS [profit_growth], %s AS [total_shares],
                        %s AS [announce_date], %s AS [ex_date], %s AS [progress]
                    ) AS source
                    ON target.[code] = source.[code] AND target.[report_date] = source.[report_date]
                    WHEN MATCHED THEN
                        UPDATE SET 
                            [name] = source.[name],
                            [cash_per_10] = source.[cash_per_10],
                            [cash_per_share] = source.[cash_per_share],
                            [dividend_yield] = source.[dividend_yield],
                            [eps] = source.[eps],
                            [bps] = source.[bps],
                            [reserve] = source.[reserve],
                            [retained] = source.[retained],
                            [profit_growth] = source.[profit_growth],
                            [total_shares] = source.[total_shares],
                            [announce_date] = source.[announce_date],
                            [ex_date] = source.[ex_date],
                            [progress] = source.[progress],
                            [update_time] = GETDATE()
                    WHEN NOT MATCHED THEN
                        INSERT (
                            [code], [report_date], [name],
                            [cash_per_10], [cash_per_share], [dividend_yield],
                            [eps], [bps], [reserve], [retained],
                            [profit_growth], [total_shares],
                            [announce_date], [ex_date], [progress]
                        )
                        VALUES (
                            source.[code], source.[report_date], source.[name],
                            source.[cash_per_10], source.[cash_per_share], source.[dividend_yield],
                            source.[eps], source.[bps], source.[reserve], source.[retained],
                            source.[profit_growth], source.[total_shares],
                            source.[announce_date], source.[ex_date], source.[progress]
                        );
                    """, record)
                    inserted += 1
                except Exception as e:
                    failed += 1
                    logging.error(f"    插入失败 {record[0]}-{record[1]}: {e}")

            conn.commit()
            logging.info(f"  已写入 {i + len(batch)} / {len(all_records)} 条")

        logging.info(f"\n✅ 分红数据写入完成: {inserted} 成功, {failed} 失败")
        if failed_dates:
            logging.info(f"⚠️ 失败的报告期: {failed_dates}")
    else:
        logging.info("⏭️ 没有新数据需要写入")

# ========== 9. 更新每日股息率表 ==========
logging.info("\n🔄 更新每日股息率表...")

# 获取最新股价
cursor.execute("""
SELECT [code], MAX([date]) as last_date
FROM kline_daily WITH (NOLOCK) 
GROUP BY [code]
""")
latest_dates = {row[0]: row[1] for row in cursor.fetchall()}

price_data = {}
for code, last_date in latest_dates.items():
    cursor.execute("""
    SELECT [close] FROM kline_daily WITH (NOLOCK)
    WHERE [code] = %s AND [date] = %s
    """, (code, last_date))
    row = cursor.fetchone()
    if row and row[0]:
        price_data[code] = float(row[0])

logging.info(f"📈 获取到 {len(price_data)} 只股票的最新价格")

# 获取最近一年的分红
today = datetime.now().date()
one_year_ago = today - timedelta(days=365)

cursor.execute("""
SELECT 
    [code],
    SUM([cash_per_share]) as annual_dividend,
    MAX([dividend_yield]) as latest_yield,
    MAX([ex_date]) as last_ex_date
FROM dividend_fhps
WHERE [ex_date] >= %s AND [progress] LIKE '%实施%'
GROUP BY [code]
""", (one_year_ago,))

dividend_summary = cursor.fetchall()
logging.info(f"📊 最近一年有实施分红的股票: {len(dividend_summary)} 只")

# 计算每日股息率
daily_records = []
today_str = today.strftime("%Y-%m-%d")

for row in dividend_summary:
    code = row[0]
    # 🔧 修复点：将 SQL Server 返回的 Decimal 类型显式转换为 float
    annual_dividend = float(row[1] or 0)
    latest_yield = row[2]
    last_ex_date = row[3]

    price = price_data.get(code)
    if not price:
        continue

    # 优先使用接口返回的股息率，否则自己计算
    if latest_yield and latest_yield > 0:
        div_yield = latest_yield
    else:
        div_yield = (annual_dividend / price * 100) if annual_dividend > 0 else None

    if div_yield and 0 < div_yield < 30:
        daily_records.append((
            code,
            today_str,
            div_yield,
            annual_dividend,
            last_ex_date,
            None  # report_date 先留空
        ))

logging.info(f"📊 计算出 {len(daily_records)} 只股票的今日股息率")

# 写入每日股息率表
if daily_records:
    inserted = 0
    for record in daily_records:
        try:
            cursor.execute("""
            MERGE daily_dividend AS target
            USING (SELECT %s AS [code], %s AS [date], %s AS [dividend_yield], 
                          %s AS [dividend_per_share], %s AS [ex_date], %s AS [report_date]) AS source
            ON target.[code] = source.[code] AND target.[date] = source.[date]
            WHEN MATCHED THEN
                UPDATE SET 
                    [dividend_yield] = source.[dividend_yield],
                    [dividend_per_share] = source.[dividend_per_share],
                    [ex_date] = source.[ex_date],
                    [update_time] = GETDATE()
            WHEN NOT MATCHED THEN
                INSERT ([code], [date], [dividend_yield], [dividend_per_share], [ex_date], [report_date])
                VALUES (source.[code], source.[date], source.[dividend_yield], 
                        source.[dividend_per_share], source.[ex_date], source.[report_date]);
            """, record)
            inserted += 1
        except Exception as e:
            logging.error(f"  插入失败 {record[0]}: {e}")

    conn.commit()
    logging.info(f"✅ 每日股息率表更新完成: {inserted} 条")
else:
    logging.info("⏭️ 没有股息率数据需要更新")

# ========== 10. 统计信息 ==========
logging.info(f"\n{'='*50}")
logging.info(f"✅ 所有任务完成!")
logging.info(f"📅 执行日期: {today}")
logging.info(f"📊 分红数据: {len(all_records) if 'all_records' in locals() else 0} 条")
logging.info(f"📊 每日股息率: {len(daily_records)} 条")
logging.info(f"{'='*50}")

# ========== 11. 关闭连接 ==========
cursor.close()
conn.close()
logging.info("\n🎉 程序执行完毕!")
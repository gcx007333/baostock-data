#scripts/update_ret_20d.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
高效更新 daily_ret_20d 表（20日收益率）
采用批量向量化计算，大幅提升性能
支持日期区间，自动跳过非交易日
已修复 pandas pct_change 的 FutureWarning 及 SQL Server 保留字问题
优化写入逻辑：使用临时表 + 单条 MERGE 解决越写越慢的问题
加入详细进度监控，实时显示写入速度与剩余时间
"""

import pymssql
import pandas as pd
import numpy as np
import configparser
from datetime import datetime, timedelta
import os
import sys
import argparse
import time

# ========== 解析命令行参数 ==========
parser = argparse.ArgumentParser(description='批量更新 daily_ret_20d 表（高效监控版）')
parser.add_argument('--start', type=str, required=True, help='起始日期 (YYYY-MM-DD)')
parser.add_argument('--end', type=str, required=True, help='截止日期 (YYYY-MM-DD)')
args = parser.parse_args()

# ========== 获取配置文件路径 ==========
def get_config_path():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    src_dir = os.path.join(project_root, 'src')
    cwd = os.getcwd()
    
    possible_paths = [
        os.path.join(src_dir, 'config.ini'),
        os.path.join(project_root, 'config.ini'),
        os.path.join(cwd, 'config.ini'),
    ]
    
    for path in possible_paths:
        if os.path.exists(path):
            return path
    return None

config_path = get_config_path()
if not config_path or not os.path.exists(config_path):
    print("❌ 未找到配置文件！")
    sys.exit(1)

config = configparser.ConfigParser()
config.read(config_path, encoding='utf-8')

server = config.get('sqlserver', 'server', fallback='localhost')
database = config.get('sqlserver', 'database', fallback='BaoStockData')
username = config.get('sqlserver', 'username', fallback=None)
password = config.get('sqlserver', 'password', fallback=None)
is_windows = os.name == 'nt'

print(f"\n{'='*70}")
print(f"🔌 数据库连接配置")
print(f"{'='*70}")
print(f"系统: {'Windows' if is_windows else 'Linux/WSL'}")
print(f"服务器: {server}")
print(f"数据库: {database}")
print(f"用户名: {username or 'Windows集成认证'}")

# 连接数据库（超时设置为 5 分钟，避免大查询超时）
try:
    if username and password:
        conn = pymssql.connect(
            server=server, user=username, password=password,
            database=database, charset='UTF-8', timeout=300, login_timeout=300,
            autocommit=True  # ✅ 关键修改：关闭隐式事务
        )
    elif is_windows:
        conn = pymssql.connect(
            server=server, database=database,
            charset='UTF-8', timeout=300, login_timeout=300,
            autocommit=True  # ✅ 关键修改：关闭隐式事务
        )
    else:
        print("❌ 在Linux/WSL下必须提供用户名和密码")
        sys.exit(1)
    print("✅ 数据库连接成功")
    cursor = conn.cursor()
    cursor.execute("SELECT @@VERSION")
    print(f"SQL Server 版本: {cursor.fetchone()[0][:50]}...")
    cursor.execute("SET LOCK_TIMEOUT 300000;")  # 锁等待也放宽到 5 分钟
    cursor.close()
except Exception as e:
    print(f"❌ 连接失败: {e}")
    sys.exit(1)

# ========== 确保目标表存在 ==========
print("\n📋 检查目标表...")
cursor = conn.cursor()
try:
    cursor.execute("""
        IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='daily_ret_20d' AND xtype='U')
        CREATE TABLE daily_ret_20d (
            code NVARCHAR(20) NOT NULL,
            date NVARCHAR(20) NOT NULL,
            ret_20d DECIMAL(18,6),
            update_time DATETIME DEFAULT GETDATE(),
            CONSTRAINT PK_daily_ret_20d PRIMARY KEY (code, date)
        )
    """)
    conn.commit()
    cursor.close()
    print("✅ 表检查完成")
except Exception as e:
    print(f"❌ 创建表失败: {e}")
    sys.exit(1)

# ========== 确定日期范围 ==========
start_date = datetime.strptime(args.start, '%Y-%m-%d')
end_date = datetime.strptime(args.end, '%Y-%m-%d')

# 为计算20日收益率，需要多往前取足够数据（保证每个目标日期前至少有20个交易日）
global_start = start_date - timedelta(days=120)
global_start_str = global_start.strftime('%Y-%m-%d')
end_date_str = end_date.strftime('%Y-%m-%d')

print(f"\n📅 目标日期范围: {args.start} 到 {args.end}")
print(f"📊 数据查询范围: {global_start_str} 到 {end_date_str}")

# ========== 一次性读取所有需要的日线数据 ==========
print("\n🔄 正在从数据库读取日线数据...")
query = """
SELECT [code], [date], [close]
FROM kline_daily WITH (NOLOCK)
WHERE [date] BETWEEN %s AND %s
ORDER BY [code], [date]
"""
cursor = conn.cursor()
read_start = time.time()
cursor.execute(query, (global_start_str, end_date_str))
rows = cursor.fetchall()
read_elapsed = time.time() - read_start
cursor.close()

if not rows:
    print("❌ 未查询到任何日线数据，请检查数据库或日期范围")
    sys.exit(1)

print(f"✅ 读取到 {len(rows)} 条记录，耗时 {read_elapsed:.2f} 秒")

# 转换为 DataFrame，列名使用小写（pymssql 返回的列名就是小写）
df = pd.DataFrame(rows, columns=['code', 'date', 'close'])
df['close'] = pd.to_numeric(df['close'], errors='coerce')
df['date'] = pd.to_datetime(df['date'])

# 删除无效数据
df = df.dropna(subset=['close']).copy()
print(f"📊 有效记录数: {len(df)}")

# ========== 批量计算20日收益率 ==========
print("\n⚙️ 正在计算20日收益率...")
calc_start = time.time()

df['ret_20d'] = df.groupby('code')['close'].transform(
    lambda x: x.pct_change(periods=20, fill_method=None)
)

# 筛选出目标日期范围内的记录
target_dates = pd.date_range(start_date, end_date)
df_target = df[df['date'].isin(target_dates)].copy()
df_target['date'] = df_target['date'].dt.strftime('%Y-%m-%d')
df_target = df_target[['code', 'date', 'ret_20d']].dropna(subset=['ret_20d'])

calc_elapsed = time.time() - calc_start
print(f"✅ 计算完成，待写入记录数: {len(df_target)}，耗时 {calc_elapsed:.2f} 秒")

if len(df_target) == 0:
    print("⚠️ 没有需要写入的数据（可能是区间内无交易日或数据不足）")
    sys.exit(0)

# ========== 批量写入数据库（优化版 + 详细进度监控） ==========
print("\n💾 正在写入数据库（高效批量模式）...")

create_temp_sql = """
CREATE TABLE #temp_ret (
    code NVARCHAR(20) NOT NULL,
    date NVARCHAR(20) NOT NULL,
    ret_20d DECIMAL(18,6),
    PRIMARY KEY (code, date)
);
"""

insert_temp_sql = "INSERT INTO #temp_ret (code, date, ret_20d) VALUES (%s, %s, %s)"

# 移除 WITH (HOLDLOCK) 减少锁强度，避免不必要的阻塞
merge_sql = """
MERGE daily_ret_20d AS target
USING #temp_ret AS source
ON target.code = source.code AND target.date = source.date
WHEN MATCHED THEN
    UPDATE SET ret_20d = source.ret_20d, update_time = GETDATE()
WHEN NOT MATCHED THEN
    INSERT (code, date, ret_20d)
    VALUES (source.code, source.date, source.ret_20d);
"""

drop_temp_sql = "DROP TABLE #temp_ret"

# 关键优化：batch_size 降低至 2000，避免网络阻塞
batch_size = 2000
total_rows = len(df_target)
written = 0

# 将全部数据预先转换为列表（向量化操作，一次性完成）
all_data = list(zip(df_target['code'], df_target['date'], df_target['ret_20d']))

cursor = conn.cursor()
write_start = time.time()
batch_times = []  # 记录每个批次的耗时，用于预估剩余时间

try:
    for start_idx in range(0, total_rows, batch_size):
        batch_start = time.time()
        batch_data = all_data[start_idx:start_idx+batch_size]
        current_batch_size = len(batch_data)

        # 开始事务
        cursor.execute("BEGIN TRANSACTION")
        
        # 创建临时表并批量插入
        cursor.execute(create_temp_sql)
        cursor.executemany(insert_temp_sql, batch_data)
        
        # 执行 MERGE
        cursor.execute(merge_sql)
        
        # 清理临时表
        cursor.execute(drop_temp_sql)
        cursor.execute("COMMIT TRANSACTION")
        
        # 记录进度
        written += current_batch_size
        batch_elapsed = time.time() - batch_start
        batch_times.append(batch_elapsed)
        
        # 计算平均批次时间和预估剩余时间
        avg_batch_time = sum(batch_times) / len(batch_times)
        remaining_batches = (total_rows - written) / batch_size
        eta_seconds = avg_batch_time * remaining_batches
        
        # 计算当前写入速率（行/秒）
        rate = current_batch_size / batch_elapsed if batch_elapsed > 0 else 0
        
        print(f"  ✅ 批次 {len(batch_times):>3}：写入 {current_batch_size:>5} 条 | "
              f"耗时 {batch_elapsed:.2f}s | "
              f"速率 {rate:.0f} 行/秒 | "
              f"进度 {written}/{total_rows} ({written/total_rows*100:.1f}%) | "
              f"预计剩余 {timedelta(seconds=int(eta_seconds))}")

except Exception as e:
    cursor.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION")
    print(f"\n❌ 写入过程发生错误: {e}")
    conn.close()
    sys.exit(1)

write_elapsed = time.time() - write_start
cursor.close()
conn.close()

print(f"\n{'='*70}")
print(f"🎉 全部完成！")
print(f"📊 处理日期范围: {args.start} 至 {args.end}")
print(f"✅ 共写入 {total_rows} 条 20日收益率记录")
print(f"⏱️ 总写入耗时: {write_elapsed:.2f} 秒 (平均 {total_rows/write_elapsed:.0f} 行/秒)")
print(f"{'='*70}")
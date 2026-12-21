#scripts/download_money_flow.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
下载同花顺个股资金流数据并存入SQL Server
支持: 即时、3日排行、5日排行、10日排行
"""

import akshare as ak
import pandas as pd
import numpy as np
import pymssql
import configparser
from datetime import datetime
import os
import sys
import re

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

# ========== 连接SQL Server ==========
conn = pymssql.connect(
    server=server,
    user=username,
    password=password,
    database=database,
    charset='UTF-8'
)
cursor = conn.cursor()

# ========== 1. 创建目标表 ==========
cursor.execute("""
IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='daily_money_flow' AND xtype='U')
CREATE TABLE daily_money_flow (
    code VARCHAR(20) NOT NULL,
    date DATE NOT NULL,
    net_inflow_instant DECIMAL(20,2),  -- 即时净流入(万元)
    net_inflow_3d DECIMAL(20,2),       -- 3日净流入(万元)
    net_inflow_5d DECIMAL(20,2),       -- 5日净流入(万元)
    net_inflow_10d DECIMAL(20,2),      -- 10日净流入(万元)
    update_time DATETIME DEFAULT GETDATE(),
    CONSTRAINT PK_daily_money_flow PRIMARY KEY (code, date)
)
""")
conn.commit()
print("✅ 表 daily_money_flow 已就绪")

# ========== 2. 定义周期类型和对应的列名映射 ==========
PERIODS = [
    ('即时', 'instant', '资金净流入'),  # 即时周期的列名是'资金净流入'
    ('3日排行', '3d', '资金流入净额'),
    ('5日排行', '5d', '资金流入净额'),
    ('10日排行', '10d', '资金流入净额')
]

def parse_net_inflow(value):
    """
    解析资金流入净额，自动处理单位
    返回: 万元为单位的数值
    """
    try:
        if pd.isna(value) or value == '--' or value == '':
            return None
        
        value_str = str(value).strip()
        
        # 使用正则表达式提取数字和单位
        match = re.match(r'([-+]?\d*\.?\d+)([万亿]?)', value_str)
        if not match:
            return None
        
        num_str, unit = match.groups()
        num = float(num_str)
        
        # 单位转换到万元
        if unit == '亿':
            result = num * 10000
        elif unit == '万':
            result = num
        else:
            result = num / 10000
        
        return round(result, 2)
        
    except Exception:
        return None

def format_stock_code(code):
    """转换股票代码格式"""
    try:
        code_str = str(code).zfill(6)
        if code_str.startswith('6'):
            return f"sh.{code_str}"
        else:
            return f"sz.{code_str}"
    except:
        return None

def download_period(period_name, period_key, net_inflow_col):
    """下载指定周期的资金流数据"""
    print(f"\n📥 正在下载 {period_name} 资金流数据...")
    
    try:
        df = ak.stock_fund_flow_individual(symbol=period_name)
        print(f"  ✅ 下载完成，共 {len(df)} 条记录")
        print(f"  数据列: {df.columns.tolist()}")
        
        # 检查需要的列是否存在
        if net_inflow_col not in df.columns:
            print(f"  ⚠️ 列 '{net_inflow_col}' 不存在，尝试查找")
            # 尝试其他可能的列名
            possible_cols = ['资金流入净额', '资金净流入', '净额', '净流入']
            for col in possible_cols:
                if col in df.columns:
                    net_inflow_col = col
                    print(f"  使用列: {col}")
                    break
            else:
                print(f"  ❌ 无法找到资金流入列")
                return pd.DataFrame()
        
        # 重命名列
        df_clean = df.rename(columns={
            '股票代码': 'code',
            '股票简称': 'name',
            net_inflow_col: 'net_inflow_raw'
        })
        
        # 转换代码格式
        df_clean['code'] = df_clean['code'].apply(format_stock_code)
        
        # 解析净流入
        df_clean[f'net_inflow_{period_key}'] = df_clean['net_inflow_raw'].apply(parse_net_inflow)
        
        # 添加日期
        today = datetime.now().date()
        df_clean['date'] = today
        
        # 删除无效数据
        df_clean = df_clean.dropna(subset=['code', f'net_inflow_{period_key}'])
        
        print(f"  📊 有效数据: {len(df_clean)} 条")
        
        return df_clean[['code', 'date', f'net_inflow_{period_key}']]
        
    except Exception as e:
        print(f"  ❌ 下载失败: {e}")
        import traceback
        traceback.print_exc()
        return pd.DataFrame()

# ========== 3. 下载所有周期数据 ==========
print("\n" + "="*50)
print("开始下载个股资金流数据")
print("="*50)

all_data = {}
today = datetime.now().date()

# 下载每个周期的数据
for period_name, period_key, net_inflow_col in PERIODS:
    df = download_period(period_name, period_key, net_inflow_col)
    if not df.empty:
        all_data[period_key] = df
        print(f"  ✅ {period_name} 数据已保存")

if not all_data:
    print("\n❌ 所有周期数据下载失败")
    sys.exit(1)

# ========== 4. 合并数据 ==========
print("\n🔄 正在合并数据...")

# 获取所有股票代码（从第一个周期）
first_key = list(all_data.keys())[0]
merged_df = all_data[first_key][['code', 'date']].copy()

# 合并各周期的净流入数据
for period_key, df in all_data.items():
    col_name = f'net_inflow_{period_key}'
    merged_df = merged_df.merge(
        df[['code', col_name]],
        on='code',
        how='left'
    )

print(f"📊 合并后共 {len(merged_df)} 只股票")

# ========== 5. 写入数据库 ==========
print(f"\n💾 正在写入 {len(merged_df)} 条数据到数据库...")

inserted = 0
failed = 0

for _, row in merged_df.iterrows():
    try:
        cursor.execute("""
        MERGE daily_money_flow AS target
        USING (SELECT 
            %s AS code, %s AS date,
            %s AS net_inflow_instant,
            %s AS net_inflow_3d,
            %s AS net_inflow_5d,
            %s AS net_inflow_10d
        ) AS source
        ON target.code = source.code AND target.date = source.date
        WHEN MATCHED THEN
            UPDATE SET 
                net_inflow_instant = source.net_inflow_instant,
                net_inflow_3d = source.net_inflow_3d,
                net_inflow_5d = source.net_inflow_5d,
                net_inflow_10d = source.net_inflow_10d,
                update_time = GETDATE()
        WHEN NOT MATCHED THEN
            INSERT (code, date, net_inflow_instant, net_inflow_3d, net_inflow_5d, net_inflow_10d)
            VALUES (source.code, source.date, source.net_inflow_instant, 
                    source.net_inflow_3d, source.net_inflow_5d, source.net_inflow_10d);
        """, (
            row['code'], row['date'],
            row.get('net_inflow_instant'),
            row.get('net_inflow_3d'),
            row.get('net_inflow_5d'),
            row.get('net_inflow_10d')
        ))
        inserted += 1
    except Exception as e:
        failed += 1
        if failed <= 10:
            print(f"  ⚠️ 插入失败 {row['code']}: {e}")

conn.commit()
print(f"\n✅ 成功写入: {inserted} 条")
if failed > 0:
    print(f"⚠️ 插入失败: {failed} 条")

# ========== 6. 显示示例数据 ==========
print("\n📊 数据示例 (前10行):")
display_cols = ['code']
for period_key in ['instant', '3d', '5d', '10d']:
    col = f'net_inflow_{period_key}'
    if col in merged_df.columns:
        display_cols.append(col)
print(merged_df[display_cols].head(10))

# ========== 7. 统计信息 ==========
print("\n📊 统计信息:")
print(f"日期: {today}")
print(f"总股票数: {len(merged_df)}")
for period_key in ['instant', '3d', '5d', '10d']:
    col = f'net_inflow_{period_key}'
    if col in merged_df.columns:
        count = merged_df[col].notna().sum()
        print(f"  {period_key}期有数据: {count} 只")

# ========== 8. 关闭连接 ==========
cursor.close()
conn.close()
print("\n🎉 资金流数据更新完成!")
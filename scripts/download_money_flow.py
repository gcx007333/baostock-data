# scripts/download_money_flow.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
下载同花顺个股资金流数据并存入 SQL Server
支持: 即时、3日排行、5日排行、10日排行

合并版要点：
- 配置外置（src/config.ini）
- 自动建表
- 即时周期列名使用 "净额"（AKShare 实际列名）
- 代码前缀规则区分 6/9/5 -> sh，0/3/2/1 -> sz
- 合并前按 code 去重，防止行膨胀
- 事务内 DELETE 当天 + executemany 批量 INSERT（失败 rollback）
- NaN 统一转 None 再入库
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


# ========== 1. 创建目标表 ==========
def ensure_table(cursor):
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


# ========== 2. 周期定义：即时用 "净额"，其余用 "资金流入净额" ==========
PERIODS = [
    ('即时',    'instant', '净额'),
    ('3日排行', '3d',      '资金流入净额'),
    ('5日排行', '5d',      '资金流入净额'),
    ('10日排行','10d',     '资金流入净额'),
]


def parse_net_inflow(value):
    """
    解析资金流入净额，自动处理单位，统一返回万元
    """
    try:
        if pd.isna(value) or value is None or value == '' or value == '--' or value == '-':
            return np.nan

        value_str = str(value).strip()
        # 匹配形如：118.15万, -2.45亿, 5059.79万, 0.00
        match = re.match(r'([-+]?\d*\.?\d+)([万亿]?)', value_str)
        if not match:
            return np.nan

        num_str, unit = match.groups()
        num = float(num_str)

        if unit == '亿':
            result = num * 10000      # 1亿 = 10000万
        elif unit == '万':
            result = num              # 本来就是万
        else:
            result = num / 10000      # 无单位默认为元

        return round(result, 2)
    except Exception:
        return np.nan


def format_stock_code(code):
    """
    补齐6位并加交易所前缀（兼容纯数字或带前缀输入）
    6/9/5 -> sh，0/3/2/1 -> sz
    """
    try:
        code_str = str(code).strip().split('.')[-1].zfill(6)
        if code_str.startswith(('6', '9', '5')):
            return f"sh.{code_str}"
        elif code_str.startswith(('0', '3', '2', '1')):
            return f"sz.{code_str}"
        return code_str
    except Exception:
        return None


def download_period(period_name, period_key, net_inflow_col):
    """下载指定周期的资金流数据，返回 [code, date, net_inflow_{key}]"""
    print(f"\n📥 正在下载 {period_name} 资金流数据...")

    try:
        df = ak.stock_fund_flow_individual_ths(symbol=period_name)
        print(f"  ✅ 下载完成，共 {len(df)} 条记录")
        print(f"  数据列: {df.columns.tolist()}")

        # 校验/兜底列名
        if net_inflow_col not in df.columns:
            print(f"  ⚠️ 列 '{net_inflow_col}' 不存在，尝试查找备选列")
            possible_cols = ['资金流入净额', '资金净流入', '净额', '净流入']
            for col in possible_cols:
                if col in df.columns:
                    net_inflow_col = col
                    print(f"  使用列: {col}")
                    break
            else:
                print(f"  ❌ 无法找到资金流入列，跳过 {period_name}")
                return pd.DataFrame()

        # 重命名 + 解析
        df_clean = df.rename(columns={
            '股票代码': 'code',
            net_inflow_col: 'net_inflow_raw'
        })

        df_clean['code'] = df_clean['code'].apply(format_stock_code)
        col_out = f'net_inflow_{period_key}'
        df_clean[col_out] = df_clean['net_inflow_raw'].apply(parse_net_inflow)

        # 去重 + 去无效
        df_clean = df_clean.dropna(subset=['code', col_out])
        df_clean = df_clean.drop_duplicates(subset=['code'], keep='first')

        print(f"  📊 有效数据: {len(df_clean)} 条")
        return df_clean[['code', col_out]].copy()

    except Exception as e:
        print(f"  ❌ 下载失败: {e}")
        import traceback
        traceback.print_exc()
        return pd.DataFrame()


# ========== 3. 下载所有周期 ==========
print("\n" + "=" * 50)
print("开始下载个股资金流数据")
print("=" * 50)

all_data = {}
for period_name, period_key, net_inflow_col in PERIODS:
    df = download_period(period_name, period_key, net_inflow_col)
    if not df.empty:
        all_data[period_key] = df
        print(f"  ✅ {period_name} 数据已准备")

if not all_data:
    print("\n❌ 所有周期数据下载失败")
    sys.exit(1)

# ========== 4. 合并（各周期已按 code 去重，outer 保证不漏股票） ==========
print("\n🔄 正在合并数据...")

period_order = [k for _, k, _ in PERIODS]  # instant, 3d, 5d, 10d

merged_df = None
for period_key, df in all_data.items():
    merged_df = df if merged_df is None else merged_df.merge(df, on='code', how='outer')

# 再次按 code 去重（防御性）
before = len(merged_df)
merged_df = merged_df.drop_duplicates(subset=['code'], keep='first').reset_index(drop=True)
if len(merged_df) != before:
    print(f"⚠ 合并去重: {before} -> {len(merged_df)} 行")

today = datetime.now().date()
merged_df['date'] = today

# 补齐缺失列
for period_key in period_order:
    col = f'net_inflow_{period_key}'
    if col not in merged_df.columns:
        merged_df[col] = np.nan

print(f"📊 合并后共 {len(merged_df)} 只股票")

# ========== 5. 写入数据库 ==========
print(f"\n💾 正在写入 {len(merged_df)} 条数据到数据库...")

conn = pymssql.connect(
    server=server, user=username, password=password,
    database=database, charset='UTF-8'
)
cursor = conn.cursor()

inserted = 0
try:
    ensure_table(cursor)

    # 事务内：DELETE 当天旧数据 + 批量 INSERT
    cursor.execute("DELETE FROM daily_money_flow WHERE [date] = %s", (today,))

    sql = """
    INSERT INTO daily_money_flow
        (code, [date], net_inflow_instant, net_inflow_3d,
         net_inflow_5d, net_inflow_10d, update_time)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    """

    now = datetime.now()
    rows = []
    for _, row in merged_df.iterrows():
        def _v(col):
            v = row.get(col)
            return None if v is None or pd.isna(v) else float(v)

        rows.append((
            row['code'],
            today,
            _v('net_inflow_instant'),
            _v('net_inflow_3d'),
            _v('net_inflow_5d'),
            _v('net_inflow_10d'),
            now,
        ))

    cursor.executemany(sql, rows)
    conn.commit()
    inserted = len(rows)
    print(f"\n✅ 成功写入: {inserted} 条")

except Exception as e:
    conn.rollback()
    print(f"\n❌ 写入失败，已回滚: {e}")
    import traceback
    traceback.print_exc()
finally:
    cursor.close()
    conn.close()

# ========== 6. 示例数据 & 统计 ==========
print("\n📊 数据示例 (前10行, 单位:万元):")
display_cols = ['code'] + [f'net_inflow_{k}' for k in period_order if f'net_inflow_{k}' in merged_df.columns]
print(merged_df[display_cols].head(10).to_string(index=False))

print("\n📊 统计信息:")
print(f"日期: {today}")
print(f"总股票数: {len(merged_df)}")
for period_key in period_order:
    col = f'net_inflow_{period_key}'
    if col in merged_df.columns:
        print(f"  {period_key}期有数据: {merged_df[col].notna().sum()} 只")

print("\n🎉 资金流数据更新完成!")
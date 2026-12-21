"""
单独更新股票基本信息表
从Baostock获取最新股票列表，更新到数据库的stock_basic表
保留股票（type='1'）和指数（type='2'）
"""

import baostock as bs
import pandas as pd
import pymssql
import configparser
from datetime import datetime
import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.data.database import BaoStockDatabase
from src.utils.logger import logger

def update_stock_basic():
    """更新股票基本信息表，保留股票和指数"""
    
    # 初始化数据库连接
    db = BaoStockDatabase()
    
    # 登录Baostock
    lg = bs.login()
    if lg.error_code != '0':
        logger.error(f"Baostock登录失败: {lg.error_msg}")
        return False
    
    try:
        # 获取股票列表
        rs = bs.query_stock_basic()
        if rs.error_code != '0':
            logger.error(f"获取股票列表失败: {rs.error_msg}")
            return False
        logger.info(f"获取股票列表成功")
        # 转换为DataFrame
        stock_list = []
        while rs.next():
            stock_list.append(rs.get_row_data())
        
        stock_df = pd.DataFrame(stock_list, columns=rs.fields)
        logger.info(f"从Baostock获取到 {len(stock_df)} 条记录")
        
        # ===== 保留股票（type='1'）和指数（type='2'）=====
        # Baostock类型说明：
        # type=1: 股票
        # type=2: 指数
        # type=3: 可转债
        # type=4: 债券
        # type=5: 基金
        # type=6: 其他
        
        filtered_df = stock_df[stock_df['type'].isin(['1', '2'])].copy()
        logger.info(f"过滤后保留 {len(filtered_df)} 条记录（股票+指数）")
        
        # 如果没有数据，直接返回
        if len(filtered_df) == 0:
            logger.warning("没有获取到任何股票或指数数据")
            return False
        
        # 转换状态字段
        filtered_df['status'] = filtered_df['status'].apply(lambda x: 1 if x == '1' else 0)
        
        # 使用database.py中的方法保存
        success = db.save_stock_basic(filtered_df)
        
        if success:
            logger.info(f"✅ 股票基本信息表更新成功，共 {len(filtered_df)} 条记录（股票+指数）")
        else:
            logger.error("❌ 股票基本信息表更新失败")
        
        return success
        
    except Exception as e:
        logger.error(f"更新过程中出错: {str(e)}")
        return False
    
    finally:
        bs.logout()
        db.close()

def check_stock_types():
    """查看所有类型分布（调试用）"""
    db = BaoStockDatabase()
    cursor = db.conn.cursor()
    
    # 修复：给 COUNT(*) 起一个别名
    cursor.execute("""
    SELECT 
        [type], 
        COUNT(*) AS count 
    FROM stock_basic 
    GROUP BY [type] 
    ORDER BY [type]
    """)
    
    rows = cursor.fetchall()
    print("\n📊 当前数据库中的类型分布:")
    type_desc = {
        '1': '股票',
        '2': '指数',
        '3': '可转债',
        '4': '债券',
        '5': '基金',
        '6': '其他'
    }
    for row in rows:
        type_str = str(row['type'])  # 现在可以用列名访问了
        count = row['count']
        desc = type_desc.get(type_str, '未知')
        print(f"  类型 {type_str} ({desc}): {count} 条")
    db.close()

result = update_stock_basic()
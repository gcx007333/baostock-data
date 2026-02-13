# src/data/indicators.py
"""
指标计算模块
负责计算各种技术指标（如均线、MACD、RSI等）
"""

import pandas as pd
import numpy as np
from datetime import datetime
import sqlite3
from .database import BaoStockDatabase
from ..utils.logger import logger

class IndicatorsCalculator:
    """指标计算器"""
    
    def __init__(self, db_path=None):
        """初始化指标计算器"""
        self.db = BaoStockDatabase(db_path)
    
    def calculate_moving_averages(self, df, window_sizes=[5, 10, 30]):
        """
        计算移动平均线
        
        Args:
            df: 包含收盘价的DataFrame，需要按日期升序排序
            window_sizes: 均线窗口大小列表
        
        Returns:
            添加了均线列的DataFrame
        """
        if df.empty:
            return df
        
        # 确保数据按日期升序排序
        df = df.sort_values('date')
        
        # 计算各窗口的移动平均
        for window in window_sizes:
            column_name = f'ma{window}'
            df[column_name] = df['close'].rolling(window=window, min_periods=1).mean()
            
            # 对于前window-1个数据点，如果不足window个数据，设置为NaN
            df[column_name] = df[column_name].where(df.index >= window-1, np.nan)
        
        return df
    
    def update_stock_ma_indicators(self, code, frequency='d'):
        """
        更新单只股票的均线指标
        
        Args:
            code: 股票代码
            frequency: 频率 ('d', 'w', 'm')
        
        Returns:
            bool: 是否成功更新
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 获取该股票的所有数据，按日期升序排序
            query = f"""
            SELECT date, close FROM {table_name} 
            WHERE code = ? 
            ORDER BY date ASC
            """
            cursor = self.db.conn.execute(query, (code,))
            
            # 读取数据到DataFrame
            rows = cursor.fetchall()
            if not rows:
                logger.debug(f"股票{code}在{table_name}中无数据")
                return False
            
            df = pd.DataFrame(rows, columns=['date', 'close'])
            
            # 计算均线
            df = self.calculate_moving_averages(df)
            
            # 更新数据库
            update_query = f"""
            UPDATE {table_name} 
            SET ma5 = ?, ma10 = ?, ma30 = ?, update_time = ?
            WHERE code = ? AND date = ?
            """
            
            cursor = self.db.conn.cursor()
            updated_count = 0
            
            for _, row in df.iterrows():
                cursor.execute(update_query, (
                    row['ma5'], 
                    row['ma10'], 
                    row['ma30'], 
                    datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    code, 
                    row['date']
                ))
                updated_count += 1
            
            self.db.conn.commit()
            logger.debug(f"股票{code}的{frequency}均线指标更新完成，共更新{updated_count}条记录")
            return True
            
        except Exception as e:
            logger.error(f"更新股票{code}均线指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
    
    def update_all_stocks_ma_indicators(self, frequency='d', batch_size=100):
        """
        更新所有股票的均线指标
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            batch_size: 批量处理大小
        
        Returns:
            tuple: (成功数量, 失败数量)
        """
        try:
            # 获取所有股票代码
            stocks = self.db.get_all_stocks()
            if not stocks:
                logger.error("未获取到股票列表")
                return 0, 0
            
            total_stocks = len(stocks)
            logger.info(f"开始更新所有股票({total_stocks})的{frequency}均线指标")
            
            success_count = 0
            fail_count = 0
            
            # 分批处理，避免内存过大
            for i in range(0, total_stocks, batch_size):
                batch = stocks[i:i+batch_size]
                
                for code in batch:
                    try:
                        success = self.update_stock_ma_indicators(code, frequency)
                        if success:
                            success_count += 1
                        else:
                            fail_count += 1
                        
                        # 显示进度
                        if (success_count + fail_count) % 10 == 0:
                            logger.info(f"进度: {success_count + fail_count}/{total_stocks}, "
                                       f"成功: {success_count}, 失败: {fail_count}")
                    
                    except Exception as e:
                        fail_count += 1
                        logger.error(f"处理股票{code}失败: {str(e)}")
                        continue
            
            logger.info(f"均线指标更新完成。总计: {total_stocks}, "
                       f"成功: {success_count}, 失败: {fail_count}")
            return success_count, fail_count
            
        except Exception as e:
            logger.error(f"更新所有股票均线指标失败: {str(e)}")
            return 0, 0
    
    def update_ma_indicators_efficient(self, frequency='d'):
        """
        高效更新均线指标（使用批量处理和SQL优化）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
        
        Returns:
            bool: 是否成功
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 获取所有股票的代码和最新日期
            query = f"""
            SELECT DISTINCT code FROM {table_name} 
            ORDER BY code
            """
            cursor = self.db.conn.execute(query)
            stocks = [row['code'] for row in cursor.fetchall()]
            
            if not stocks:
                logger.warning(f"{table_name}表中无数据")
                return False
            
            logger.info(f"开始高效更新{len(stocks)}只股票的{frequency}均线指标")
            
            # 使用pandas的SQL读取功能，按股票分组处理
            for code in stocks:
                try:
                    # 使用pandas直接读取数据到DataFrame
                    query = f"""
                    SELECT date, close FROM {table_name} 
                    WHERE code = '{code}' 
                    ORDER BY date ASC
                    """
                    
                    df = pd.read_sql_query(query, self.db.conn)
                    
                    if len(df) < 5:  # 数据太少，跳过
                        continue
                    
                    # 计算均线
                    df = self.calculate_moving_averages(df)
                    
                    # 批量更新
                    if not df.empty:
                        # 创建临时表用于批量更新
                        temp_table_name = f"temp_ma_{code.replace('.', '_')}"
                        
                        # 删除临时表（如果存在）
                        self.db.conn.execute(f"DROP TABLE IF EXISTS {temp_table_name}")
                        
                        # 创建临时表
                        self.db.conn.execute(f"""
                        CREATE TEMP TABLE {temp_table_name} (
                            date TEXT,
                            ma5 REAL,
                            ma10 REAL,
                            ma30 REAL
                        )
                        """)
                        
                        # 插入数据到临时表
                        df_to_insert = df[['date', 'ma5', 'ma10', 'ma30']]
                        df_to_insert.to_sql(temp_table_name, self.db.conn, 
                                          if_exists='append', index=False)
                        
                        # 使用UPDATE FROM更新主表
                        update_query = f"""
                        UPDATE {table_name} 
                        SET ma5 = (
                            SELECT ma5 FROM {temp_table_name} 
                            WHERE {temp_table_name}.date = {table_name}.date
                        ),
                        ma10 = (
                            SELECT ma10 FROM {temp_table_name} 
                            WHERE {temp_table_name}.date = {table_name}.date
                        ),
                        ma30 = (
                            SELECT ma30 FROM {temp_table_name} 
                            WHERE {temp_table_name}.date = {table_name}.date
                        ),
                        update_time = '{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}'
                        WHERE code = '{code}' 
                        AND EXISTS (
                            SELECT 1 FROM {temp_table_name} 
                            WHERE {temp_table_name}.date = {table_name}.date
                        )
                        """
                        
                        self.db.conn.execute(update_query)
                        
                        # 删除临时表
                        self.db.conn.execute(f"DROP TABLE IF EXISTS {temp_table_name}")
                
                except Exception as e:
                    logger.error(f"处理股票{code}失败: {str(e)}")
                    continue
            
            self.db.conn.commit()
            logger.info(f"高效更新{frequency}均线指标完成")
            return True
            
        except Exception as e:
            logger.error(f"高效更新均线指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
    
    def incremental_update_ma_indicators(self, frequency='d'):
        """
        增量更新均线指标（只更新新数据）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
        
        Returns:
            bool: 是否成功
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 找出需要更新均线的股票（有数据但均线为NULL的股票）
            query = f"""
            SELECT DISTINCT code FROM {table_name} 
            WHERE (ma5 IS NULL OR ma10 IS NULL OR ma30 IS NULL)
            AND close IS NOT NULL
            ORDER BY code
            """
            cursor = self.db.conn.execute(query)
            stocks = [row['code'] for row in cursor.fetchall()]
            
            if not stocks:
                logger.info(f"所有股票的{frequency}均线指标已是最新")
                return True
            
            logger.info(f"开始增量更新{len(stocks)}只股票的{frequency}均线指标")
            
            success_count = 0
            fail_count = 0
            
            for code in stocks:
                try:
                    # 获取该股票的所有数据
                    query = f"""
                    SELECT date, close FROM {table_name} 
                    WHERE code = ? 
                    ORDER BY date ASC
                    """
                    cursor = self.db.conn.execute(query, (code,))
                    rows = cursor.fetchall()
                    
                    if not rows:
                        continue
                    
                    df = pd.DataFrame(rows, columns=['date', 'close'])
                    
                    # 计算均线
                    df = self.calculate_moving_averages(df)
                    
                    # 更新数据库
                    update_query = f"""
                    UPDATE {table_name} 
                    SET ma5 = ?, ma10 = ?, ma30 = ?, update_time = ?
                    WHERE code = ? AND date = ?
                    """
                    
                    cursor = self.db.conn.cursor()
                    for _, row in df.iterrows():
                        cursor.execute(update_query, (
                            row['ma5'], 
                            row['ma10'], 
                            row['ma30'], 
                            datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                            code, 
                            row['date']
                        ))
                    
                    success_count += 1
                    
                    # 每50只股票提交一次
                    if success_count % 50 == 0:
                        self.db.conn.commit()
                        logger.debug(f"已更新{success_count}只股票")
                
                except Exception as e:
                    fail_count += 1
                    logger.error(f"增量更新股票{code}失败: {str(e)}")
                    continue
            
            self.db.conn.commit()
            logger.info(f"增量更新完成。成功: {success_count}, 失败: {fail_count}")
            return success_count > 0
            
        except Exception as e:
            logger.error(f"增量更新均线指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
    
    def get_indicators_status(self, frequency='d'):
        """
        获取指标计算状态
        
        Args:
            frequency: 频率
        
        Returns:
            dict: 包含统计信息的字典
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 统计总记录数
            query_total = f"SELECT COUNT(*) as total FROM {table_name}"
            cursor = self.db.conn.execute(query_total)
            total_records = cursor.fetchone()['total']
            
            # 统计已计算均线的记录数
            query_with_ma = f"""
            SELECT COUNT(*) as with_ma FROM {table_name} 
            WHERE ma5 IS NOT NULL AND ma10 IS NOT NULL AND ma30 IS NOT NULL
            """
            cursor = self.db.conn.execute(query_with_ma)
            with_ma_records = cursor.fetchone()['with_ma']
            
            # 统计有数据但未计算均线的记录数
            query_without_ma = f"""
            SELECT COUNT(*) as without_ma FROM {table_name} 
            WHERE close IS NOT NULL 
            AND (ma5 IS NULL OR ma10 IS NULL OR ma30 IS NULL)
            """
            cursor = self.db.conn.execute(query_without_ma)
            without_ma_records = cursor.fetchone()['without_ma']
            
            # 统计涉及的股票数量
            query_stocks = f"SELECT COUNT(DISTINCT code) as stock_count FROM {table_name}"
            cursor = self.db.conn.execute(query_stocks)
            stock_count = cursor.fetchone()['stock_count']
            
            return {
                'frequency': frequency,
                'total_records': total_records,
                'with_ma_records': with_ma_records,
                'without_ma_records': without_ma_records,
                'stock_count': stock_count,
                'completion_rate': round(with_ma_records / total_records * 100, 2) if total_records > 0 else 0
            }
            
        except Exception as e:
            logger.error(f"获取指标状态失败: {str(e)}")
            return {}
    
    def close(self):
        """关闭数据库连接"""
        self.db.close()
    
    def __del__(self):
        """析构函数"""
        self.close()
# src/data/indicators.py
"""
指标计算模块
负责计算各种技术指标（如均线、MACD、RSI等）
"""

import pandas as pd
import numpy as np
from datetime import datetime
from tqdm import tqdm
from .database import BaoStockDatabase
from ..utils.logger import logger

# MACD参数常量
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
MACD_MULTIPLY_FACTOR = 2
class IndicatorsCalculator:
    """指标计算器"""
    
    def __init__(self, db_path=None):
        """初始化指标计算器"""
        self.db = BaoStockDatabase(db_path)
    
    def calculate_moving_averages(self, df, window_sizes=None):
        """
        计算移动平均线
        
        Args:
            df: 包含收盘价的DataFrame，需要按日期升序排序
            window_sizes: 均线窗口大小列表，默认为[5, 10, 25, 30, 50]
        
        Returns:
            添加了均线列的DataFrame
        """
        if df.empty:
            return df
        
        # 默认均线窗口
        if window_sizes is None:
            window_sizes = [5, 10, 25, 30, 50]
        
        # 确保数据按日期升序排序
        df = df.sort_values('date')
        
        # 计算各窗口的移动平均
        for window in window_sizes:
            column_name = f'ma{window}'
            df[column_name] = df['close'].rolling(window=window, min_periods=1).mean()
            
            # 对于前window-1个数据点，如果不足window个数据，设置为NaN
            df[column_name] = df[column_name].where(df.index >= window-1, np.nan)
        
        return df
    
    def update_stock_ma_indicators(self, code, frequency='d', window_sizes=None):
        """
        更新单只股票的均线指标
        
        Args:
            code: 股票代码
            frequency: 频率 ('d', 'w', 'm')
            window_sizes: 均线窗口大小列表，默认为None（使用默认值）
        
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
            
            # 检查是否有足够的数据计算均线
            min_required = min(window_sizes) if window_sizes else 5
            if len(df) < min_required:
                logger.debug(f"股票{code}数据不足，无法计算均线（需要至少{min_required}条，实际{len(df)}条）")
                return False
            
            # 计算均线
            df = self.calculate_moving_averages(df, window_sizes)
            
            # 构建更新查询的SET部分
            set_clause = ""
            params = []
            
            if window_sizes is None:
                window_sizes = [5, 10, 25, 30, 50]
            
            for window in window_sizes:
                col_name = f'ma{window}'
                set_clause += f"{col_name} = ?, "
                params.append(col_name)
            
            set_clause += "update_time = ?"
            
            # 更新数据库
            update_query = f"""
            UPDATE {table_name} 
            SET {set_clause}
            WHERE code = ? AND date = ?
            """
            
            cursor = self.db.conn.cursor()
            updated_count = 0
            
            for _, row in df.iterrows():
                values = []
                for window in window_sizes:
                    values.append(row[f'ma{window}'])
                values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                values.append(code)
                values.append(row['date'])
                
                cursor.execute(update_query, tuple(values))
                updated_count += 1
            
            self.db.conn.commit()
            logger.debug(f"股票{code}的{frequency}均线指标更新完成，共更新{updated_count}条记录")
            return True
            
        except Exception as e:
            logger.error(f"更新股票{code}均线指标失败: {str(e)}")
            self.db.conn.rollback()
            return False

    def update_all_stocks_ma_indicators(self, frequency='d', batch_size=100, window_sizes=None):
        """
        更新所有股票的均线指标
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            batch_size: 批量处理大小
            window_sizes: 均线窗口大小列表
        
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
                        success = self.update_stock_ma_indicators(code, frequency, window_sizes)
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
    
    def update_ma_indicators_efficient(self, frequency='d', window_sizes=None):
        """
        高效更新均线指标（使用批量处理和SQL优化）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            window_sizes: 均线窗口大小列表，默认为[5, 10, 25, 30, 50]
        
        Returns:
            bool: 是否成功
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 默认均线窗口
            if window_sizes is None:
                window_sizes = [5, 10, 25, 30, 50]
            
            # 获取所有股票的代码
            query = f"""
            SELECT DISTINCT code FROM {table_name} 
            ORDER BY code
            """
            cursor = self.db.conn.execute(query)
            stocks = [row['code'] for row in cursor.fetchall()]
            
            if not stocks:
                logger.warning(f"{table_name}表中无数据")
                return False
            
            logger.info(f"开始高效更新{len(stocks)}只股票的{frequency}均线指标，窗口: {window_sizes}")
            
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
                    
                    # 检查是否有足够的数据计算均线
                    min_required = min(window_sizes)
                    if len(df) < min_required:
                        logger.debug(f"股票{code}数据不足，需要至少{min_required}条，实际{len(df)}条")
                        continue
                    
                    # 计算均线
                    df = self.calculate_moving_averages(df, window_sizes)
                    
                    # 批量更新
                    if not df.empty:
                        # 创建临时表用于批量更新
                        temp_table_name = f"temp_ma_{code.replace('.', '_')}"
                        
                        # 删除临时表（如果存在）
                        self.db.conn.execute(f"DROP TABLE IF EXISTS {temp_table_name}")
                        
                        # 构建临时表的列定义
                        columns_def = "date TEXT"
                        columns_list = ['date']
                        for window in window_sizes:
                            columns_def += f", ma{window} REAL"
                            columns_list.append(f'ma{window}')
                        
                        # 创建临时表
                        self.db.conn.execute(f"""
                        CREATE TEMP TABLE {temp_table_name} (
                            {columns_def}
                        )
                        """)
                        
                        # 插入数据到临时表
                        df_to_insert = df[columns_list]
                        df_to_insert.to_sql(temp_table_name, self.db.conn, 
                                        if_exists='append', index=False)
                        
                        # 构建UPDATE语句的SET部分
                        set_clause = ""
                        for window in window_sizes:
                            set_clause += f"ma{window} = (SELECT ma{window} FROM {temp_table_name} WHERE {temp_table_name}.date = {table_name}.date), "
                        
                        set_clause += f"update_time = '{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}'"
                        
                        # 使用UPDATE FROM更新主表
                        update_query = f"""
                        UPDATE {table_name} 
                        SET {set_clause}
                        WHERE code = '{code}' 
                        AND EXISTS (
                            SELECT 1 FROM {temp_table_name} 
                            WHERE {temp_table_name}.date = {table_name}.date
                        )
                        """
                        
                        self.db.conn.execute(update_query)
                        
                        # 删除临时表
                        self.db.conn.execute(f"DROP TABLE IF EXISTS {temp_table_name}")
                        
                        logger.debug(f"股票{code}高效更新完成")
                    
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
    
    def incremental_update_ma_indicators(self, frequency='d', window_sizes=None):
        """
        增量更新均线指标（只更新新数据）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            window_sizes: 均线窗口大小列表
        
        Returns:
            bool: 是否成功
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 默认均线窗口
            if window_sizes is None:
                window_sizes = [5, 10, 25, 30, 50]
            
            # 找出需要更新均线的股票（有数据但均线为NULL的股票）
            # 构建检查条件：检查所有均线字段
            check_conditions = []
            for window in window_sizes:
                check_conditions.append(f"ma{window} IS NULL")
            
            where_clause = " OR ".join(check_conditions)
            
            query = f"""
            SELECT DISTINCT code FROM {table_name} 
            WHERE ({where_clause})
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
                    
                    # 检查是否有足够的数据
                    min_required = min(window_sizes)
                    if len(df) < min_required:
                        continue
                    
                    # 计算均线
                    df = self.calculate_moving_averages(df, window_sizes)
                    
                    # 构建更新查询的SET部分
                    set_clause = ""
                    for window in window_sizes:
                        set_clause += f"ma{window} = ?, "
                    set_clause += "update_time = ?"
                    
                    update_query = f"""
                    UPDATE {table_name} 
                    SET {set_clause}
                    WHERE code = ? AND date = ?
                    """
                    
                    cursor = self.db.conn.cursor()
                    for _, row in df.iterrows():
                        values = []
                        for window in window_sizes:
                            values.append(row[f'ma{window}'])
                        values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                        values.append(code)
                        values.append(row['date'])
                        cursor.execute(update_query, tuple(values))
                    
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
    
    def get_indicators_status(self, frequency='d', window_sizes=None):
        """
        获取指标计算状态
        
        Args:
            frequency: 频率
            window_sizes: 均线窗口大小列表
        
        Returns:
            dict: 包含统计信息的字典
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 默认均线窗口
            if window_sizes is None:
                window_sizes = [5, 10, 25, 30, 50]
            
            # 统计总记录数
            query_total = f"SELECT COUNT(*) as total FROM {table_name}"
            cursor = self.db.conn.execute(query_total)
            total_records = cursor.fetchone()['total']
            
            # 构建检查条件
            check_conditions = []
            for window in window_sizes:
                check_conditions.append(f"ma{window} IS NOT NULL")
            
            where_clause = " AND ".join(check_conditions)
            
            # 统计已计算均线的记录数（所有均线都不为空）
            query_with_ma = f"""
            SELECT COUNT(*) as with_ma FROM {table_name} 
            WHERE {where_clause}
            """
            cursor = self.db.conn.execute(query_with_ma)
            with_ma_records = cursor.fetchone()['with_ma']
            
            # 统计有数据但未计算均线的记录数
            where_clause_not = " OR ".join([f"ma{window} IS NULL" for window in window_sizes])
            
            query_without_ma = f"""
            SELECT COUNT(*) as without_ma FROM {table_name} 
            WHERE close IS NOT NULL 
            AND ({where_clause_not})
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
        
    def calculate_macd(self, df, price_col='close'):
        """
        计算MACD指标
        
        Args:
            df: 包含收盘价的DataFrame，需要按日期升序排序
            price_col: 价格列名，默认为'close'
        
        Returns:
            添加了dif, dea, macd列的DataFrame
        """
        if df.empty:
            return df
        
        # 确保数据按日期升序排序
        df = df.sort_values('date')
        
        # 计算EMA
        ema_fast = df[price_col].ewm(span=MACD_FAST, adjust=False).mean()
        ema_slow = df[price_col].ewm(span=MACD_SLOW, adjust=False).mean()
        
        # DIF = 快线EMA - 慢线EMA
        df['dif'] = ema_fast - ema_slow
        
        # DEA = DIF的EMA
        df['dea'] = df['dif'].ewm(span=MACD_SIGNAL, adjust=False).mean()
        
        # MACD柱 = (DIF - DEA) * 2
        df['macd'] = (df['dif'] - df['dea']) * MACD_MULTIPLY_FACTOR
        
        return df
    
    def update_stock_macd(self, code, frequency, start_date=None):
        """
        更新单只股票的MACD指标
        
        Args:
            code: 股票代码
            frequency: 频率 ('d', 'w', 'm')
            start_date: 起始日期（字符串格式，如'2026-02-01'），只更新该日期及之后的数据；None则更新全部
        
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
            
            rows = cursor.fetchall()
            if not rows:
                logger.debug(f"股票{code}在{table_name}中无数据")
                return False
            
            df = pd.DataFrame(rows, columns=['date', 'close'])
            
            # 检查是否有足够的数据计算MACD（至少需要slow周期）
            if len(df) < MACD_SLOW:
                logger.debug(f"股票{code}数据不足，无法计算MACD（需要至少{MACD_SLOW}条，实际{len(df)}条）")
                return False
            
            # 计算MACD
            df = self.calculate_macd(df)
            
            # 根据start_date过滤需要更新的行
            if start_date is not None:
                df = df[df['date'] >= start_date]
            
            if df.empty:
                logger.debug(f"股票{code}在起始日期{start_date}后无数据需要更新")
                return False
            
            # 更新数据库
            update_query = f"""
            UPDATE {table_name} 
            SET dif = ?, dea = ?, macd = ?, update_time = ?
            WHERE code = ? AND date = ?
            """
            
            cursor = self.db.conn.cursor()
            updated_count = 0
            
            for _, row in df.iterrows():
                cursor.execute(update_query, (
                    row['dif'], 
                    row['dea'], 
                    row['macd'], 
                    datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    code, 
                    row['date']
                ))
                updated_count += 1
            
            self.db.conn.commit()
            logger.debug(f"股票{code}的{frequency}MACD指标更新完成，共更新{updated_count}条记录")
            return True
            
        except Exception as e:
            logger.error(f"更新股票{code}MACD指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
    
    def update_all_stocks_macd(self, frequency='d', batch_size=100, start_date=None):
        """
        更新所有股票的MACD指标
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            batch_size: 批量处理大小
            start_date: 起始日期，只更新该日期及之后的数据
        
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
            logger.info(f"开始更新所有股票({total_stocks})的{frequency}MACD指标")
            
            success_count = 0
            fail_count = 0
            
            # 分批处理，避免内存过大
            with tqdm(total=total_stocks, desc=f"MACD {frequency}更新") as pbar:
                for i in range(0, total_stocks, batch_size):
                    batch = stocks[i:i+batch_size]
                    
                    for code in batch:
                        try:
                            success = self.update_stock_macd(code, frequency, start_date)
                            if success:
                                success_count += 1
                            else:
                                fail_count += 1
                            
                            # 更新进度条
                            pbar.update(1)
                            pbar.set_postfix({"成功": success_count, "失败": fail_count})
                        
                        except Exception as e:
                            fail_count += 1
                            logger.error(f"处理股票{code}失败: {str(e)}")
                            pbar.update(1)
                            continue
            
            logger.info(f"MACD指标更新完成。总计: {total_stocks}, "
                       f"成功: {success_count}, 失败: {fail_count}")
            return success_count, fail_count
            
        except Exception as e:
            logger.error(f"更新所有股票MACD指标失败: {str(e)}")
            return 0, 0
    
    def get_macd_status(self, frequency='d'):
        """
        获取MACD指标计算状态
        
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
            
            # 统计已计算MACD的记录数（三个字段都不为空）
            query_with_macd = f"""
            SELECT COUNT(*) as with_macd FROM {table_name} 
            WHERE dif IS NOT NULL AND dea IS NOT NULL AND macd IS NOT NULL
            """
            cursor = self.db.conn.execute(query_with_macd)
            with_macd_records = cursor.fetchone()['with_macd']
            
            # 统计有数据但未计算MACD的记录数
            query_without_macd = f"""
            SELECT COUNT(*) as without_macd FROM {table_name} 
            WHERE close IS NOT NULL 
            AND (dif IS NULL OR dea IS NULL OR macd IS NULL)
            """
            cursor = self.db.conn.execute(query_without_macd)
            without_macd_records = cursor.fetchone()['without_macd']
            
            return {
                'frequency': frequency,
                'total_records': total_records,
                'with_macd_records': with_macd_records,
                'without_macd_records': without_macd_records,
                'completion_rate': round(with_macd_records / total_records * 100, 2) if total_records > 0 else 0
            }
            
        except Exception as e:
            logger.error(f"获取MACD状态失败: {str(e)}")
            return {}
    
    def close(self):
        """关闭数据库连接"""
        self.db.close()
    
    def __del__(self):
        """析构函数"""
        self.close()
# src/data/database.py
import sqlite3
import pandas as pd
from datetime import datetime, timedelta
import os
import configparser
from ..utils.logger import logger

class BaoStockDatabase:
    """Baostock数据库管理类"""
    
    def __init__(self, db_path=None):
        """初始化数据库连接"""
        if db_path is None:
            config = configparser.ConfigParser()
            config.read('config.ini')
            db_path = config.get('database', 'path', fallback='data/database/BaoStockData.db')
        
        # 创建数据库目录
        db_dir = os.path.dirname(db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir)
        
        self.db_path = db_path
        self.conn = None
        self.connect()
        self.create_tables()
    
    def connect(self):
        """连接到数据库"""
        try:
            self.conn = sqlite3.connect(self.db_path)
            self.conn.row_factory = sqlite3.Row
            logger.info(f"数据库连接成功: {self.db_path}")
        except Exception as e:
            logger.error(f"数据库连接失败: {str(e)}")
            raise
    
    def create_tables(self):
        """创建数据表"""
        try:
            cursor = self.conn.cursor()
            
            # 股票基本信息表
            cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_basic (
                code TEXT PRIMARY KEY,
                code_name TEXT,
                ipo_date TEXT,
                out_date TEXT,
                type INTEGER,
                status INTEGER,
                update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            ''')
            
            # K线数据表 - 日线表（添加均线字段）
            cursor.execute('''
            CREATE TABLE IF NOT EXISTS kline_daily (
                date TEXT,
                code TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                preclose REAL,
                volume INTEGER,
                amount REAL,
                adjustflag INTEGER,
                turn REAL,
                tradestatus INTEGER,
                pctChg REAL,
                isST INTEGER,
                ma5 REAL,
                ma10 REAL,
                ma30 REAL,
                update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, code)
            )
            ''')
            
            # 周线表（添加均线字段）
            cursor.execute('''
            CREATE TABLE IF NOT EXISTS kline_weekly (
                date TEXT,
                code TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume INTEGER,
                amount REAL,
                adjustflag INTEGER,
                turn REAL,
                pctChg REAL,
                ma5 REAL,
                ma10 REAL,
                ma30 REAL,
                update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, code)
            )
            ''')
            
            # 月线表（添加均线字段）
            cursor.execute('''
            CREATE TABLE IF NOT EXISTS kline_monthly (
                date TEXT,
                code TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume INTEGER,
                amount REAL,
                adjustflag INTEGER,
                turn REAL,
                pctChg REAL,
                ma5 REAL,
                ma10 REAL,
                ma30 REAL,
                update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, code)
            )
            ''')
            
            # 分钟线表（包含5、15、30、60分钟）
            cursor.execute('''
            CREATE TABLE IF NOT EXISTS kline_minute (
                date TEXT,
                time TEXT,
                code TEXT,
                frequency TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume INTEGER,
                amount REAL,
                adjustflag INTEGER,
                update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (date, time, code, frequency)
            )
            ''')
            
            self.conn.commit()
            logger.info("数据表创建成功")
            
            # 检查并添加缺失的均线字段
            self._add_missing_ma_columns()
            
        except Exception as e:
            logger.error(f"创建数据表失败: {str(e)}")
            raise

    def _add_missing_ma_columns(self):
        """检查并添加缺失的均线字段和RSI字段"""
        try:
            cursor = self.conn.cursor()
            
            # 检查日线表
            cursor.execute("PRAGMA table_info(kline_daily)")
            daily_columns = [col[1] for col in cursor.fetchall()]
            
            # 日线均线字段（5,10,20,30,60）
            for ma in [5, 10, 20, 30, 60]:
                col_name = f'ma{ma}'
                if col_name not in daily_columns:
                    cursor.execute(f"ALTER TABLE kline_daily ADD COLUMN {col_name} REAL")
                    logger.info(f"日线表添加{col_name}字段")
            
            # MACD字段
            for col in ['dif', 'dea', 'macd']:
                if col not in daily_columns:
                    cursor.execute(f"ALTER TABLE kline_daily ADD COLUMN {col} REAL")
                    logger.info(f"日线表添加{col}字段")
            
            # RSI字段（6,12,24）
            for rsi_period in [6, 12, 24]:
                col_name = f'rsi{rsi_period}'
                if col_name not in daily_columns:
                    cursor.execute(f"ALTER TABLE kline_daily ADD COLUMN {col_name} REAL")
                    logger.info(f"日线表添加{col_name}字段")
            
            # 检查周线表
            cursor.execute("PRAGMA table_info(kline_weekly)")
            weekly_columns = [col[1] for col in cursor.fetchall()]
            
            # 周线均线字段（5,10,20,30,60）
            for ma in [5, 10, 20, 30, 60]:
                col_name = f'ma{ma}'
                if col_name not in weekly_columns:
                    cursor.execute(f"ALTER TABLE kline_weekly ADD COLUMN {col_name} REAL")
                    logger.info(f"周线表添加{col_name}字段")
            
            # 周线MACD字段
            for col in ['dif', 'dea', 'macd', 'is_temporary']:
                if col not in weekly_columns:
                    cursor.execute(f"ALTER TABLE kline_weekly ADD COLUMN {col} REAL")
                    logger.info(f"周线表添加{col}字段")
            
            # 周线RSI字段
            for rsi_period in [6, 12, 24]:
                col_name = f'rsi{rsi_period}'
                if col_name not in weekly_columns:
                    cursor.execute(f"ALTER TABLE kline_weekly ADD COLUMN {col_name} REAL")
                    logger.info(f"周线表添加{col_name}字段")
            
            # 检查月线表
            cursor.execute("PRAGMA table_info(kline_monthly)")
            monthly_columns = [col[1] for col in cursor.fetchall()]
            
            # 月线均线字段（5,10,20,30,60）
            for ma in [5, 10, 20, 30, 60]:
                col_name = f'ma{ma}'
                if col_name not in monthly_columns:
                    cursor.execute(f"ALTER TABLE kline_monthly ADD COLUMN {col_name} REAL")
                    logger.info(f"月线表添加{col_name}字段")
            
            # 月线MACD字段
            for col in ['dif', 'dea', 'macd', 'is_temporary']:
                if col not in monthly_columns:
                    cursor.execute(f"ALTER TABLE kline_monthly ADD COLUMN {col} REAL")
                    logger.info(f"月线表添加{col}字段")
            
            # 月线RSI字段
            for rsi_period in [6, 12, 24]:
                col_name = f'rsi{rsi_period}'
                if col_name not in monthly_columns:
                    cursor.execute(f"ALTER TABLE kline_monthly ADD COLUMN {col_name} REAL")
                    logger.info(f"月线表添加{col_name}字段")
            
            self.conn.commit()
            logger.info("RSI字段添加完成")
            
        except Exception as e:
            logger.error(f"添加字段失败: {str(e)}")

    def get_table_name(self, frequency):
        """根据频率获取表名"""
        table_map = {
            'd': 'kline_daily',
            'w': 'kline_weekly',
            'm': 'kline_monthly',
            '5': 'kline_minute',
            '15': 'kline_minute',
            '30': 'kline_minute',
            '60': 'kline_minute'
        }
        return table_map.get(frequency, 'kline_daily')
    
    def save_kline_data(self, df, code, frequency):
        """保存K线数据"""
        try:
            table_name = self.get_table_name(frequency)
            
            # 确保数据中有code列
            if 'code' not in df.columns:
                df['code'] = code
            
            df['update_time'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            
            # 保存数据
            if frequency in ['5', '15', '30', '60']:
                df['frequency'] = frequency
                columns = ['date', 'time', 'code', 'frequency', 'open', 'high', 'low', 'close', 
                        'volume', 'amount', 'adjustflag', 'update_time']
                df = df.reindex(columns=columns)
            elif frequency == 'd':
                columns = ['date', 'code', 'open', 'high', 'low', 'close', 'preclose', 
                        'volume', 'amount', 'adjustflag', 'turn', 'tradestatus', 
                        'pctChg', 'isST', 'ma5', 'ma10', 'ma30', 'update_time']
                df = df.reindex(columns=columns)
            else:  # w, m
                # 检查是否有is_temporary列
                has_is_temporary = 'is_temporary' in df.columns
                
                columns = ['date', 'code', 'open', 'high', 'low', 'close', 'volume', 
                        'amount', 'adjustflag', 'turn', 'pctChg', 'ma5', 'ma10', 'ma30', 'update_time']
                
                # 添加is_temporary列
                if has_is_temporary:
                    columns.append('is_temporary')
                else:
                    # 如果没有is_temporary列，添加默认值0
                    df['is_temporary'] = 0
                    columns.append('is_temporary')
                
                df = df.reindex(columns=columns)
            
            # 对于周K线和月K线，需要特殊处理周期覆盖
            if frequency in ['w', 'm']:
                success = self._save_with_cycle_overwrite(df, table_name, frequency)
            else:
                # 原有逻辑
                placeholders = ','.join(['?'] * len(df.columns))
                columns_str = ','.join(df.columns)
                
                cursor = self.conn.cursor()
                for _, row in df.iterrows():
                    cursor.execute(f'''
                    INSERT OR REPLACE INTO {table_name} ({columns_str})
                    VALUES ({placeholders})
                    ''', tuple(row))
                
                self.conn.commit()
                success = True
            
            if success:
                logger.info(f"保存{code}的{frequency}频率数据成功，共{len(df)}条记录")
            
            return success
            
        except Exception as e:
            logger.error(f"保存数据失败: {str(e)}")
            self.conn.rollback()
            return False
        
    def _save_with_cycle_overwrite(self, df, table_name, frequency):
        """
        使用周期覆盖策略保存周K线或月K线数据
        
        Args:
            df: 要保存的数据
            table_name: 表名
            frequency: 频率
        
        Returns:
            bool: 是否成功
        """
        try:
            cursor = self.conn.cursor()
            
            for _, row in df.iterrows():
                date = row['date']
                code = row['code']
                is_temporary = row.get('is_temporary', 0)
                
                # 检查数据库中是否已有同一日期的数据
                check_query = f"""
                SELECT is_temporary FROM {table_name}
                WHERE code = ? AND date = ?
                """
                cursor.execute(check_query, (code, date))
                existing_record = cursor.fetchone()
                
                if existing_record:
                    existing_is_temporary = existing_record['is_temporary']
                    
                    # 如果数据库中已有完整数据，且新数据是临时的，则跳过（不覆盖完整数据）
                    if existing_is_temporary == 0 and is_temporary == 1:
                        logger.debug(f"跳过临时数据，已存在完整数据: {code} {date}")
                        continue
                    
                    # 如果数据库中已有临时数据，且新数据是完整的，则删除旧记录，插入新记录
                    if existing_is_temporary == 1 and is_temporary == 0:
                        delete_query = f"""
                        DELETE FROM {table_name}
                        WHERE code = ? AND date = ?
                        """
                        cursor.execute(delete_query, (code, date))
                        logger.debug(f"删除临时数据，替换为完整数据: {code} {date}")
                
                # 插入或替换记录
                columns = [col for col in row.index if col != 'is_temporary']
                values = [row[col] for col in columns]
                placeholders = ','.join(['?'] * len(values))
                columns_str = ','.join(columns)
                
                if 'is_temporary' in row:
                    insert_query = f"""
                    INSERT OR REPLACE INTO {table_name} ({columns_str}, is_temporary)
                    VALUES ({placeholders}, ?)
                    """
                    cursor.execute(insert_query, values + [is_temporary])
                else:
                    insert_query = f"""
                    INSERT OR REPLACE INTO {table_name} ({columns_str})
                    VALUES ({placeholders})
                    """
                    cursor.execute(insert_query, values)
            
            self.conn.commit()
            return True
            
        except Exception as e:
            logger.error(f"周期覆盖保存失败: {str(e)}")
            self.conn.rollback()
            return False
    
    def get_latest_date(self, code, frequency):
        """获取某只股票在某个频率下的最新日期"""
        try:
            table_name = self.get_table_name(frequency)
            
            if frequency in ['5', '15', '30', '60']:
                query = f'''
                SELECT date, time FROM {table_name} 
                WHERE code = ? AND frequency = ?
                ORDER BY date DESC, time DESC 
                LIMIT 1
                '''
                cursor = self.conn.execute(query, (code, frequency))
            else:
                query = f'''
                SELECT date FROM {table_name} 
                WHERE code = ? 
                ORDER BY date DESC 
                LIMIT 1
                '''
                cursor = self.conn.execute(query, (code,))
            
            result = cursor.fetchone()
            if result:
                if frequency in ['5', '15', '30', '60']:
                    return result['date'], result['time']
                else:
                    return result['date'], None
            return None, None
            
        except Exception as e:
            logger.error(f"获取最新日期失败: {str(e)}")
            return None, None
    
    def save_stock_basic(self, df):
        """保存股票基本信息"""
        try:
            df['update_time'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            columns = ['code', 'code_name', 'ipo_date', 'out_date', 'type', 'status', 'update_time']
            df = df.reindex(columns=columns)
            
            placeholders = ','.join(['?'] * len(df.columns))
            columns_str = ','.join(df.columns)
            
            cursor = self.conn.cursor()
            for _, row in df.iterrows():
                cursor.execute(f'''
                INSERT OR REPLACE INTO stock_basic ({columns_str})
                VALUES ({placeholders})
                ''', tuple(row))
            
            self.conn.commit()
            logger.info(f"保存股票基本信息成功，共{len(df)}条记录")
            return True
            
        except Exception as e:
            logger.error(f"保存股票基本信息失败: {str(e)}")
            self.conn.rollback()
            return False
    
    def get_all_stocks(self):
        """获取所有股票代码"""
        try:
            cursor = self.conn.execute('SELECT code FROM stock_basic WHERE status = 1')
            stocks = [row['code'] for row in cursor.fetchall()]
            logger.info(f"获取到 {len(stocks)} 只股票")
            return stocks
        except Exception as e:
            logger.error(f"获取股票列表失败: {str(e)}")
            return []
    
    def close(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")
    
    def __del__(self):
        """析构函数，确保连接关闭"""
        self.close()
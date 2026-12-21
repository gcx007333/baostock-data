# src/data/database.py
import numpy as np
import pymssql
import pandas as pd
from datetime import datetime, time
import os
import configparser
import random
from ..utils.logger import logger
from sqlalchemy import create_engine

class BaoStockDatabase:
    """Baostock数据库管理类 - SQL Server版本"""
    
    def __init__(self, server=None, database=None, username=None, password=None):
        """初始化数据库连接"""
        self.engine = None      # 先占位
        self.conn = None        # 原有 pymssql 连接占位

        if server is None:
            config = configparser.ConfigParser()
            
            # 获取当前文件所在目录 (src/data/)
            current_dir = os.path.dirname(os.path.abspath(__file__))
            # src 目录 (上一级)
            src_dir = os.path.dirname(current_dir)
            # 配置文件在 src 目录下
            config_path = os.path.join(src_dir, 'config.ini')
            
            # 尝试读取配置文件
            if os.path.exists(config_path):
                try:
                    config.read(config_path, encoding='utf-8')
                    logger.info(f"读取配置文件: {config_path}")
                    
                    # 检测是否在 WSL 中
                    in_wsl = False
                    try:
                        with open('/proc/version', 'r') as f:
                            if 'microsoft' in f.read().lower():
                                in_wsl = True
                    except:
                        pass
                    
                    if in_wsl:
                        # 尝试自动获取 Windows IP
                        windows_ip = self._get_windows_host_ip()
                        if windows_ip:
                            server = windows_ip
                            logger.info(f"自动检测到 Windows IP: {server}")
                        else:
                            server = config.get('sqlserver', 'server', fallback='localhost')
                    else:
                        server = config.get('sqlserver', 'server', fallback='localhost')
                    
                    database = config.get('sqlserver', 'database', fallback='BaoStockData')
                    username = config.get('sqlserver', 'username', fallback='sa')
                    password = config.get('sqlserver', 'password', fallback=None)
                    
                except Exception as e:
                    logger.error(f"读取配置文件失败: {str(e)}")
                    # 使用默认值
                    server = server or 'localhost'
                    database = database or 'BaoStockData'
                    username = username or 'sa'
                    password = password or None
            else:
                logger.warning(f"配置文件不存在: {config_path}")
                # 使用传入的参数或默认值
                server = server or 'localhost'
                database = database or 'BaoStockData'
                username = username or 'sa'
                password = password or None
        
        self.server = server
        self.database = database
        self.username = username
        self.password = password
        self.conn = None
        self.engine = create_engine(
            f"mssql+pymssql://{self.username}:{self.password}@{self.server}/{self.database}",
            connect_args={'autocommit': False},   # 手动控制事务，避免自动提交
            pool_size=5,                          # 连接池大小，避免过多连接
            max_overflow=10
        )
        logger.info(f"SQLAlchemy 引擎创建成功，连接 {self.server}.{self.database}")
        logger.info(f"数据库配置: server={self.server}, database={self.database}, username={self.username}")
        self.connect()
    
    def _get_windows_host_ip(self):
        """自动获取 Windows 主机在 WSL 中的 IP 地址"""
        try:
            import subprocess
            result = subprocess.run(['ip', 'route', 'show', 'default'], 
                                   capture_output=True, text=True)
            # 输出类似: default via 172.21.xxx.1 dev eth0
            parts = result.stdout.split()
            if 'via' in parts:
                idx = parts.index('via')
                return parts[idx + 1]
        except:
            pass
        return None
    
    def connect(self):
        """连接到SQL Server数据库"""
        try:
            # 检测是否在 WSL 环境中
            in_wsl = False
            try:
                with open('/proc/version', 'r') as f:
                    if 'microsoft' in f.read().lower():
                        in_wsl = True
                        logger.info("检测到 WSL 环境")
            except:
                pass
            
            # 如果在 WSL 中且 server 是 localhost，给出提示
            if in_wsl and self.server == 'localhost':
                logger.warning("在 WSL 中使用 'localhost' 连接 Windows SQL Server 可能失败")
                logger.warning("建议在 config.ini 中设置 server 为 Windows 主机的实际 IP 地址")
            
            self.conn = pymssql.connect(
                server=self.server,
                user=self.username,
                password=self.password,
                database=self.database,
                as_dict=True,
                charset='UTF-8',
                timeout=30,
                login_timeout=30,
                port=1433
            )
            logger.info(f"数据库连接成功: {self.server}.{self.database} (用户: {self.username})")
        except Exception as e:
            logger.error(f"数据库连接失败: {str(e)}")
            raise
    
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
        """使用批量插入 + MERGE 高效保存K线数据（纯 pymssql 版本）"""
        try:
            table_name = self.get_table_name(frequency)
            if 'code' not in df.columns:
                df['code'] = code
            df['update_time'] = datetime.now()

            # 1. 处理 NaN 和无穷值
            df = df.replace([np.nan, pd.NA, float('inf'), float('-inf')], None)
            for col in df.columns:
                if col not in ['date', 'time', 'code', 'frequency', 'update_time']:
                    if df[col].dtype == 'object':
                        df[col] = df[col].apply(lambda x: None if pd.isna(x) else float(x) if x else None)
                    else:
                        df[col] = pd.to_numeric(df[col], errors='coerce').astype(object).where(pd.notna(df[col]), None)

            # 2. 构建列列表（与您原代码完全一致）
            if frequency in ('5', '15', '30', '60'):
                df['frequency'] = frequency
                columns = ['date', 'time', 'code', 'frequency', 'open', 'high', 'low', 'close',
                        'volume', 'amount', 'adjustflag', 'update_time']
                df = df.reindex(columns=columns)
            elif frequency == 'd':
                columns = ['date', 'code', 'open', 'high', 'low', 'close', 'preclose',
                        'volume', 'amount', 'adjustflag', 'turn', 'tradestatus',
                        'pctChg', 'isST', 'peTTM', 'pbMRQ', 'psTTM', 'pcfNcfTTM', 'update_time']
                df = df.reindex(columns=columns)
            else:  # w, m
                has_is_temporary = 'is_temporary' in df.columns
                columns = ['date', 'code', 'open', 'high', 'low', 'close', 'volume',
                        'amount', 'adjustflag', 'turn', 'pctChg', 'update_time']
                if has_is_temporary:
                    columns.append('is_temporary')
                else:
                    df['is_temporary'] = 0
                    columns.append('is_temporary')
                df = df.reindex(columns=columns)

            # 3. 生成唯一临时表名（防止多进程冲突）
            safe_code = code.replace('.', '_')   # 将点替换为下划线
            suffix = f"{os.getpid()}_{int(datetime.now().timestamp()*1000)}_{random.randint(0, 9999)}"
            tmp_table = f"##tmp_{table_name}_{safe_code}_{suffix}"

            cursor = self.conn.cursor()

            # 4. 创建临时表（结构与正式表一致，但为了快速，直接 SELECT * INTO）
            create_sql = f"SELECT TOP 0 * INTO {tmp_table} FROM {table_name}"
            cursor.execute(create_sql)
            self.conn.commit()

            # 5. 将 DataFrame 数据批量插入临时表
            #    注意：pymssql 的 executemany 需要传入 list of tuples
            def clean_value(val):
                """将任何可能引起 SQL 错误的值转换为 None 或纯 Python 类型"""
                if isinstance(val, str) and val.lower().strip() in ('nan', 'none', 'null', 'nat', 'n/a', 'inf', '-inf', ''):
                    return None
                if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
                    return None
                if pd.isna(val):
                    return None
                return val
            data = []
            for _, row in df[columns].iterrows():
                data.append(tuple(clean_value(x) for x in row.values))
            placeholders = ', '.join(['%s'] * len(columns))
            insert_sql = f"INSERT INTO {tmp_table} ({', '.join([f'[{col}]' for col in columns])}) VALUES ({placeholders})"
            cursor.executemany(insert_sql, data)
            self.conn.commit()

            # 6. 构建 MERGE 语句
            # 确定主键条件
            if frequency in ('5', '15', '30', '60'):
                on_clause = "target.date = source.date AND target.time = source.time AND target.code = source.code AND target.frequency = source.frequency"
            elif frequency == 'd':
                on_clause = "target.date = source.date AND target.code = source.code"
            else:  # 周线/月线
                on_clause = "target.date = source.date AND target.code = source.code"

            # 构建 UPDATE SET 列表（排除主键列）
            pk_cols = {'date', 'time', 'code', 'frequency'}
            update_cols = [col for col in columns if col not in pk_cols]
            update_set = ', '.join([f"target.[{col}] = source.[{col}]" for col in update_cols])

            # 构建 INSERT 列
            insert_col_list = ', '.join([f"[{col}]" for col in columns])
            insert_val_list = ', '.join([f"source.[{col}]" for col in columns])
            
            dedup_sql = f"""
            WITH CTE AS (
                SELECT *,
                    ROW_NUMBER() OVER (PARTITION BY date, code ORDER BY update_time DESC) AS rn
                FROM {tmp_table}
            )
            DELETE FROM {tmp_table} WHERE date IN (SELECT date FROM CTE WHERE rn > 1);
            """
            cursor.execute(dedup_sql)
            self.conn.commit()
            
            merge_sql = f"""
            MERGE INTO {table_name} WITH (HOLDLOCK) AS target
            USING {tmp_table} AS source
            ON {on_clause}
            WHEN MATCHED THEN
                UPDATE SET {update_set}
            WHEN NOT MATCHED THEN
                INSERT ({insert_col_list}) VALUES ({insert_val_list});
            """

            cursor.execute(merge_sql)
            self.conn.commit()

            # 7. 清理临时表
            cursor.execute(f"DROP TABLE IF EXISTS {tmp_table}")
            self.conn.commit()

            logger.info(f"[OK] 保存 {code} {frequency} 数据成功，{len(df)} 条")
            return True

        except Exception as e:
            logger.error(f"保存 {code} {frequency} 失败: {str(e)}")
            try:
                self.conn.rollback()
            except:
                pass
            return False    
    
    def get_latest_date(self, code, frequency):
        """获取某只股票在某个频率下的最新日期"""
        cursor = None
        try:
            table_name = self.get_table_name(frequency)
            cursor = self.conn.cursor()
            
            if frequency in ['5', '15', '30', '60']:
                query = f'''
                SELECT TOP 1 [date], [time] FROM {table_name} 
                WHERE [code] = %s AND [frequency] = %s
                ORDER BY [date] DESC, [time] DESC
                '''
                cursor.execute(query, (code, frequency))
                result = cursor.fetchone()
                
                if result:
                    logger.info(f"DEBUG - {code} 最新日期: {result['date']}")
                    return result['date'], result.get('time')
                return None, None
                
            else:
                query = f'''
                SELECT TOP 1 [date] FROM {table_name} 
                WHERE [code] = %s 
                ORDER BY [date] DESC
                '''
                cursor.execute(query, (code,))
                result = cursor.fetchone()
                
                if result:
                    logger.info(f"DEBUG - {code} 最新日期: {result['date']}")
                    return result['date'], None
                return None, None
                
        except Exception as e:
            logger.error(f"获取{code}最新日期失败: {str(e)}")
            return None, None
        finally:
            if cursor:
                cursor.close()
    
    def save_stock_basic(self, df):
        """保存股票基本信息"""
        try:
            # ===== 数据类型预处理 =====
            # 定义整数字段
            int_fields = ['type', 'status']
            
            # 处理整数字段
            for field in int_fields:
                if field in df.columns:
                    df[field] = pd.to_numeric(df[field], errors='coerce').fillna(0).astype(int)
            
            # 将NaN替换为None
            df = df.replace([np.nan, pd.NA, float('inf'), float('-inf')], None)
            
            df['update_time'] = datetime.now()
            columns = ['code', 'code_name', 'ipo_date', 'out_date', 'type', 'status', 'update_time']
            df = df.reindex(columns=columns)
            
            cursor = self.conn.cursor()
            
            def safe_int(val):
                if val is None or pd.isna(val):
                    return None
                try:
                    return int(float(val))
                except (ValueError, TypeError):
                    return None
            
            def safe_str(val):
                if val is None or pd.isna(val):
                    return None
                return str(val)
            
            for _, row in df.iterrows():
                # 处理每列的值
                code = safe_str(row['code'])
                code_name = safe_str(row['code_name'])
                ipo_date = safe_str(row['ipo_date'])
                out_date = safe_str(row['out_date'])
                type_val = safe_int(row['type'])
                status_val = safe_int(row['status'])
                update_time = row['update_time']
                
                # 使用MERGE实现INSERT OR REPLACE
                merge_sql = """
                MERGE stock_basic AS target
                USING (SELECT 
                    %s AS [code], %s AS [code_name], %s AS [ipo_date],
                    %s AS [out_date], %s AS [type], %s AS [status], %s AS [update_time]
                ) AS source
                ON target.[code] = source.[code]
                WHEN MATCHED THEN
                    UPDATE SET 
                        [code_name] = source.[code_name],
                        [ipo_date] = source.[ipo_date],
                        [out_date] = source.[out_date],
                        [type] = source.[type],
                        [status] = source.[status],
                        [update_time] = source.[update_time]
                WHEN NOT MATCHED THEN
                    INSERT ([code], [code_name], [ipo_date], [out_date], [type], [status], [update_time])
                    VALUES (source.[code], source.[code_name], source.[ipo_date],
                            source.[out_date], source.[type], source.[status], source.[update_time]);
                """
                
                cursor.execute(merge_sql, (
                    code, code_name, ipo_date, out_date, type_val, status_val, update_time
                ))
            
            self.conn.commit()
            cursor.close()
            logger.info(f"保存股票基本信息成功，共{len(df)}条记录")
            return True
            
        except Exception as e:
            logger.error(f"保存股票基本信息失败: {str(e)}")
            self.conn.rollback()
            return False
    
    def get_all_stocks(self):
        """获取所有股票代码"""
        cursor = None
        try:
            cursor = self.conn.cursor()
            cursor.execute('SELECT [code] FROM stock_basic WHERE [status] = 1')
            stocks = [row['code'] for row in cursor.fetchall()]
            logger.info(f"获取到 {len(stocks)} 只股票")
            return stocks
        except Exception as e:
            logger.error(f"获取股票列表失败: {str(e)}")
            return []
        finally:
            if cursor:
                cursor.close()

    def clean_nan_values(value, default=None, cast_type=None):
        """
        清理NaN值，转换为None或默认值
        
        Args:
            value: 输入值
            default: 默认值（如果为None则转换为None）
            cast_type: 转换类型（int, float, str）
        
        Returns:
            清理后的值
        """
        if value is None or pd.isna(value):
            return None
        
        try:
            if cast_type == int:
                return int(float(value))
            elif cast_type == float:
                return float(value)
            elif cast_type == str:
                return str(value) if value else None
            else:
                return value
        except (ValueError, TypeError):
            return None
    
    def close(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.info("数据库连接已关闭")
    
    def __del__(self):
        """析构函数，确保连接关闭"""
        self.close()
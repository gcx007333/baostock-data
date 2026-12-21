# src/data/data_downloader.py
import baostock as bs
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
import time
import configparser
from tqdm import tqdm  # 在文件顶部导入
from ..utils.logger import logger
from ..utils.date_utils import DateUtils
from ..utils.kline_calculator import KLineCalculator  # 新增导入

class BaoStockDownloader:
    """Baostock数据下载器"""
    
    def __init__(self):
        """初始化下载器"""
        self.is_logged_in = False
        config = configparser.ConfigParser()
        config.read('config.ini', encoding='utf-8')
        
        # 读取各频率的初始数据条数配置
        self.default_days_d = config.getint('download', 'default_days_d', fallback=120)
        self.default_days_w = config.getint('download', 'default_days_w', fallback=52)
        self.default_days_m = config.getint('download', 'default_days_m', fallback=60)
        self.default_days_minute = config.getint('download', 'default_days_minute', fallback=5)
        
        self.adjustflag = config.get('download', 'adjustflag', fallback='2')
        self.max_retry = config.getint('download', 'max_retry', fallback=3)
        self.retry_delay = config.getint('download', 'retry_delay', fallback=5)

        # 新增：用于存储数据库实例，用于查询日K线数据
        self.db = None
    
    def set_database(self, db):
        """设置数据库实例，用于查询日K线数据"""
        self.db = db

    def login(self):
        """登录Baostock"""
        if self.is_logged_in:
            logger.info("已经登录，跳过登录")
            return True
        
        try:
            lg = bs.login()
            if lg.error_code == '0':
                self.is_logged_in = True
                logger.info("Baostock登录成功")
                return True
            else:
                logger.error(f"登录失败: {lg.error_msg}")
                return False
        except Exception as e:
            logger.error(f"登录异常: {str(e)}")
            return False
    
    def logout(self):
        """登出Baostock"""
        if self.is_logged_in:
            try:
                bs.logout()
                self.is_logged_in = False
                logger.info("Baostock登出成功")
            except Exception as e:
                logger.error(f"登出异常: {str(e)}")
        else:
            logger.info("未登录，无需登出")
    
    def _get_start_date(self, end_date_str, frequency='d', days=None):
        """计算开始日期
        
        根据频率和所需数据条数计算开始日期
        """
        try:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
            
            # 根据频率设置不同的默认数据条数
            if days is None:
                if frequency == 'd':  # 日线
                    days_needed = self.default_days_d
                    days = days_needed * 1  # 日线直接使用天数
                elif frequency == 'w':  # 周线
                    days_needed = self.default_days_w
                    days = days_needed * 7  # 转换为天数
                elif frequency == 'm':  # 月线
                    days_needed = self.default_days_m
                    days = days_needed * 30  # 转换为天数（按月30天估算）
                elif frequency in ['5', '15', '30', '60']:  # 分钟线
                    days_needed = self.default_days_minute
                    days = days_needed * 1  # 分钟线使用交易日天数
                else:
                    days_needed = 120
                    days = days_needed * 1
            
            # 计算开始日期
            start_date = DateUtils.calculate_start_date_by_records(
                    end_date_str, days_needed, frequency
                )
                
            logger.debug(f"频率{frequency}计算开始日期: {start_date} "
                        f"(基于{days_needed}条数据，约{days}天)")
            return start_date
            
        except Exception as e:
            logger.error(f"计算开始日期失败: {str(e)}")
            return "1990-12-19"  # 默认从A股开始日期
    
    def _get_fields_by_frequency(self, frequency):
        """根据频率获取字段列表"""
        if frequency == 'd':
            return "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST,peTTM,pbMRQ,psTTM,pcfNcfTTM"
        elif frequency in ['w', 'm']:
            return "date,code,open,high,low,close,volume,amount,adjustflag,turn,pctChg"
        elif frequency in ['5', '15', '30', '60']:
            return "date,time,code,open,high,low,close,volume,amount,adjustflag"
        else:
            return "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST,peTTM,pbMRQ,psTTM,pcfNcfTTM"

    def _supplement_incomplete_cycle(self, code, frequency_df, end_date, frequency):
        result_dfs = []
        
        # 处理 Baostock 返回的正式数据
        if not frequency_df.empty:
            frequency_df['is_temporary'] = 0
            frequency_df['code'] = code
            # 不再删除，改为用正式数据覆盖周末记录
            self._check_and_update_official_weekly(code, frequency_df, frequency)
            result_dfs.append(frequency_df)
        
        else:
            # 判断是否需要生成当天临时快照
            cycle_start_date, cycle_end_date = KLineCalculator.calculate_cycle_date_range(
                end_date, frequency
            )
            end_dt = datetime.strptime(end_date, '%Y-%m-%d')
            cycle_end_dt = datetime.strptime(cycle_end_date, '%Y-%m-%d')
            
            if end_dt <= cycle_end_dt:
                # 检查当天是否有日线（通过查询一条日线判断）
                daily = self._query_daily_kline_from_db(code, end_date, end_date)
                if not daily.empty:
                    temp_df = self._calculate_temp_data(code, end_date, frequency)
                    if not temp_df.empty:
                        result_dfs.append(temp_df)
        
        if result_dfs:
            final_df = pd.concat(result_dfs, ignore_index=True).sort_values('date')
            return final_df
        return pd.DataFrame()

    def _calculate_temp_data(self, code, end_date, frequency):
        """
        计算并保存当日的临时周线快照（不删除任何旧数据）
        返回当天的临时 DataFrame，若当日无日线则返回空
        """
        try:
            cycle_start_date, cycle_end_date = KLineCalculator.calculate_cycle_date_range(
                end_date, frequency
            )
            
            # 获取该周期首日到 end_date 的所有日线
            daily_df = self._query_daily_kline_from_db(code, cycle_start_date, end_date)
            if daily_df.empty:
                logger.debug(f"周期{cycle_start_date}至{end_date}无日线，跳过临时数据生成")
                return pd.DataFrame()
            
            # 调用已有的计算函数
            if frequency == 'w':
                temp_df = KLineCalculator.daily_to_weekly(daily_df)
            elif frequency == 'm':
                temp_df = KLineCalculator.daily_to_monthly(daily_df)
            else:
                return pd.DataFrame()
            
            if temp_df.empty:
                return pd.DataFrame()
            
            # 设置日期为当天，标记为临时
            temp_df['date'] = end_date
            temp_df['code'] = code
            temp_df['is_temporary'] = 1
            
            # 补充必要字段（与原逻辑一致）
            for col in ['adjustflag', 'turn', 'pctChg']:
                if col not in temp_df.columns:
                    temp_df[col] = '2' if col == 'adjustflag' else 0.0
            
            # 实时写入数据库（Upsert）
            if self.db:
                self._upsert_temp_kline(code, temp_df, frequency)
            
            return temp_df
            
        except Exception as e:
            logger.error(f"计算临时数据失败: {str(e)}", exc_info=True)
            return pd.DataFrame()
    
    def _upsert_temp_kline(self, code, df, frequency):
        """将临时K线数据 Upsert 到数据库（存在则更新，不存在则插入）"""
        table_name = self.db.get_table_name(frequency)
        cursor = None
        try:
            cursor = self.db.conn.cursor()

            def safe_float(val):
                if val is None or pd.isna(val):
                    return None
                try:
                    return float(val)
                except (ValueError, TypeError):
                    return None

            def safe_int(val):
                if val is None or pd.isna(val):
                    return None
                try:
                    return int(float(val))
                except (ValueError, TypeError):
                    return None

            for _, row in df.iterrows():
                date = row['date']
                # 安全获取各列值，避免 NaN
                v_open = safe_float(row.get('open'))
                v_high = safe_float(row.get('high'))
                v_low = safe_float(row.get('low'))
                v_close = safe_float(row.get('close'))
                v_volume = safe_int(row.get('volume'))
                v_amount = safe_float(row.get('amount'))
                v_adjustflag = safe_int(row.get('adjustflag'))
                v_turn = safe_float(row.get('turn'))
                v_pctChg = safe_float(row.get('pctChg'))

                # 尝试更新已存在的记录
                update_sql = f"""
                    UPDATE {table_name}
                    SET [open]=%s, [high]=%s, [low]=%s, [close]=%s, [volume]=%s, [amount]=%s,
                        [adjustflag]=%s, [turn]=%s, [pctChg]=%s, [is_temporary]=1, [update_time]=GETDATE()
                    WHERE [date]=%s AND [code]=%s
                """
                cursor.execute(update_sql, (v_open, v_high, v_low, v_close, v_volume, v_amount,
                                            v_adjustflag, v_turn, v_pctChg, date, code))

                # 如果没有命中任何行，执行插入
                if cursor.rowcount == 0:
                    insert_sql = f"""
                        INSERT INTO {table_name}
                        ([date], [code], [open], [high], [low], [close], [volume], [amount], [adjustflag], [turn], [pctChg], [is_temporary], [update_time])
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, GETDATE())
                    """
                    cursor.execute(insert_sql, (date, code, v_open, v_high, v_low, v_close,
                                                v_volume, v_amount, v_adjustflag, v_turn, v_pctChg))

            self.db.conn.commit()
            logger.debug(f"Upsert 临时数据成功: {code} {df['date'].tolist()}")

        except Exception as e:
            logger.error(f"Upsert 临时数据失败: {str(e)}")
            self.db.conn.rollback()
        finally:
            if cursor:
                cursor.close()
                
    def _check_and_update_official_weekly(self, code, baostock_df, frequency):
        if self.db is None or baostock_df.empty:
            return
        table_name = self.db.get_table_name(frequency)
        cursor = None
        try:
            cursor = self.db.conn.cursor()

            # 清洗单个值：将字符串 'nan'、空串等转成 Python None
            def safe_val(val, default=None):
                if isinstance(val, str) and val.lower().strip() in ('nan', 'none', 'null', 'nat', 'n/a', 'inf', '-inf', ''):
                    return default
                if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
                    return default
                if pd.isna(val):
                    return default
                return val

            for _, row in baostock_df.iterrows():
                official_date = row['date']
                # 清洗本行所有数值
                open_val  = safe_val(row['open'], 0)
                high_val  = safe_val(row['high'], 0)
                low_val   = safe_val(row['low'], 0)
                close_val = safe_val(row['close'], 0)
                vol_val   = safe_val(row['volume'], 0)
                amt_val   = safe_val(row['amount'], 0)
                adj_val   = safe_val(row.get('adjustflag'), '2')
                turn_val  = safe_val(row.get('turn'), 0)
                pct_val   = safe_val(row.get('pctChg'), 0)

                update_sql = f"""
                    UPDATE {table_name}
                    SET [open]=%s, [high]=%s, [low]=%s, [close]=%s, [volume]=%s, [amount]=%s,
                        [adjustflag]=%s, [turn]=%s, [pctChg]=%s, [is_temporary]=0, [update_time]=GETDATE()
                    WHERE [date]=%s AND [code]=%s
                """
                cursor.execute(update_sql, (
                    open_val, high_val, low_val, close_val,
                    vol_val, amt_val, adj_val, turn_val, pct_val,
                    official_date, code
                ))
                if cursor.rowcount == 0:
                    insert_sql = f"""
                        INSERT INTO {table_name}
                        ([date], [code], [open], [high], [low], [close], [volume], [amount], [adjustflag], [turn], [pctChg], [is_temporary], [update_time])
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, GETDATE())
                    """
                    cursor.execute(insert_sql, (
                        official_date, code,
                        open_val, high_val, low_val, close_val,
                        vol_val, amt_val, adj_val, turn_val, pct_val
                    ))
            self.db.conn.commit()
            logger.info(f"正式周线覆盖完成: {code} 共{len(baostock_df)}条")
        except Exception as e:
            logger.error(f"处理正式周线失败: {str(e)}")
            self.db.conn.rollback()
        finally:
            if cursor:
                cursor.close()

    def _get_incomplete_data_from_db(self, code, frequency, cycle_end_date):
        """
        从数据库查询指定周期的不完整数据
        返回DataFrame，确保总是返回DataFrame（即使是空的）
        """
        try:
            if self.db is None:
                return pd.DataFrame()
            
            table_name = self.db.get_table_name(frequency)
            
            # 首先获取周期开始日期
            cycle_start_date, _ = KLineCalculator.calculate_cycle_date_range(
                cycle_end_date, frequency
            )
            
            # 使用 cursor 查询
            cursor = self.db.conn.cursor()
            query = f"""
            SELECT * FROM {table_name}
            WHERE [code] = %s AND [is_temporary] = 1 
            AND [date] BETWEEN %s AND %s
            ORDER BY [date]
            """
            cursor.execute(query, (code, cycle_start_date, cycle_end_date))
            
            # 获取列名
            columns = [col[0] for col in cursor.description]
            rows = cursor.fetchall()
            cursor.close()
            
            if rows:
                # 有数据，正常创建DataFrame
                df = pd.DataFrame(rows, columns=columns)
                logger.debug(f"获取到{code}的{len(df)}条临时{frequency}线数据")
                return df
            else:
                # 没有数据，返回空的DataFrame（只有列名，没有数据行）
                logger.debug(f"没有找到{code}的临时{frequency}线数据")
                return pd.DataFrame(columns=columns) if columns else pd.DataFrame()
                
        except Exception as e:
            logger.error(f"查询不完整数据失败: {str(e)}")
            return pd.DataFrame()
    
    def _query_daily_kline_from_db(self, code, start_date, end_date):
        """
        从数据库查询日K线数据
        
        Args:
            code: 股票代码
            start_date: 开始日期
            end_date: 结束日期
        
        Returns:
            日K线数据DataFrame
        """
        try:
            if self.db is None:
                logger.error("数据库实例未设置")
                return pd.DataFrame()
            
            # 使用 pandas.read_sql_query 直接获取DataFrame
            query = """
            SELECT 
                [date],
                [code],
                [open],
                [high],
                [low],
                [close],
                [volume],
                [amount],
                [adjustflag],
                [turn],
                [pctChg]
            FROM kline_daily
            WHERE [code] = %s AND [date] BETWEEN %s AND %s
            ORDER BY [date]
            """
            
            cursor = self.db.conn.cursor()
            cursor.execute(query, (code, start_date, end_date))
            
            columns = [col[0] for col in cursor.description]
            rows = cursor.fetchall()
            cursor.close()
            
            if rows:
                df = pd.DataFrame(rows, columns=columns)
                
                # 转换数据类型
                numeric_columns = ['open', 'high', 'low', 'close', 'volume', 
                                'amount', 'turn', 'pctChg']
                for col in numeric_columns:
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors='coerce')
                
                logger.debug(f"从数据库查询到{code}的日K线数据{len(df)}条")
                return df
            else:
                return pd.DataFrame()
                
        except Exception as e:
            logger.error(f"查询日K线数据失败: {str(e)}")
            return pd.DataFrame()
        
    def _backfill_temp_snapshots(self, code, start_date, end_date, frequency):
        """批量补齐临时周线快照（直接从日线表生成，无循环）"""
        if frequency != 'w' or self.db is None:
            return
        table_name = self.db.get_table_name(frequency)
        cursor = None
        try:
            cursor = self.db.conn.cursor()
            # 一次性插入所有缺失的临时周线（周一至周四）
            sql = f"""
            INSERT INTO {table_name}
            ([date], [code], [open], [high], [low], [close], [volume], [amount], [adjustflag], [turn], [pctChg], [is_temporary], [update_time])
            SELECT 
                k.[date], k.[code],
                k.[open], k.[high], k.[low], k.[close],
                k.[volume], k.[amount], k.[adjustflag], k.[turn], k.[pctChg], 1, GETDATE()
            FROM kline_daily k
            LEFT JOIN {table_name} w ON k.[date] = w.[date] AND k.[code] = w.[code]
            WHERE k.[code] = %s
            AND k.[date] BETWEEN %s AND %s
            AND DATEPART(WEEKDAY, k.[date]) IN (2,3,4,5)   -- 周一至周四
            AND w.[date] IS NULL                            -- 只补不存在的
            """
            cursor.execute(sql, (code, start_date, end_date))
            self.db.conn.commit()
            rowcount = cursor.rowcount
            if rowcount > 0:
                logger.debug(f"批量补全 {code} 临时周线 {rowcount} 条")
        except Exception as e:
            logger.error(f"批量补全临时周线失败: {e}")
            self.db.conn.rollback()
        finally:
            if cursor:
                cursor.close()
            
    
    def _download_with_retry(self, code, fields, start_date, end_date, frequency, is_WeeklyClose: bool = False, is_MonthlyClose: bool = False):
        """带重试机制的数据下载 - 增强版"""
        
        # 如果下载周线和月线时，如果是非期末日，直接跳过下载，执行下载不到数据时的逻辑
        skip_download = False
        if start_date == end_date:
            if frequency == 'w' and not is_WeeklyClose:
                logger.info(f"非周末日: 跳过股票{code}的周线数据下载")
                skip_download = True
            elif frequency == 'm' and not is_MonthlyClose:
                logger.info(f"非月末日: 跳过股票{code}的月线数据下载")
                skip_download = True
        
        if skip_download:
            if frequency in ['w', 'm']:
                df = self._supplement_incomplete_cycle(
                    code=code,
                    frequency_df=pd.DataFrame(),
                    end_date=end_date,
                    frequency=frequency
                )
                # 补齐 start_date~end_date 范围内所有缺失的临时快照
                if frequency == 'w':
                    self._backfill_temp_snapshots(code, start_date, end_date, frequency)
                return df
            return pd.DataFrame()
        
        for attempt in range(self.max_retry):
            try:
                # 每次重试前检查登录状态
                if not self.is_logged_in:
                    logger.warning(f"检测到未登录状态，尝试重新登录 (尝试 {attempt+1}/{self.max_retry})")
                    if not self.login():
                        time.sleep(self.retry_delay)
                        continue
                
                rs = bs.query_history_k_data_plus(
                    code=code,
                    fields=fields,
                    start_date=start_date,
                    end_date=end_date,
                    frequency=frequency,
                    adjustflag=self.adjustflag
                )
                
                if rs.error_code == '0':
                    data_list = []
                    while rs.next():
                        data_list.append(rs.get_row_data())
                    
                    if data_list:
                        df = pd.DataFrame(data_list, columns=rs.fields)
                        # 转换数据类型
                        numeric_columns = ['open', 'high', 'low', 'close', 'preclose', 'volume', 
                                        'amount', 'turn', 'pctChg']
                        for col in numeric_columns:
                            if col in df.columns:
                                df[col] = pd.to_numeric(df[col], errors='coerce')
                        
                        if frequency in ['w', 'm']:
                            df = self._supplement_incomplete_cycle(
                                code=code,
                                frequency_df=df,
                                end_date=end_date,
                                frequency=frequency
                            )
                            # 新增：补齐 start_date~end_date 范围内所有缺失的临时快照
                            if frequency == 'w':
                                self._backfill_temp_snapshots(code, start_date, end_date, frequency)
                        return df
                    
                    else:
                        logger.warning(f"股票{code}在{start_date}到{end_date}期间无数据")
                        if frequency in ['w', 'm']:
                            df = self._supplement_incomplete_cycle(
                                code=code,
                                frequency_df=pd.DataFrame(),
                                end_date=end_date,
                                frequency=frequency
                            )
                            # 新增：补齐 start_date~end_date 范围内所有缺失的临时快照
                            if frequency == 'w':
                                self._backfill_temp_snapshots(code, start_date, end_date, frequency)
                            return df
                        return pd.DataFrame()
                else:
                    # 检查是否是"用户未登录"错误
                    if "未登录" in rs.error_msg or "not logged" in rs.error_msg.lower():
                        logger.warning(f"检测到登录失效: {rs.error_msg}，尝试重新登录")
                        self.is_logged_in = False  # 重置登录状态
                        if self.login():  # 重新登录
                            # 登录成功后继续重试，不消耗重试次数
                            attempt -= 1
                            time.sleep(1)
                            continue
                    
                    logger.error(f"查询失败: {rs.error_msg}")
                    if attempt < self.max_retry - 1:
                        time.sleep(self.retry_delay * (attempt + 1))
                        continue
                    return pd.DataFrame()
                    
            except Exception as e:
                logger.error(f"下载异常(尝试{attempt+1}/{self.max_retry}): {str(e)}")
                # 检查是否是连接相关的异常
                if "Connection" in str(e) or "socket" in str(e).lower() or "网络" in str(e):
                    logger.warning("检测到网络连接问题，尝试重新登录")
                    self.is_logged_in = False
                    if self.login():
                        attempt -= 1  # 不消耗重试次数
                        time.sleep(1)
                        continue
                
                if attempt < self.max_retry - 1:
                    time.sleep(self.retry_delay * (attempt + 1))
                    continue
                return pd.DataFrame()
    
    # 在 src/data/data_downloader.py 中，找到 download_kline 方法，替换为以下内容：

    def download_kline(self, code, end_date, frequency='d', mode='initial', latest_date=None, start_date=None, is_WeeklyClose: bool = False, is_MonthlyClose: bool = False):
        """
        下载K线数据
        
        Args:
            code: 股票代码
            end_date: 结束日期
            frequency: 频率 (d, w, m, 5, 15, 30, 60)
            mode: 下载模式 ('initial' 或 'incremental')
            latest_date: 最新日期（增量下载时使用）
            start_date: 手动指定的开始日期（优先级最高，若提供则忽略 mode 和 latest_date）
        """
        if not self.login():
            return pd.DataFrame()
        
        # 添加调试日志
        logger.info(f"DEBUG - {code}: latest_date={latest_date}, end_date={end_date}, start_date={start_date}")
        
        try:
            fields = self._get_fields_by_frequency(frequency)
            
            # 决定实际的开始日期
            actual_start_date = None
            
            if start_date is not None:
                # 用户明确指定了开始日期，直接使用
                actual_start_date = start_date
                logger.debug(f"使用手动指定的开始日期: {actual_start_date}")
            else:
                # 未指定开始日期，根据 mode 和 latest_date 计算
                if mode == 'initial':
                    actual_start_date = self._get_start_date(end_date, frequency)
                    logger.debug(f"初期下载 {code} {frequency} 数据: {actual_start_date} 到 {end_date}")
                elif mode == 'incremental':
                    if latest_date:
                        try:
                            latest_dt = datetime.strptime(latest_date, '%Y-%m-%d')
                            actual_start_date = (latest_dt + timedelta(days=1)).strftime('%Y-%m-%d')
                            logger.debug(f"增量下载 {code} {frequency} 数据: {actual_start_date} 到 {end_date}")
                        except ValueError:
                            # 如果日期格式不正确，按初期下载处理
                            actual_start_date = self._get_start_date(end_date, frequency)
                            logger.warning(f"最新日期格式错误，按初期下载处理: {latest_date}")
                    else:
                        # 如果没有最新日期，按初期下载处理
                        actual_start_date = self._get_start_date(end_date, frequency)
                        logger.debug(f"增量下载（无历史数据） {code} {frequency} 数据: {actual_start_date} 到 {end_date}")
                else:
                    logger.error(f"未知下载模式: {mode}")
                    return pd.DataFrame()
            
            # 确保开始日期不晚于结束日期
            try:
                start_dt = datetime.strptime(actual_start_date, '%Y-%m-%d')
                end_dt = datetime.strptime(end_date, '%Y-%m-%d')
                if start_dt > end_dt:
                    logger.warning(f"开始日期{actual_start_date}晚于结束日期{end_date}，无数据下载")
                    return pd.DataFrame()
            except ValueError as e:
                logger.error(f"日期格式错误: {e}")
                return pd.DataFrame()
            
            df = self._download_with_retry(code, fields, actual_start_date, end_date, frequency, is_WeeklyClose, is_MonthlyClose)
            
            if not df.empty:
                logger.debug(f"成功下载 {code} {frequency} 数据 {len(df)} 条")
                # 显示日期范围
                dates = df['date'].tolist()
                if dates:
                    logger.debug(f"数据日期范围: {dates[0]} 到 {dates[-1]}")
            else:
                logger.debug(f"股票 {code} 无数据")
            
            return df
            
        except Exception as e:
            logger.error(f"下载K线数据失败: {str(e)}")
            return pd.DataFrame()
    
    def download_all_stocks_kline(self, start_date, end_date, frequency='d', mode='initial', db=None):
        """下载所有股票的K线数据"""
        if not self.login():
            return False
        
        try:
            # 先获取所有股票列表
            rs = bs.query_stock_basic()
            if rs.error_code != '0':
                logger.error(f"获取股票列表失败: {rs.error_msg}")
                return False
            
            stock_list = []
            while rs.next():
                stock_list.append(rs.get_row_data())
            
            stock_df = pd.DataFrame(stock_list, columns=rs.fields)
            # ========== 只在下载日线时更新股票基本信息表 ==========
            if frequency == 'd' and db is not None:
                logger.info("正在更新股票基本信息表...")
                
                # 复制一份数据用于保存
                stock_basic_df = stock_df.copy()
                
                # 转换状态字段（Baostock返回的是字符串'1'/'0'）
                stock_basic_df['status'] = stock_basic_df['status'].apply(lambda x: 1 if x == '1' else 0)
                
                # 保存到数据库
                save_success = db.save_stock_basic(stock_basic_df)
                if save_success:
                    logger.info(f"股票基本信息表更新成功，共{len(stock_basic_df)}条记录")
                else:
                    logger.warning("股票基本信息表更新失败，继续下载流程")
            # ===================================================
            
            # 过滤条件：
            # 1. status = '1' (正常上市)
            # 2. type 不是 4 (债券) 也不是 5 (ETF/基金)
            # 根据BaoStock文档：
            # type=1 股票, type=2 指数, type=3 可转债, type=4 债券, type=5 基金, type=6 其他
            stock_df = stock_df[(stock_df['status'] == '1') & 
                            (~stock_df['type'].isin(['3', '4', '5', '6']))]  # 排除债券和ETF
            
            logger.info(f"获取到 {len(stock_df)} 只股票（已排除债券和ETF）")
            
            logger.info(f"开始下载所有股票({len(stock_df)})的{frequency}数据，模式：{mode}")
            
            success_count = 0
            fail_count = 0
            skip_count = 0
            
            # 使用tqdm显示进度条
            with tqdm(total=len(stock_df), desc="下载进度", unit="股票") as pbar:
                for _, row in stock_df.iterrows():  # 移除未使用的idx变量
                    code = row['code']
                    code_name = row['code_name']
                    
                    # 跳过股票名称包含"退市"的股票
                    if "退市" in code_name:
                        skip_count += 1
                        pbar.update(1)
                        continue
                    
                    try:
                        # 获取最新日期（如果是增量下载）
                        latest_date = None
                        
                        if mode == 'incremental' and db:
                            if start_date is None:
                                latest_date, _ = db.get_latest_date(code, frequency)  # 移除未使用的latest_time变量
                            else:
                                latest_date = start_date
                        
                        # 下载数据
                        df = self.download_kline(
                            code=code,
                            end_date=end_date,
                            frequency=frequency,
                            mode=mode,
                            latest_date=latest_date
                        )
                        
                        # 保存数据到数据库
                        if not df.empty and db:
                            save_success = db.save_kline_data(df, code, frequency)
                            if save_success:
                                success_count += 1
                                # 更新进度条描述
                                pbar.set_description(f"下载进度 [成功: {success_count}]")
                            else:
                                fail_count += 1
                        elif df.empty:
                            skip_count += 1
                        else:
                            fail_count += 1
                        
                        # 更新进度条后置信息
                        pbar.set_postfix({
                            "成功": success_count,
                            "失败": fail_count,
                            "跳过": skip_count,
                            "最新": code if len(code) <= 8 else f"{code[:8]}..."
                        })
                        
                        # 避免请求过于频繁
                        # time.sleep(0.1)
                        
                    except Exception as e:
                        fail_count += 1
                        logger.debug(f"股票{code}下载失败: {str(e)}")
                        # 继续下载其他股票，不中断整个进程
                    finally:
                        pbar.update(1)
            
            logger.info(f"所有股票数据下载完成。成功: {success_count}, 失败: {fail_count}, 跳过: {skip_count}")
            return success_count > 0
            
        except Exception as e:
            logger.error(f"下载所有股票数据失败: {str(e)}")
            return False
    
    def download_stock_basic(self):
        """下载股票基本信息"""
        if not self.login():
            return pd.DataFrame()
        
        try:
            rs = bs.query_stock_basic()
            if rs.error_code == '0':
                data_list = []
                while rs.next():
                    data_list.append(rs.get_row_data())
                
                df = pd.DataFrame(data_list, columns=rs.fields)
                # 转换状态字段
                df['status'] = df['status'].apply(lambda x: 1 if x == '1' else 0)
                logger.info(f"成功下载股票基本信息 {len(df)} 条")
                return df
            else:
                logger.error(f"下载股票基本信息失败: {rs.error_msg}")
                return pd.DataFrame()
                
        except Exception as e:
            logger.error(f"下载股票基本信息异常: {str(e)}")
            return pd.DataFrame()

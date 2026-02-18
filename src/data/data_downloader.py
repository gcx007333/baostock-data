
# src/data/data_downloader.py
import baostock as bs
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
            return "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
        elif frequency in ['w', 'm']:
            return "date,code,open,high,low,close,volume,amount,adjustflag,turn,pctChg"
        elif frequency in ['5', '15', '30', '60']:
            return "date,time,code,open,high,low,close,volume,amount,adjustflag"
        else:
            return "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
    
    def _supplement_incomplete_cycle(self, code, frequency_df, end_date, frequency):
        """
        补充不完整周期的周K线或月K线数据
        修正：正确处理临时数据的返回
        """
        logger.info(f"开始处理{code}的{end_date}前的{frequency}线数据")
        
        try:
            result_dfs = []
            
            # 第一步：处理Baostock返回的数据
            if not frequency_df.empty:
                logger.info(f"Baostock返回了{len(frequency_df)}条{frequency}线数据")
                frequency_df['is_temporary'] = 0  # 标记为完整数据
                frequency_df['code'] = code
                
                # 检查并删除同周期的临时数据
                self._check_and_remove_temp_data(code, frequency_df, frequency)
                
                result_dfs.append(frequency_df)
            
            # 第二步：计算当前周期信息
            cycle_start_date, cycle_end_date = KLineCalculator.calculate_cycle_date_range(
                end_date, frequency
            )
            logger.debug(f"当前{frequency}周期: {cycle_start_date} 到 {cycle_end_date}")
            
            # 第三步：判断是否需要计算临时数据
            # 关键修正：检查当前日期是否在周期内
            end_dt = datetime.strptime(end_date, '%Y-%m-%d')
            cycle_end_dt = datetime.strptime(cycle_end_date, '%Y-%m-%d')
            
            # 判断是否需要临时数据的条件：
            # 1. 当前日期 <= 周期结束日期（还在周期内或刚好在结束日）
            # 2. Baostock没有提供当前周期的完整数据
            need_temp_data = False
            
            if end_dt <= cycle_end_dt:
                # 当前日期在周期内或刚好是周期结束日
                logger.debug(f"当前日期{end_date}在周期内（周期结束日{cycle_end_date}）")
                
                # 检查Baostock是否已经提供了当前周期的完整数据
                baostock_has_current_cycle = False
                
                if not frequency_df.empty:
                    # 检查Baostock数据中是否有当前周期的数据
                    for _, row in frequency_df.iterrows():
                        baostock_date = row['date']
                        # 计算Baostock数据所属的周期
                        bs_start, bs_end = KLineCalculator.calculate_cycle_date_range(
                            baostock_date, frequency
                        )
                        
                        # 如果Baostock数据的周期与当前周期相同，说明已经有完整数据
                        if bs_start == cycle_start_date and bs_end == cycle_end_date:
                            baostock_has_current_cycle = True
                            logger.info(f"Baostock已经提供了当前周期（{cycle_start_date}到{cycle_end_date}）的完整数据")
                            break
                
                if not baostock_has_current_cycle:
                    # Baostock没有提供当前周期的完整数据，需要计算临时数据
                    need_temp_data = True
                    logger.info(f"Baostock未提供当前周期的完整数据，需要计算临时数据")
            else:
                # 当前日期已经超过周期结束日，不应该计算临时数据
                logger.info(f"当前日期{end_date}已超过周期结束日{cycle_end_date}，不计算临时数据")
            
            # 第四步：如果需要，计算临时数据
            if need_temp_data:
                logger.info(f"需要计算临时{frequency}线数据")
                
                # 获取数据库中当前周期已有的临时数据
                existing_temp_data = pd.DataFrame()
                if self.db:
                    existing_temp_data = self._get_incomplete_data_from_db(
                        code, frequency, cycle_end_date
                    )
                
                # 计算临时数据
                temp_df = self._calculate_temp_data(
                    code, end_date, frequency, existing_temp_data
                )
                
                # 只有在新计算的临时数据不为空时才添加
                if not temp_df.empty:
                    # 确保code列正确
                    if 'code' not in temp_df.columns:
                        temp_df['code'] = code
                    result_dfs.append(temp_df)
            
            # 第五步：合并所有数据
            if result_dfs:
                final_df = pd.concat(result_dfs, ignore_index=True)
                final_df = final_df.sort_values('date')
                return final_df
            else:
                return pd.DataFrame()
            
        except Exception as e:
            logger.error(f"处理{frequency}线数据失败: {str(e)}", exc_info=True)
            return frequency_df

    def _calculate_temp_data(self, code, end_date, frequency, existing_temp_data=None):
        """
        计算临时数据
        修正：只有在有新的日K线数据时才计算临时数据
        修正：只有在计算出新临时数据时才删除旧临时数据
        """
        try:
            # 计算当前周期信息
            cycle_start_date, cycle_end_date = KLineCalculator.calculate_cycle_date_range(
                end_date, frequency
            )
            
            # 确定需要查询日K线的日期范围
            daily_start_date = cycle_start_date
            
            if existing_temp_data is not None and not existing_temp_data.empty:
                # 已有临时数据，从最后一天的下一天开始
                latest_date = existing_temp_data['date'].iloc[-1]
                try:
                    latest_dt = datetime.strptime(latest_date, '%Y-%m-%d')
                    daily_start_date = (latest_dt + timedelta(days=1)).strftime('%Y-%m-%d')
                    logger.debug(f"已有临时数据，从{daily_start_date}开始查询日K线")
                except ValueError:
                    pass
            
            # 确保开始日期不晚于结束日期
            try:
                start_dt = datetime.strptime(daily_start_date, '%Y-%m-%d')
                end_dt = datetime.strptime(end_date, '%Y-%m-%d')
                if start_dt > end_dt:
                    logger.debug(f"开始日期{daily_start_date}晚于结束日期{end_date}，无需计算")
                    # 没有新数据，返回已有的临时数据（如果存在）
                    return existing_temp_data if existing_temp_data is not None else pd.DataFrame()
            except ValueError as e:
                logger.error(f"日期格式错误: {e}")
                return pd.DataFrame()
            
            # 查询日K线数据
            logger.debug(f"查询{code}从{daily_start_date}到{end_date}的日K线数据")
            daily_df = self._query_daily_kline_from_db(code, daily_start_date, end_date)
            
            if daily_df.empty:
                logger.debug(f"未找到新的日K线数据，保持现有临时数据")
                # 没有新数据，返回已有的临时数据（如果存在）
                return existing_temp_data if existing_temp_data is not None else pd.DataFrame()
            
            # 检查是否有新的交易日数据（不仅仅是查询是否有数据，还要看日期是否更新）
            if not daily_df.empty:
                # 获取日K线中最大的日期
                max_daily_date = daily_df['date'].max()
                
                # 如果有已有的临时数据，比较日期
                if existing_temp_data is not None and not existing_temp_data.empty:
                    existing_date = existing_temp_data['date'].iloc[-1]
                    if max_daily_date <= existing_date:
                        logger.debug(f"没有更新的日K线数据（最新日期{max_daily_date} <= 临时数据日期{existing_date}）")
                        return existing_temp_data
            
            # 计算不完整周期的周/月K线
            if frequency == 'w':
                incomplete_df = KLineCalculator.daily_to_weekly(daily_df)
            elif frequency == 'm':
                incomplete_df = KLineCalculator.daily_to_monthly(daily_df)
            else:
                logger.warning(f"不支持的频率: {frequency}")
                return existing_temp_data if existing_temp_data is not None else pd.DataFrame()
            
            if incomplete_df.empty:
                logger.debug(f"未计算出{frequency}线数据")
                return existing_temp_data if existing_temp_data is not None else pd.DataFrame()
            
            # 使用日K线数据中最大的日期作为临时数据的日期
            max_daily_date = daily_df['date'].max()
            logger.debug(f"日K线最大日期: {max_daily_date}")
            
            # 只有在计算出新的临时数据时才删除当前周期的所有临时数据（内联代码）
            if self.db:
                try:
                    table_name = self.db.get_table_name(frequency)
                    delete_query = f"""
                    DELETE FROM {table_name}
                    WHERE code = ? AND is_temporary = 1 
                    AND date BETWEEN ? AND ?
                    """
                    cursor = self.db.conn.cursor()
                    cursor.execute(delete_query, (code, cycle_start_date, cycle_end_date))
                    self.db.conn.commit()
                    
                    deleted_count = cursor.rowcount
                    if deleted_count > 0:
                        logger.info(f"删除{code}在{cycle_start_date}到{cycle_end_date}周期内的{deleted_count}条临时{frequency}线数据")
                except Exception as e:
                    logger.error(f"删除周期内临时数据失败: {str(e)}")
                    self.db.conn.rollback()
            
            # 标记为临时数据，确保code字段存在
            incomplete_df['date'] = max_daily_date
            incomplete_df['code'] = code
            incomplete_df['is_temporary'] = 1
            
            # 添加其他必要字段
            if frequency in ['w', 'm']:
                for col in ['adjustflag', 'turn', 'pctChg']:
                    if col not in incomplete_df.columns:
                        if col == 'adjustflag':
                            incomplete_df[col] = '2'
                        else:
                            incomplete_df[col] = 0.0
            
            logger.info(f"计算{code}的临时{frequency}线数据完成，日期: {max_daily_date}")
            return incomplete_df
            
        except Exception as e:
            logger.error(f"计算临时数据失败: {str(e)}")
            # 出错时，返回已有的临时数据（如果存在）
            return existing_temp_data if existing_temp_data is not None else pd.DataFrame()

    def _check_and_remove_temp_data(self, code, baostock_df, frequency):
        """
        检查并删除与Baostock数据同周期的临时数据
        """
        try:
            if self.db is None or baostock_df.empty:
                return
            
            table_name = self.db.get_table_name(frequency)
            
            # 获取所有需要删除的临时数据日期
            dates_to_remove = []
            
            for _, row in baostock_df.iterrows():
                baostock_date = row['date']
                # 计算Baostock数据所属周期
                cycle_start, cycle_end = KLineCalculator.calculate_cycle_date_range(
                    baostock_date, frequency
                )
                
                # 查询数据库中这个周期的临时数据
                query = f"""
                SELECT date FROM {table_name}
                WHERE code = ? AND is_temporary = 1 
                AND date BETWEEN ? AND ?
                """
                
                cursor = self.db.conn.execute(query, (code, cycle_start, cycle_end))
                temp_rows = cursor.fetchall()
                
                if temp_rows:
                    for temp_row in temp_rows:
                        temp_date = temp_row['date']
                        dates_to_remove.append(temp_date)
                        logger.debug(f"标记删除临时数据: {code} {temp_date} (与Baostock数据 {baostock_date} 同周期)")
            
            # 删除临时数据
            if dates_to_remove:
                # 去重
                dates_to_remove = list(set(dates_to_remove))
                dates_str = ','.join([f"'{date}'" for date in dates_to_remove])
                
                delete_query = f"""
                DELETE FROM {table_name}
                WHERE code = ? AND date IN ({dates_str}) AND is_temporary = 1
                """
                
                cursor = self.db.conn.cursor()
                cursor.execute(delete_query, (code,))
                self.db.conn.commit()
                
                logger.info(f"删除{code}的{len(dates_to_remove)}条临时{frequency}线数据")
                
        except Exception as e:
            logger.error(f"删除临时数据失败: {str(e)}")
            self.db.conn.rollback()

    def _get_incomplete_data_from_db(self, code, frequency, cycle_end_date):
        """
        从数据库查询指定周期的不完整数据
        返回DataFrame，确保总是返回DataFrame（即使是空的）
        """
        try:
            if self.db is None:
                return pd.DataFrame()
            
            table_name = self.db.get_table_name(frequency)
            
            # 查询该股票该周期内的临时数据
            # 首先获取周期开始日期
            cycle_start_date, _ = KLineCalculator.calculate_cycle_date_range(
                cycle_end_date, frequency
            )
            
            query = f"""
            SELECT * FROM {table_name}
            WHERE code = ? AND is_temporary = 1 
            AND date BETWEEN ? AND ?
            ORDER BY date
            """
            
            cursor = self.db.conn.execute(query, (code, cycle_start_date, cycle_end_date))
            rows = cursor.fetchall()
            
            if rows:
                column_names = [description[0] for description in cursor.description]
                df = pd.DataFrame(rows, columns=column_names)
                logger.debug(f"获取到{code}的{len(df)}条临时{frequency}线数据")
                return df
            else:
                return pd.DataFrame()
            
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
            
            # 查询日K线数据
            query = """
            SELECT date, code, open, high, low, close, volume, amount, 
                   adjustflag, turn, pctChg
            FROM kline_daily
            WHERE code = ? AND date BETWEEN ? AND ?
            ORDER BY date
            """
            
            cursor = self.db.conn.execute(query, (code, start_date, end_date))
            rows = cursor.fetchall()
            
            if rows:
                columns = ['date', 'code', 'open', 'high', 'low', 'close', 
                          'volume', 'amount', 'adjustflag', 'turn', 'pctChg']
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
    
    def _download_with_retry(self, code, fields, start_date, end_date, frequency):
        """带重试机制的数据下载"""
        for attempt in range(self.max_retry):
            try:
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
                        # 新增：如果是周K线或月K线，补充不完整周期的数据
                        if frequency in ['w', 'm']:
                            df = self._supplement_incomplete_cycle(
                                code=code,
                                frequency_df=df,
                                end_date=end_date,
                                frequency=frequency
                            )
                        return df
                    else:
                        logger.warning(f"股票{code}在{start_date}到{end_date}期间无数据")
                        # 新增：如果是周K线或月K线，尝试从日K线生成完整数据
                        if frequency in ['w', 'm']:
                            df = self._supplement_incomplete_cycle(
                                code=code,
                                frequency_df=pd.DataFrame(),
                                end_date=end_date,
                                frequency=frequency
                            )
                            return df
                        return pd.DataFrame()
                else:
                    logger.error(f"查询失败: {rs.error_msg}")
                    if attempt < self.max_retry - 1:
                        time.sleep(self.retry_delay)
                        continue
                    return pd.DataFrame()
                    
            except Exception as e:
                logger.error(f"下载异常(尝试{attempt+1}/{self.max_retry}): {str(e)}")
                if attempt < self.max_retry - 1:
                    time.sleep(self.retry_delay)
                    continue
                return pd.DataFrame()
    
    def download_kline(self, code, end_date, frequency='d', mode='initial', latest_date=None):
        """
        下载K线数据
        
        Args:
            code: 股票代码
            end_date: 结束日期
            frequency: 频率 (d, w, m, 5, 15, 30, 60)
            mode: 下载模式 ('initial' 或 'incremental')
            latest_date: 最新日期（增量下载时使用）
        """
        if not self.login():
            return pd.DataFrame()
        
        try:
            fields = self._get_fields_by_frequency(frequency)
            
            if mode == 'initial':
                # 初期下载：下载指定条数的数据
                start_date = self._get_start_date(end_date, frequency)
                logger.debug(f"初期下载 {code} {frequency} 数据: {start_date} 到 {end_date}")
            elif mode == 'incremental':
                # 增量下载：从最新日期开始
                if latest_date:
                    # 确保最新日期的下一天开始下载
                    try:
                        latest_dt = datetime.strptime(latest_date, '%Y-%m-%d')
                        start_date = (latest_dt + timedelta(days=1)).strftime('%Y-%m-%d')
                        logger.debug(f"增量下载 {code} {frequency} 数据: {start_date} 到 {end_date}")
                    except ValueError:
                        # 如果日期格式不正确，按初期下载处理
                        start_date = self._get_start_date(end_date, frequency)
                        logger.warning(f"最新日期格式错误，按初期下载处理: {latest_date}")
                else:
                    # 如果没有最新日期，按初期下载处理
                    start_date = self._get_start_date(end_date, frequency)
                    logger.debug(f"增量下载（无历史数据） {code} {frequency} 数据: {start_date} 到 {end_date}")
            else:
                logger.error(f"未知下载模式: {mode}")
                return pd.DataFrame()
            
            # 确保开始日期不晚于结束日期
            try:
                start_dt = datetime.strptime(start_date, '%Y-%m-%d')
                end_dt = datetime.strptime(end_date, '%Y-%m-%d')
                if start_dt > end_dt:
                    logger.warning(f"开始日期{start_date}晚于结束日期{end_date}，无数据下载")
                    return pd.DataFrame()
            except ValueError as e:
                logger.error(f"日期格式错误: {e}")
                return pd.DataFrame()
            
            df = self._download_with_retry(code, fields, start_date, end_date, frequency)
            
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
            stock_df = stock_df[stock_df['status'] == '1']  # 只获取正常上市的股票
            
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
                        time.sleep(0.1)
                        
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
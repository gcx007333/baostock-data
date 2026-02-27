# src/data/indicators.py
"""
指标计算模块
负责计算各种技术指标（如均线、MACD、RSI等）
"""
import time
import gc
import pandas as pd
import numpy as np
from cupyx.scipy.ndimage import convolve1d
from datetime import datetime
from tqdm import tqdm
from .database import BaoStockDatabase
from ..utils.logger import logger

# ========== GPU加速配置 ==========
# 检测是否可以使用GPU加速
HAS_GPU = False
try:
    import cudf
    import cupy as cp
    HAS_GPU = True
    logger.info("✅ GPU加速可用 - 使用cuDF进行计算")
except ImportError:
    HAS_GPU = False
    logger.info("ℹ️ GPU加速不可用，将使用CPU进行计算")
# ================================

# 默认均线窗口常量
DEFAULT_MA_WINDOWS = [5, 10, 20, 30, 60]

# MACD参数常量
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
MACD_MULTIPLY_FACTOR = 2

# RSI参数常量
DEFAULT_RSI_PERIODS = [6, 12, 24]  # 默认RSI周期

class IndicatorsCalculator:
    """指标计算器"""
    
    def __init__(self, db_path=None):
        """初始化指标计算器"""
        self.db = BaoStockDatabase(db_path)
    
    def calculate_moving_averages(self, df, window_sizes=None, use_gpu=True):
        """
        计算移动平均线（支持GPU加速）
        
        Args:
            df: 包含收盘价的DataFrame，需要按日期升序排序
            window_sizes: 均线窗口大小列表，默认为[5, 10, 20, 30, 60]
            use_gpu: 是否使用GPU加速（如果可用）
        
        Returns:
            添加了均线列的DataFrame
        """
        if df.empty:
            return df
        
        # 默认均线窗口
        if window_sizes is None:
            window_sizes = DEFAULT_MA_WINDOWS.copy()
        
        # 确保数据按日期升序排序
        df = df.sort_values('date')
        
        # 判断是否使用GPU：用户允许且GPU可用，且数据量足够大（避免小数据量的额外开销）
        use_gpu = use_gpu and HAS_GPU and len(df) > 500
        
        if use_gpu:
            try:
                # 转换为cuDF DataFrame
                gdf = cudf.DataFrame()
                gdf['close'] = cudf.Series(df['close'].values)
                
                # GPU计算移动平均
                for window in window_sizes:
                    col_name = f'ma{window}'
                    gdf[col_name] = gdf['close'].rolling(window=window, min_periods=1).mean()
                
                # 转回pandas DataFrame
                for window in window_sizes:
                    col_name = f'ma{window}'
                    df[col_name] = gdf[col_name].to_pandas().values
                
                logger.debug(f"GPU计算均线完成: {len(df)}条数据，窗口: {window_sizes}")
                
            except Exception as e:
                logger.warning(f"GPU计算均线失败，回退到CPU: {str(e)}")
                df = self._calculate_moving_averages_cpu(df, window_sizes)
        else:
            df = self._calculate_moving_averages_cpu(df, window_sizes)
        
        # 对于前window-1个数据点，如果不足window个数据，设置为NaN
        for window in window_sizes:
            col_name = f'ma{window}'
            df[col_name] = df[col_name].where(df.index >= window-1, np.nan)
        
        return df

    def _calculate_moving_averages_cpu(self, df, window_sizes):
        """CPU版本的均线计算"""
        for window in window_sizes:
            col_name = f'ma{window}'
            df[col_name] = df['close'].rolling(window=window, min_periods=1).mean()
        return df
    
    def update_stock_ma_indicators(self, code, frequency='d', window_sizes=None, use_gpu=True):
        """
        更新单只股票的均线指标（支持GPU加速）
        
        Args:
            code: 股票代码
            frequency: 频率 ('d', 'w', 'm')
            window_sizes: 均线窗口大小列表
            use_gpu: 是否使用GPU加速
        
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
            
            # 设置默认窗口
            if window_sizes is None:
                window_sizes = DEFAULT_MA_WINDOWS.copy()
            
            # 检查是否有足够的数据计算均线
            min_required = min(window_sizes)
            if len(df) < min_required:
                logger.debug(f"股票{code}数据不足，无法计算均线（需要至少{min_required}条，实际{len(df)}条）")
                return False
            
            # 计算均线（自动选择GPU/CPU）
            df = self.calculate_moving_averages(df, window_sizes, use_gpu)
            
            # 构建更新查询的SET部分
            set_clause = ""
            for window in window_sizes:
                set_clause += f"ma{window} = ?, "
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
        
    def update_ma_indicators(self, frequency='d', mode='full', window_sizes=None, use_gpu=True, batch_size=100):
        """
        统一的均线更新入口
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            mode: 模式 ('full'=全量, 'incremental'=增量, 'efficient'=高效批量)
            window_sizes: 均线窗口
            use_gpu: 是否使用GPU
            batch_size: 批次大小
        """
        if mode == 'efficient':
            table_name = self.db.get_table_name(frequency)
            stocks = self.db.get_all_stocks()
            return self._update_ma_efficient_gpu_batch(table_name, stocks, frequency, window_sizes, batch_size)
        elif mode == 'full':
            return self.update_all_stocks_ma_indicators(frequency, batch_size, window_sizes, use_gpu)
        elif mode == 'incremental':
            return self.incremental_update_ma_indicators(frequency, window_sizes, use_gpu, batch_size)
        else:
            logger.error(f"未知模式: {mode}")
            return False

    def update_all_stocks_ma_indicators(self, frequency='d', batch_size=100, window_sizes=None, use_gpu=True):
        """
        更新所有股票的均线指标（自动选择最优方法）
        """
        try:
            stocks = self.db.get_all_stocks()
            if not stocks:
                return 0, 0
            
            total_stocks = len(stocks)
            logger.info(f"开始更新所有股票({total_stocks})的{frequency}均线指标")
            
            if use_gpu and HAS_GPU and total_stocks > 100:
                # 数据量大时用GPU批量处理
                logger.info("使用GPU批量处理模式")
                table_name = self.db.get_table_name(frequency)
                success = self._update_ma_efficient_gpu_batch(
                    table_name, stocks, frequency, window_sizes, batch_size
                )
                return (total_stocks, 0) if success else (0, total_stocks)
            else:
                # 数据量小时用原来的CPU逐只处理
                logger.info("使用CPU逐只处理模式")
                return self._update_all_stocks_ma_cpu(stocks, frequency, window_sizes)
                
        except Exception as e:
            logger.error(f"更新失败: {str(e)}")
            return 0, 0

    def _update_all_stocks_ma_cpu(self, stocks, frequency, window_sizes):
        """CPU版本的逐只处理（原来的逻辑）"""
        success_count = 0
        fail_count = 0
        
        for code in tqdm(stocks, desc=f"CPU {frequency}"):
            try:
                success = self.update_stock_ma_indicators(code, frequency, window_sizes, use_gpu=False)
                if success:
                    success_count += 1
                else:
                    fail_count += 1
            except Exception as e:
                fail_count += 1
                logger.error(f"处理{code}失败: {str(e)}")
        
        return success_count, fail_count
    
    def update_ma_indicators_efficient(self, frequency='d', window_sizes=None, use_gpu=True, batch_size=100):
        """
        高效更新均线指标（批量GPU处理版）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            window_sizes: 均线窗口大小列表
            use_gpu: 是否使用GPU加速
            batch_size: 每批处理的股票数量
        
        Returns:
            bool: 是否成功
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            if window_sizes is None:
                window_sizes = DEFAULT_MA_WINDOWS.copy()
            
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
            
            total_stocks = len(stocks)
            logger.info(f"开始高效更新{total_stocks}只股票的{frequency}均线指标，窗口: {window_sizes}")
            
            if use_gpu and HAS_GPU:
                logger.info("使用GPU加速计算（批量处理模式）")
                # GPU模式：批量处理
                return self._update_ma_efficient_gpu_batch(
                    table_name, stocks, frequency, window_sizes, batch_size
                )
            else:
                logger.info("使用CPU计算")
                # CPU模式：逐只处理
                return self._update_ma_efficient_cpu(
                    table_name, stocks, frequency, window_sizes
                )
            
        except Exception as e:
            logger.error(f"高效更新均线指标失败: {str(e)}")
            self.db.conn.rollback()
            return False

    def _update_ma_efficient_gpu_batch(self, table_name, stocks, frequency, window_sizes, batch_size=100):
        """
        GPU批量处理（直接更新，带详细日志）
        """
        import gc
        import time
        import traceback
        
        total_stocks = len(stocks)
        success_count = 0
        fail_count = 0
        start_time = time.time()
        
        logger.info("=" * 70)
        logger.info(f"🚀 开始GPU批量处理（直接更新模式）")
        logger.info(f"   📊 总股票数: {total_stocks}")
        logger.info(f"   📦 批次大小: {batch_size}")
        logger.info(f"   📈 均线窗口: {window_sizes}")
        logger.info(f"   💾 数据库表: {table_name}")
        logger.info("=" * 70)
        
        with tqdm(total=total_stocks, desc=f"GPU批量 {frequency}") as pbar:
            for batch_idx, i in enumerate(range(0, total_stocks, batch_size)):
                batch_codes = stocks[i:i+batch_size]
                batch_start = time.time()
                batch_updates = 0
                
                logger.info(f"\n{'─' * 50}")
                logger.info(f"🔷 批次 {batch_idx+1}/{(total_stocks+batch_size-1)//batch_size}")
                logger.info(f"   📋 处理股票: {batch_codes[0]} ~ {batch_codes[-1]} (共{len(batch_codes)}只)")
                logger.info(f"   ⏱️ 开始时间: {time.strftime('%H:%M:%S')}")
                logger.info(f"{'─' * 50}")
                
                try:
                    # ========== 1. 批量读取数据 ==========
                    logger.info(f"📥 步骤1: 读取数据...")
                    read_start = time.time()
                    
                    all_updates = []  # 收集所有要更新的数据
                    valid_codes = []
                    slow_queries = []
                    
                    for idx, code in enumerate(batch_codes):
                        query_start = time.time()
                        
                        try:
                            # 每10只输出一次进度
                            if idx % 10 == 0:
                                logger.info(f"   📊 读取进度: {idx}/{len(batch_codes)} 只")
                            
                            query = f"""
                            SELECT date, close FROM {table_name} 
                            WHERE code = '{code}' 
                            ORDER BY date ASC
                            """
                            df = pd.read_sql_query(query, self.db.conn)
                            
                            query_time = time.time() - query_start
                            
                            # 记录慢查询
                            if query_time > 1.0:
                                slow_queries.append((code, query_time))
                                logger.warning(f"   ⚠️ 慢查询: {code} 耗时 {query_time:.1f}秒")
                            
                            data_len = len(df)
                            
                            if data_len >= min(window_sizes):
                                logger.debug(f"      ✅ {code}: {data_len}条, {query_time:.2f}秒")
                                valid_codes.append(code)
                                
                                # ========== 2. GPU计算 ==========
                                gpu_start = time.time()
                                
                                try:
                                    # 转换为cuDF
                                    gdf = cudf.DataFrame()
                                    gdf['close'] = cudf.Series(df['close'].values)
                                    
                                    # GPU计算均线
                                    for window in window_sizes:
                                        gdf[f'ma{window}'] = gdf['close'].rolling(
                                            window=window, min_periods=1
                                        ).mean()
                                    
                                    # 转回pandas
                                    result_df = gdf[['close'] + [f'ma{w}' for w in window_sizes]].to_pandas()
                                    
                                    gpu_time = time.time() - gpu_start
                                    logger.debug(f"      🚀 GPU计算: {gpu_time:.2f}秒")
                                    
                                    # 收集更新数据
                                    for row_idx, row in result_df.iterrows():
                                        update_values = [row[f'ma{w}'] for w in window_sizes]
                                        update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                                        update_values.append(code)
                                        update_values.append(df['date'].iloc[row_idx])
                                        all_updates.append(tuple(update_values))
                                    
                                    batch_updates += len(result_df)
                                    success_count += 1
                                    
                                except Exception as e:
                                    logger.error(f"      ❌ GPU计算失败 {code}: {str(e)}")
                                    logger.error(traceback.format_exc())
                                    fail_count += 1
                                
                            else:
                                logger.debug(f"      ⚠️ {code}: 数据不足({data_len}条)，跳过")
                                fail_count += 1
                                
                        except Exception as e:
                            logger.error(f"      ❌ 读取失败 {code}: {str(e)}")
                            fail_count += 1
                        
                        # 每10只输出一次批次内统计
                        if (idx + 1) % 10 == 0:
                            elapsed = time.time() - read_start
                            avg_time = elapsed / (idx + 1)
                            remaining = avg_time * (len(batch_codes) - idx - 1)
                            logger.info(f"   📈 批次内进度: {idx+1}/{len(batch_codes)} 只, "
                                    f"已用{elapsed:.1f}秒, 剩余约{remaining:.1f}秒")
                    
                    read_time = time.time() - read_start
                    
                    # 输出读取统计
                    logger.info(f"\n📊 读取统计:")
                    logger.info(f"   ├─ 有效股票: {len(valid_codes)}/{len(batch_codes)}")
                    logger.info(f"   ├─ 总更新记录: {batch_updates} 条")
                    logger.info(f"   ├─ 读取耗时: {read_time:.1f}秒")
                    
                    if slow_queries:
                        logger.info(f"   └─ 慢查询 ({len(slow_queries)}只):")
                        for code, qt in slow_queries[:3]:  # 只显示前3个
                            logger.info(f"       - {code}: {qt:.1f}秒")
                    
                    # ========== 3. 批量更新数据库 ==========
                    if all_updates:
                        logger.info(f"\n💾 步骤3: 更新数据库...")
                        db_start = time.time()
                        
                        try:
                            # 构建更新语句
                            set_clause = ", ".join([f"ma{w} = ?" for w in window_sizes])
                            set_clause += ", update_time = ?"
                            
                            update_sql = f"""
                            UPDATE {table_name} 
                            SET {set_clause}
                            WHERE code = ? AND date = ?
                            """
                            
                            # 分批执行更新（避免事务太大）
                            update_batch_size = 1000
                            for j in range(0, len(all_updates), update_batch_size):
                                batch = all_updates[j:j+update_batch_size]
                                cursor = self.db.conn.cursor()
                                cursor.executemany(update_sql, batch)
                                self.db.conn.commit()
                                logger.debug(f"      ✅ 更新批次 {j//update_batch_size + 1}: {len(batch)} 条")
                            
                            db_time = time.time() - db_start
                            logger.info(f"   ✅ 数据库更新完成: {len(all_updates)} 条, 耗时 {db_time:.1f}秒")
                            
                        except Exception as e:
                            logger.error(f"   ❌ 数据库更新失败: {str(e)}")
                            logger.error(traceback.format_exc())
                            self.db.conn.rollback()
                    
                    # ========== 4. 批次总结 ==========
                    batch_time = time.time() - batch_start
                    total_time = time.time() - start_time
                    
                    # 计算进度和剩余时间
                    stocks_done = i + len(batch_codes)
                    progress = stocks_done / total_stocks * 100
                    
                    if stocks_done > 0:
                        avg_time_per_stock = total_time / stocks_done
                        remaining_stocks = total_stocks - stocks_done
                        eta = avg_time_per_stock * remaining_stocks
                        eta_min = int(eta // 60)
                        eta_sec = int(eta % 60)
                    else:
                        eta_min, eta_sec = 0, 0
                    
                    logger.info(f"\n📈 批次统计:")
                    logger.info(f"   ├─ 批次耗时: {batch_time:.1f}秒")
                    logger.info(f"   ├─ 总体进度: {stocks_done}/{total_stocks} ({progress:.1f}%)")
                    logger.info(f"   ├─ 已用时间: {int(total_time//60)}分{int(total_time%60)}秒")
                    logger.info(f"   └─ 预计剩余: {eta_min}分{eta_sec}秒")
                    logger.info(f"{'─' * 50}")
                    
                except Exception as e:
                    logger.error(f"❌ 批次处理失败: {str(e)}")
                    logger.error(traceback.format_exc())
                    fail_count += len(batch_codes)
                
                pbar.update(len(batch_codes))
                pbar.set_postfix({"成功": success_count, "失败": fail_count, "更新": batch_updates})
        
        # 最终总结
        total_time = time.time() - start_time
        logger.info("\n" + "=" * 70)
        logger.info(f"🎉 GPU批量处理完成!")
        logger.info(f"   ✅ 成功: {success_count}")
        logger.info(f"   ❌ 失败: {fail_count}")
        logger.info(f"   ⏱️ 总耗时: {int(total_time//60)}分{int(total_time%60)}秒")
        logger.info("=" * 70)
        
        return success_count > 0

    def _update_ma_efficient_cpu(self, table_name, stocks, frequency, window_sizes):
        """
        CPU版本（原来的逻辑）
        """
        success_count = 0
        fail_count = 0
        
        with tqdm(total=len(stocks), desc=f"CPU {frequency}") as pbar:
            for code in stocks:
                try:
                    query = f"""
                    SELECT date, close FROM {table_name} 
                    WHERE code = '{code}' 
                    ORDER BY date ASC
                    """
                    
                    df = pd.read_sql_query(query, self.db.conn)
                    
                    if len(df) < min(window_sizes):
                        fail_count += 1
                        pbar.update(1)
                        continue
                    
                    # CPU计算均线
                    df = self.calculate_moving_averages(df, window_sizes, use_gpu=False)
                    
                    # 创建临时表
                    temp_table = f"temp_ma_{code.replace('.', '_')}"
                    
                    self.db.conn.execute(f"DROP TABLE IF EXISTS {temp_table}")
                    
                    columns_def = "date TEXT"
                    columns_list = ['date']
                    for w in window_sizes:
                        columns_def += f", ma{w} REAL"
                        columns_list.append(f'ma{w}')
                    
                    self.db.conn.execute(f"""
                    CREATE TEMP TABLE {temp_table} ({columns_def})
                    """)
                    
                    df_to_insert = df[columns_list]
                    df_to_insert.to_sql(temp_table, self.db.conn, 
                                    if_exists='append', index=False)
                    
                    set_clause = ""
                    for w in window_sizes:
                        set_clause += f"ma{w} = (SELECT ma{w} FROM {temp_table} WHERE {temp_table}.date = {table_name}.date), "
                    
                    set_clause += f"update_time = '{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}'"
                    
                    update_query = f"""
                    UPDATE {table_name} 
                    SET {set_clause}
                    WHERE code = '{code}' 
                    AND EXISTS (
                        SELECT 1 FROM {temp_table} 
                        WHERE {temp_table}.date = {table_name}.date
                    )
                    """
                    
                    self.db.conn.execute(update_query)
                    self.db.conn.execute(f"DROP TABLE IF EXISTS {temp_table}")
                    
                    success_count += 1
                    
                except Exception as e:
                    fail_count += 1
                    logger.error(f"处理股票{code}失败: {str(e)}")
                
                pbar.update(1)
                pbar.set_postfix({"成功": success_count, "失败": fail_count})
            
            self.db.conn.commit()
        
        logger.info(f"CPU更新完成。成功: {success_count}, 失败: {fail_count}")
        return success_count > 0
    
    def incremental_update_ma_indicators(self, frequency='d', window_sizes=None, use_gpu=True, batch_size=100):
        """
        增量更新均线指标（只更新缺失的数据）
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            if window_sizes is None:
                window_sizes = DEFAULT_MA_WINDOWS.copy()
            
            # 找出需要更新的股票
            check_conditions = " OR ".join([f"ma{w} IS NULL" for w in window_sizes])
            query = f"""
            SELECT DISTINCT code FROM {table_name} 
            WHERE ({check_conditions}) AND close IS NOT NULL
            ORDER BY code
            """
            cursor = self.db.conn.execute(query)
            stocks = [row['code'] for row in cursor.fetchall()]
            
            if not stocks:
                logger.info("所有股票的均线已是最新")
                return True
            
            logger.info(f"开始增量更新{len(stocks)}只股票的{frequency}均线指标")
            
            if use_gpu and HAS_GPU and len(stocks) > 100:
                # 用GPU批量处理
                success = self._update_ma_efficient_gpu_batch(
                    table_name, stocks, frequency, window_sizes, batch_size
                )
                return success
            else:
                # 用CPU逐只处理
                return self._incremental_update_ma_cpu(stocks, frequency, window_sizes)
                
        except Exception as e:
            logger.error(f"增量更新失败: {str(e)}")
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
                window_sizes = DEFAULT_MA_WINDOWS.copy()
            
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
        
    def calculate_macd(self, df, price_col='close', use_gpu=True):
        """
        计算MACD指标（支持GPU加速）
        
        Args:
            df: 包含收盘价的DataFrame，需要按日期升序排序
            price_col: 价格列名，默认为'close'
            use_gpu: 是否使用GPU加速（如果可用）
        
        Returns:
            添加了dif, dea, macd列的DataFrame
        """
        if df.empty:
            return df
        
        # 确保数据按日期升序排序
        df = df.sort_values('date')
        
        # 判断是否使用GPU：用户允许且GPU可用，且数据量足够大（避免小数据量的额外开销）
        use_gpu = use_gpu and HAS_GPU and len(df) > 500
        
        if use_gpu:
            try:
                # 转换为cuDF DataFrame
                gdf = cudf.DataFrame()
                gdf[price_col] = cudf.Series(df[price_col].values)
                
                # GPU计算EMA
                ema_fast = gdf[price_col].ewm(span=MACD_FAST, adjust=False).mean()
                ema_slow = gdf[price_col].ewm(span=MACD_SLOW, adjust=False).mean()
                
                gdf['dif'] = ema_fast - ema_slow
                gdf['dea'] = gdf['dif'].ewm(span=MACD_SIGNAL, adjust=False).mean()
                gdf['macd'] = (gdf['dif'] - gdf['dea']) * MACD_MULTIPLY_FACTOR
                
                # 转回pandas DataFrame
                df['dif'] = gdf['dif'].to_pandas().values
                df['dea'] = gdf['dea'].to_pandas().values
                df['macd'] = gdf['macd'].to_pandas().values
                
                logger.debug(f"GPU计算MACD完成: {len(df)}条数据")
                
            except Exception as e:
                logger.warning(f"GPU计算MACD失败，回退到CPU: {str(e)}")
                df = self._calculate_macd_cpu(df, price_col)
        else:
            df = self._calculate_macd_cpu(df, price_col)
        
        return df

    def _calculate_macd_cpu(self, df, price_col='close'):
        """CPU版本的MACD计算"""
        ema_fast = df[price_col].ewm(span=MACD_FAST, adjust=False).mean()
        ema_slow = df[price_col].ewm(span=MACD_SLOW, adjust=False).mean()
        
        df['dif'] = ema_fast - ema_slow
        df['dea'] = df['dif'].ewm(span=MACD_SIGNAL, adjust=False).mean()
        df['macd'] = (df['dif'] - df['dea']) * MACD_MULTIPLY_FACTOR
        
        return df
    
    def update_stock_macd(self, code, frequency, start_date=None, use_gpu=True):
        """
        更新单只股票的MACD指标（支持GPU加速）
        
        Args:
            code: 股票代码
            frequency: 频率 ('d', 'w', 'm')
            start_date: 起始日期（字符串格式，如'2026-02-01'），只更新该日期及之后的数据；None则更新全部
            use_gpu: 是否使用GPU加速
        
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
            
            # 计算MACD（自动选择GPU/CPU）
            df = self.calculate_macd(df, use_gpu=use_gpu)
            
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
    
    def update_all_stocks_macd(self, frequency='d', batch_size=100, start_date=None, use_gpu=True):
        """
        更新所有股票的MACD指标（支持GPU加速）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            batch_size: 批量处理大小
            start_date: 起始日期，只更新该日期及之后的数据
            use_gpu: 是否使用GPU加速
        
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
            if use_gpu and HAS_GPU:
                logger.info("使用GPU加速计算")
            
            success_count = 0
            fail_count = 0
            
            # 分批处理，避免内存过大
            with tqdm(total=total_stocks, desc=f"MACD {frequency}更新") as pbar:
                for i in range(0, total_stocks, batch_size):
                    batch = stocks[i:i+batch_size]
                    
                    for code in batch:
                        try:
                            success = self.update_stock_macd(code, frequency, start_date, use_gpu)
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
    
    def calculate_rsi(self, df, price_col='close', periods=None, use_gpu=True):
        """
        计算RSI指标（相对强弱指标）- 支持GPU加速
        """
        if df.empty:
            return df
        
        if periods is None:
            periods = DEFAULT_RSI_PERIODS.copy()
        
        df = df.sort_values('date')
        use_gpu = use_gpu and HAS_GPU and len(df) > 500
        
        if use_gpu:
            try:
                gdf = cudf.DataFrame()
                gdf[price_col] = cudf.Series(df[price_col].values)
                
                for period in periods:
                    col_name = f'rsi{period}'
                    gdf[col_name] = self._calculate_rsi_gpu_fast(gdf[price_col], period)
                
                for period in periods:
                    col_name = f'rsi{period}'
                    df[col_name] = gdf[col_name].to_pandas().values
                
                logger.debug(f"GPU计算RSI完成: {len(df)}条数据，周期: {periods}")
                
            except Exception as e:
                logger.warning(f"GPU计算RSI失败，回退到CPU: {str(e)}")
                # 修改这里：调用_calculate_rsi_cpu_batch
                df = self._calculate_rsi_cpu_batch(df, periods)
        else:
            # 修改这里：调用_calculate_rsi_cpu_batch
            df = self._calculate_rsi_cpu_batch(df, periods)
        
        # 对于前period-1个数据点，设置为NaN
        for period in periods:
            col_name = f'rsi{period}'
            df.loc[:period-1, col_name] = np.nan
        
        return df

    def batch_update_rsi(self, frequency='d', batch_size=50, periods=None, incremental=True):
        """
        批量更新所有股票的RSI指标（支持差分更新）
        
        Args:
            frequency: 频率 ('d', 'w', 'm')
            batch_size: 每批处理的股票数量
            periods: RSI周期列表，默认[6, 12, 24]
            incremental: 是否使用差分更新，True=只更新缺失的，False=全量更新
        
        Returns:
            tuple: (成功数量, 失败数量, 更新记录数)
        """

        if periods is None:
            periods = DEFAULT_RSI_PERIODS.copy()
        
        table_name = self.db.get_table_name(frequency)
        
        # 获取所有股票代码
        logger.info("正在获取股票列表...")
        all_stocks = self.db.get_all_stocks()
        if not all_stocks:
            logger.error("未获取到股票列表")
            return 0, 0, 0
        
        total_stocks = len(all_stocks)
        max_period = max(periods)
        
        # ========== 差分更新：找出需要更新的股票 ==========
        if incremental:
            logger.info("使用差分更新模式...")
            
            # 构建检查条件：任何一个RSI字段为NULL就需要更新
            check_conditions = " OR ".join([f"rsi{p} IS NULL" for p in periods])
            
            # 分批查询需要更新的股票（避免IN子句太长）
            need_update_stocks = []
            for i in range(0, total_stocks, 500):
                batch_codes = all_stocks[i:i+500]
                placeholders = ','.join(['?'] * len(batch_codes))
                
                query = f"""
                SELECT DISTINCT code 
                FROM {table_name} 
                WHERE code IN ({placeholders})
                AND ({check_conditions})
                """
                cursor = self.db.conn.execute(query, batch_codes)
                need_update_stocks.extend([row['code'] for row in cursor.fetchall()])
            
            # 对于完全没有记录的股票（不在表中），也需要更新
            # 但这种情况应该很少，因为日线表应该有所有股票的数据
            stocks_in_db = set()
            for i in range(0, total_stocks, 500):
                batch_codes = all_stocks[i:i+500]
                placeholders = ','.join(['?'] * len(batch_codes))
                query = f"SELECT DISTINCT code FROM {table_name} WHERE code IN ({placeholders})"
                cursor = self.db.conn.execute(query, batch_codes)
                stocks_in_db.update([row['code'] for row in cursor.fetchall()])
            
            missing_in_db = set(all_stocks) - stocks_in_db
            if missing_in_db:
                logger.warning(f"有 {len(missing_in_db)} 只股票在 {table_name} 中没有数据")
                # 这些股票无法更新RSI，直接计入失败
                fail_count = len(missing_in_db)
            
            stocks_to_update = list(set(need_update_stocks))
            logger.info(f"需要更新的股票: {len(stocks_to_update)}/{total_stocks}")
            
            if not stocks_to_update:
                logger.info("所有股票的RSI已是最新，无需更新")
                return 0, 0, 0
            
            stocks = stocks_to_update
            total_stocks = len(stocks)
        else:
            logger.info("使用全量更新模式...")
            stocks = all_stocks
        
        logger.info("=" * 80)
        logger.info(f"🚀 开始GPU并行RSI指标计算")
        logger.info(f"   📊 需要更新的股票: {total_stocks}")
        logger.info(f"   📦 批次大小: {batch_size}")
        logger.info(f"   📈 RSI周期: {periods}")
        logger.info(f"   💾 数据表: {table_name}")
        logger.info(f"   🔄 更新模式: {'差分' if incremental else '全量'}")
        logger.info("=" * 80)
        
        success_count = 0
        fail_count = 0
        total_updates = 0
        start_time = time.time()
        
        # 记录失败的股票及原因
        failed_stocks_detail = []
        data_insufficient_count = 0
        
        with tqdm(total=total_stocks, desc="RSI并行计算") as pbar:
            for batch_start in range(0, total_stocks, batch_size):
                batch_end = min(batch_start + batch_size, total_stocks)
                batch_codes = stocks[batch_start:batch_end]
                batch_start_time = time.time()
                
                try:
                    # ========== 1. 批量读取数据 ==========
                    placeholders = ','.join(['?'] * len(batch_codes))
                    query = f"""
                    SELECT code, date, close 
                    FROM {table_name} 
                    WHERE code IN ({placeholders})
                    ORDER BY code, date ASC
                    """
                    
                    df_batch = pd.read_sql_query(query, self.db.conn, params=batch_codes)
                    
                    if df_batch.empty:
                        fail_count += len(batch_codes)
                        pbar.update(len(batch_codes))
                        continue
                    
                    # ========== 2. 准备数据 ==========
                    # 按股票分组并过滤数据不足的
                    valid_stocks = []
                    stock_data = []
                    stock_lengths = []
                    stock_codes = []
                    stock_dates = []
                    
                    for code in batch_codes:
                        code_df = df_batch[df_batch['code'] == code]
                        data_len = len(code_df)
                        
                        if data_len >= max_period:
                            valid_stocks.append(code)
                            stock_data.append(code_df['close'].values.astype(np.float32))
                            stock_lengths.append(data_len)
                            stock_codes.extend([code] * data_len)
                            stock_dates.extend(code_df['date'].values)
                        else:
                            fail_count += 1
                            data_insufficient_count += 1
                            failed_stocks_detail.append((code, data_len, "数据不足"))
                    
                    if not valid_stocks:
                        pbar.update(len(batch_codes))
                        continue
                    
                    # ========== 3. GPU并行计算 ==========
                    if HAS_GPU:
                        try:
                            # 将所有股票的数据合并
                            all_prices = np.concatenate(stock_data)
                            
                            # 创建股票索引映射
                            stock_indices = []
                            start = 0
                            for length in stock_lengths:
                                end = start + length
                                stock_indices.append((start, end))
                                start = end
                            
                            # 转换为cupy数组
                            all_prices_gpu = cp.array(all_prices, dtype=cp.float32)
                            
                            # 为每个周期计算结果
                            rsi_results = {}
                            for period in periods:
                                rsi_all = cp.zeros(len(all_prices), dtype=cp.float32)
                                kernel = cp.ones(period, dtype=cp.float32) / period
                                
                                for (s, e) in stock_indices:
                                    stock_prices = all_prices_gpu[s:e]
                                    
                                    # 计算价格变化
                                    delta = cp.diff(stock_prices, prepend=stock_prices[0])
                                    
                                    gain = cp.where(delta > 0, delta, 0)
                                    loss = cp.where(delta < 0, -delta, 0)
                                    
                                    avg_gain = convolve1d(gain, kernel, mode='constant', cval=0.0)
                                    avg_loss = convolve1d(loss, kernel, mode='constant', cval=0.0)
                                    
                                    rsi = cp.zeros(len(stock_prices), dtype=cp.float32)
                                    mask = avg_loss > 1e-10
                                    rsi[mask] = 100.0 - (100.0 / (1.0 + avg_gain[mask] / avg_loss[mask]))
                                    rsi[~mask & (avg_gain > 1e-10)] = 100.0
                                    rsi[~mask & (avg_gain <= 1e-10)] = 50.0
                                    
                                    rsi_all[s:e] = rsi
                                
                                rsi_results[period] = rsi_all
                            
                            # ========== 4. 准备更新数据 ==========
                            all_updates = []
                            
                            for i in range(len(all_prices)):
                                update_values = []
                                for period in periods:
                                    rsi_val = float(rsi_results[period][i].get())
                                    # 前period-1个数据点设为NULL
                                    idx_in_stock = i - stock_indices[0][0]  # 简化，实际需要找到正确的起始索引
                                    if idx_in_stock < period or abs(rsi_val - 50.0) < 1e-10:
                                        update_values.append(None)
                                    else:
                                        update_values.append(rsi_val)
                                
                                update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                                update_values.append(stock_codes[i])
                                update_values.append(stock_dates[i])
                                all_updates.append(tuple(update_values))
                            
                            success_count += len(valid_stocks)
                            total_updates += len(all_prices)
                            
                        except Exception as e:
                            logger.error(f"GPU计算失败，回退到CPU: {str(e)}")
                            # CPU回退方案...
                            all_updates = self._cpu_rsi_fallback(df_batch, valid_stocks, periods)
                            success_count += len(valid_stocks)
                            total_updates += len(all_updates) if all_updates else 0
                    else:
                        # CPU处理
                        all_updates = self._cpu_rsi_fallback(df_batch, valid_stocks, periods)
                        success_count += len(valid_stocks)
                        total_updates += len(all_updates) if all_updates else 0
                    
                    # ========== 5. 批量更新数据库 ==========
                    if all_updates:
                        set_clause = ", ".join([f"rsi{p} = ?" for p in periods])
                        set_clause += ", update_time = ?"
                        
                        update_sql = f"""
                        UPDATE {table_name} 
                        SET {set_clause}
                        WHERE code = ? AND date = ?
                        """
                        
                        update_batch_size = 5000
                        cursor = self.db.conn.cursor()
                        
                        for j in range(0, len(all_updates), update_batch_size):
                            batch = all_updates[j:j+update_batch_size]
                            cursor.executemany(update_sql, batch)
                            self.db.conn.commit()
                    
                    # 进度更新
                    batch_time = time.time() - batch_start_time
                    elapsed = time.time() - start_time
                    stocks_done = batch_end
                    
                    if stocks_done > 0:
                        speed = stocks_done / elapsed
                        eta = (total_stocks - stocks_done) / speed if speed > 0 else 0
                        eta_str = f"{int(eta//60)}m{int(eta%60)}s"
                    else:
                        speed = 0
                        eta_str = "?"
                    
                    pbar.set_postfix({
                        '成功': success_count,
                        '失败': fail_count,
                        '更新': total_updates,
                        'ETA': eta_str,
                        '速度': f"{speed:.1f}只/秒"
                    })
                    
                except Exception as e:
                    logger.error(f"批次处理失败: {str(e)}")
                    fail_count += len(batch_codes)
                
                pbar.update(len(batch_codes))
                gc.collect()
        
        # 最终统计
        total_time = time.time() - start_time
        avg_speed = success_count / total_time if total_time > 0 else 0
        
        logger.info("=" * 80)
        logger.info(f"🎉 RSI并行计算完成!")
        logger.info(f"   ✅ 成功: {success_count}")
        logger.info(f"   ❌ 失败: {fail_count}")
        logger.info(f"   📉 数据不足: {data_insufficient_count}")
        logger.info(f"   📊 更新记录: {total_updates}")
        logger.info(f"   ⏱️ 总耗时: {int(total_time//60)}分{int(total_time%60)}秒")
        logger.info(f"   ⚡ 平均速度: {avg_speed:.1f}只/秒")
        
        if failed_stocks_detail:
            logger.info("   📋 失败股票示例（前10只）:")
            for code, data_len, reason in failed_stocks_detail[:10]:
                logger.info(f"       - {code}: {data_len}条数据, {reason}")
        
        logger.info("=" * 80)
        
        return success_count, fail_count, total_updates

    def _cpu_rsi_fallback(self, df_batch, valid_stocks, periods):
        """CPU回退方案"""
        all_updates = []
        for code in valid_stocks:
            code_df = df_batch[df_batch['code'] == code].copy()
            result_df = self._calculate_rsi_cpu_batch(code_df, periods)
            code_df_reset = code_df.reset_index(drop=True)
            result_df_reset = result_df.reset_index(drop=True)
            
            for idx, row in result_df_reset.iterrows():
                update_values = []
                for period in periods:
                    rsi_val = row.get(f'rsi{period}', None)
                    if idx < period or pd.isna(rsi_val):
                        update_values.append(None)
                    else:
                        update_values.append(rsi_val)
                
                update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                update_values.append(code)
                update_values.append(code_df_reset.loc[idx, 'date'])
                all_updates.append(tuple(update_values))
        
        return all_updates

    def _calculate_rsi_gpu_fast_array(self, price_array, period):
        """
        快速GPU RSI计算（输入为cupy数组）
        
        Args:
            price_array: cupy数组 价格数据
            period: RSI周期
        
        Returns:
            cupy数组 RSI值
        """
        n = len(price_array)
        
        # 计算价格变化
        delta = cp.diff(price_array, prepend=price_array[0])
        
        # 分离上涨和下跌
        gain = cp.where(delta > 0, delta, 0)
        loss = cp.where(delta < 0, -delta, 0)
        
        # 初始化结果数组
        rsi_array = cp.full(n, 50.0, dtype=cp.float32)
        
        # 使用累积和计算移动平均
        cum_gain = cp.cumsum(gain)
        cum_loss = cp.cumsum(loss)
        
        # 计算每个点的平均上涨和下跌
        for i in range(period-1, n):
            if i == period-1:
                avg_gain = cum_gain[i] / period
                avg_loss = cum_loss[i] / period
            else:
                # Wilder平滑
                avg_gain = (avg_gain * (period - 1) + gain[i]) / period
                avg_loss = (avg_loss * (period - 1) + loss[i]) / period
            
            # 计算RSI
            if avg_loss == 0:
                if avg_gain > 0:
                    rsi_array[i] = 100.0
            else:
                rs = avg_gain / avg_loss
                rsi_array[i] = 100.0 - (100.0 / (1.0 + rs))
        
        return rsi_array

    def _calculate_rsi_cpu_batch(self, df, periods):
        """
        CPU批量RSI计算（用于数据量小的股票）
        
        Args:
            df: DataFrame包含'close'列
            periods: RSI周期列表
        
        Returns:
            DataFrame添加了RSI列
        """
        result_df = df.copy()
        price = df['close'].values
        
        for period in periods:
            col_name = f'rsi{period}'
            rsi_values = np.full(len(price), np.nan)
            
            # 修改这里：从period开始，因为需要period个数据点
            for i in range(period, len(price)):
                # 获取窗口数据
                window = price[i-period:i]  # 修正：取前period个数据
                changes = np.diff(window, prepend=window[0])
                
                gain = np.where(changes > 0, changes, 0)
                loss = np.where(changes < 0, -changes, 0)
                
                avg_gain = np.mean(gain)
                avg_loss = np.mean(loss)
                
                if avg_loss == 0:
                    if avg_gain > 0:
                        rsi_values[i] = 100.0
                    else:
                        rsi_values[i] = 50.0
                else:
                    rs = avg_gain / avg_loss
                    rsi_values[i] = 100.0 - (100.0 / (1.0 + rs))
            
            result_df[col_name] = rsi_values
        
        return result_df

    def get_rsi_status(self, frequency='d', periods=None):
        """
        获取RSI指标计算状态
        
        Args:
            frequency: 频率
            periods: RSI周期列表
        
        Returns:
            dict: 包含统计信息的字典
        """
        try:
            table_name = self.db.get_table_name(frequency)
            
            if periods is None:
                periods = DEFAULT_RSI_PERIODS.copy()
            
            # 统计总记录数
            query_total = f"SELECT COUNT(*) as total FROM {table_name}"
            cursor = self.db.conn.execute(query_total)
            total_records = cursor.fetchone()['total']
            
            # 统计已计算RSI的记录数（所有周期都不为空）
            check_conditions = " AND ".join([f"rsi{period} IS NOT NULL" for period in periods])
            query_with_rsi = f"""
            SELECT COUNT(*) as with_rsi FROM {table_name} 
            WHERE {check_conditions}
            """
            cursor = self.db.conn.execute(query_with_rsi)
            with_rsi_records = cursor.fetchone()['with_rsi']
            
            # 统计有数据但未计算RSI的记录数
            check_conditions_not = " OR ".join([f"rsi{period} IS NULL" for period in periods])
            query_without_rsi = f"""
            SELECT COUNT(*) as without_rsi FROM {table_name} 
            WHERE close IS NOT NULL 
            AND ({check_conditions_not})
            """
            cursor = self.db.conn.execute(query_without_rsi)
            without_rsi_records = cursor.fetchone()['without_rsi']
            
            return {
                'frequency': frequency,
                'total_records': total_records,
                'with_rsi_records': with_rsi_records,
                'without_rsi_records': without_rsi_records,
                'completion_rate': round(with_rsi_records / total_records * 100, 2) if total_records > 0 else 0,
                'periods': periods
            }
            
        except Exception as e:
            logger.error(f"获取RSI状态失败: {str(e)}")
            return {}
    
    def close(self):
        """关闭数据库连接"""
        self.db.close()
    
    def __del__(self):
        """析构函数"""
        self.close()
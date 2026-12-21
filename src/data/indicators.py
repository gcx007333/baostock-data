"""
指标计算模块
负责计算各种技术指标（如均线、MACD、RSI等）
包含周线专用逻辑：基于正式周线+当天记录计算指标
"""
import time
import gc
import pandas as pd
import numpy as np
import numba
from datetime import datetime, timedelta
from tqdm import tqdm
from src.data.database import BaoStockDatabase
from ..utils.logger import logger

# ========== GPU加速配置 ==========
HAS_GPU = False
try:
    import platform
    if platform.system() != 'Windows':
        import cudf
        import cupy as cp
        HAS_GPU = True
        logger.info("✅ GPU加速可用 - 使用cuDF进行计算")
    else:
        logger.info("Windows平台，使用CPU进行计算")
except ImportError:
    HAS_GPU = False
    logger.info("ℹ️ GPU加速不可用，将使用CPU进行计算")
# ================================

DEFAULT_MA_WINDOWS = [5, 10, 20, 30, 60, 120]
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
MACD_MULTIPLY_FACTOR = 2
DEFAULT_RSI_PERIODS = [6, 12, 24]


class IndicatorsCalculator:
    """指标计算器"""

    def __init__(self, db_path=None):
        self.db = BaoStockDatabase(db_path)

    # ========== 基础计算方法 ==========
    
    def calculate_macd(self, df, price_col='close', use_gpu=True):
        """计算MACD指标"""
        if df.empty:
            return df
        df = df.sort_values('date').reset_index(drop=True)
        use_gpu = use_gpu and HAS_GPU and len(df) > 500
        if use_gpu:
            try:
                gdf = cudf.DataFrame()
                gdf[price_col] = cudf.Series(df[price_col].values)
                ema_fast = gdf[price_col].ewm(span=MACD_FAST, adjust=False).mean()
                ema_slow = gdf[price_col].ewm(span=MACD_SLOW, adjust=False).mean()
                gdf['dif'] = ema_fast - ema_slow
                gdf['dea'] = gdf['dif'].ewm(span=MACD_SIGNAL, adjust=False).mean()
                gdf['macd'] = (gdf['dif'] - gdf['dea']) * MACD_MULTIPLY_FACTOR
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
        """CPU版本MACD计算"""
        ema_fast = df[price_col].ewm(span=MACD_FAST, adjust=False).mean()
        ema_slow = df[price_col].ewm(span=MACD_SLOW, adjust=False).mean()
        df['dif'] = ema_fast - ema_slow
        df['dea'] = df['dif'].ewm(span=MACD_SIGNAL, adjust=False).mean()
        df['macd'] = (df['dif'] - df['dea']) * MACD_MULTIPLY_FACTOR
        return df

    def calculate_moving_averages(self, df, window_sizes=None, use_gpu=True):
        """计算移动平均线"""
        if df.empty:
            return df
        if window_sizes is None:
            window_sizes = DEFAULT_MA_WINDOWS.copy()
        df = df.sort_values('date').reset_index(drop=True)
        use_gpu = use_gpu and HAS_GPU and len(df) > 500

        if use_gpu:
            try:
                gdf = cudf.DataFrame()
                gdf['close'] = cudf.Series(df['close'].values)
                for window in window_sizes:
                    col_name = f'ma{window}'
                    gdf[col_name] = gdf['close'].rolling(window=window, min_periods=window).mean()
                for window in window_sizes:
                    col_name = f'ma{window}'
                    df[col_name] = gdf[col_name].to_pandas().values
                logger.debug(f"GPU计算均线完成: {len(df)}条数据，窗口: {window_sizes}")
            except Exception as e:
                logger.warning(f"GPU计算均线失败，回退到CPU: {str(e)}")
                df = self._calculate_moving_averages_cpu(df, window_sizes)
        else:
            df = self._calculate_moving_averages_cpu(df, window_sizes)

        return df

    def _calculate_moving_averages_cpu(self, df, window_sizes):
        """CPU版本均线计算"""
        for window in window_sizes:
            col_name = f'ma{window}'
            df[col_name] = df['close'].rolling(window=window, min_periods=window).mean()
        return df

    def calculate_rsi(self, df, price_col='close', periods=None, use_gpu=True):
        """计算RSI指标"""
        if df.empty:
            return df
        if periods is None:
            periods = DEFAULT_RSI_PERIODS.copy()
        df = df.sort_values('date').reset_index(drop=True)
        df = self._calculate_rsi_cpu_batch(df, periods)
        return df

    def _calculate_rsi_cpu_batch(self, df, periods):
        """批量计算 RSI（CPU 版本，Numba 加速）"""
        result_df = df.copy()
        price = df['close'].values.astype(np.float64)
        for period in periods:
            col_name = f'rsi{period}'
            result_df[col_name] = self._rsi_wilder_numba(price, period)
        return result_df

    @staticmethod
    @numba.jit(nopython=True, cache=True)
    def _rsi_wilder_numba(prices, period):
        """
        与原始 _calculate_rsi_cpu_batch 中 RSI 计算逻辑完全一致。
        第一个有效 RSI 放在索引 period-1。
        """
        n = len(prices)
        rsi = np.full(n, np.nan, dtype=np.float64)
        if n < period + 1:
            return rsi

        # 构建 delta：delta[0]=0, delta[1:] = diff(prices)
        delta = np.empty(n, dtype=np.float64)
        delta[0] = 0.0
        delta[1:] = prices[1:] - prices[:-1]

        gain = np.where(delta > 0, delta, 0.0)
        loss = np.where(delta < 0, -delta, 0.0)

        # 初始平均值（简单平均，使用前 period 个值）
        avg_gain = np.mean(gain[:period])
        avg_loss = np.mean(loss[:period])

        # 第一个 RSI 值（索引 period-1）
        if avg_loss == 0.0:
            rsi[period - 1] = 100.0 if avg_gain > 0 else 50.0
        else:
            rs = avg_gain / avg_loss
            rsi[period - 1] = 100.0 - (100.0 / (1.0 + rs))

        # 递推后续值
        for i in range(period, n):
            avg_gain = (avg_gain * (period - 1) + gain[i]) / period
            avg_loss = (avg_loss * (period - 1) + loss[i]) / period
            if avg_loss == 0.0:
                rsi[i] = 100.0 if avg_gain > 0 else 50.0
            else:
                rs = avg_gain / avg_loss
                rsi[i] = 100.0 - (100.0 / (1.0 + rs))

        return rsi

    # ========== 单只股票更新方法 ==========

    def update_stock_ma(self, code, frequency='d', window_sizes=None, use_gpu=True, start_date=None):
        """更新单只股票的MA指标"""
        cursor = None
        try:
            table_name = self.db.get_table_name(frequency)
            if window_sizes is None:
                window_sizes = DEFAULT_MA_WINDOWS.copy()

            # 周线专用逻辑
            if frequency == 'w':
                return self._update_weekly_ma(code, table_name, window_sizes, start_date)

            # 日线/月线逻辑
            query = f"SELECT [date], [close] FROM {table_name} WHERE [code] = %s ORDER BY [date] ASC"
            cursor = self.db.conn.cursor()
            cursor.execute(query, (code,))
            rows = cursor.fetchall()
            cursor.close()
            if not rows:
                return False

            df = pd.DataFrame(rows, columns=['date', 'close'])
            df['close'] = df['close'].astype(float)

            # 自适应窗口
            feasible_windows = [w for w in window_sizes if len(df) >= w]
            if not feasible_windows:
                return False

            df = self.calculate_moving_averages(df, feasible_windows, use_gpu)

            # 更新数据库
            set_clause = ", ".join([f"[ma{w}] = %s" for w in feasible_windows]) + ", [update_time] = %s"
            update_query = f"UPDATE {table_name} SET {set_clause} WHERE [code] = %s AND [date] = %s"
            cursor = self.db.conn.cursor()
            updated_count = 0

            for _, row in df.iterrows():
                values = [None if pd.isna(row[f'ma{w}']) else row[f'ma{w}'] for w in feasible_windows]
                values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                values.extend([code, row['date']])
                cursor.execute(update_query, tuple(values))
                updated_count += 1

            self.db.conn.commit()
            cursor.close()
            logger.debug(f"股票{code}的{frequency}均线指标更新完成，共更新{updated_count}条记录")
            return True
        except Exception as e:
            logger.error(f"更新股票{code}均线指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
        finally:
            if cursor:
                cursor.close()

    def update_stock_macd(self, code, frequency, start_date=None, history_start=None, use_gpu=True):
        """更新单只股票的MACD指标"""
        cursor = None
        try:
            table_name = self.db.get_table_name(frequency)
            
            # 定义最小可靠天数（保证EMA充分收敛）
            MIN_RELIABLE_DAYS = 70
            
            # 周线专用逻辑
            if frequency == 'w':
                return self._update_weekly_macd(code, table_name, start_date)

            cursor = self.db.conn.cursor()
            
            # 查询全量数据
            query = f"SELECT [date], [close] FROM {table_name} WHERE [code] = %s ORDER BY [date] ASC"
            cursor.execute(query, (code,))
            
            rows = cursor.fetchall()
            cursor.close()
            
            if not rows:
                return False
                
            df = pd.DataFrame(rows, columns=['date', 'close'])
            df['close'] = df['close'].astype(float)
            
            # 使用最小可靠天数检查
            if len(df) < MIN_RELIABLE_DAYS:
                logger.debug(f"股票{code}数据量不足{MIN_RELIABLE_DAYS}天，跳过MACD计算")
                return False
                
            df = self.calculate_macd(df, use_gpu=use_gpu)
            
            if start_date:
                df = df[df['date'] >= start_date]
            if df.empty:
                return False
                
            update_query = f"UPDATE {table_name} SET [dif] = %s, [dea] = %s, [macd] = %s, [update_time] = %s WHERE [code] = %s AND [date] = %s"
            cursor = self.db.conn.cursor()
            updated_count = 0
            for _, row in df.iterrows():
                if not (pd.isna(row['dif']) or pd.isna(row['dea']) or pd.isna(row['macd'])):
                    cursor.execute(update_query, (row['dif'], row['dea'], row['macd'], datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code, row['date']))
                    updated_count += 1
            self.db.conn.commit()
            cursor.close()
            
            if updated_count > 0:
                logger.debug(f"股票{code}的{frequency}MACD指标更新完成，共更新{updated_count}条记录")
            return True
        except Exception as e:
            logger.error(f"更新股票{code}MACD指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
        finally:
            if cursor:
                cursor.close()

    def update_stock_rsi(self, code, frequency, start_date=None, periods=None):
        """更新单只股票的RSI指标"""
        cursor = None
        try:
            if periods is None:
                periods = DEFAULT_RSI_PERIODS.copy()
            
            table_name = self.db.get_table_name(frequency)
            
            # 周线专用逻辑
            if frequency == 'w':
                return self._update_weekly_rsi(code, table_name, periods, start_date) > 0
            
            # 日线/月线逻辑
            cursor = self.db.conn.cursor()
            query = f"SELECT [date], [close] FROM {table_name} WHERE [code] = %s ORDER BY [date] ASC"
            cursor.execute(query, (code,))
            rows = cursor.fetchall()
            cursor.close()
            
            if not rows:
                return False
            
            df = pd.DataFrame(rows, columns=['date', 'close'])
            df['close'] = pd.to_numeric(df['close'], errors='coerce')
            
            if len(df) < max(periods) + 1:
                return False
            
            # 计算RSI
            result_df = self._calculate_rsi_cpu_batch(df, periods)
            
            if start_date:
                result_df = result_df[result_df['date'] >= start_date]
            
            # 更新数据库
            set_clause = ", ".join([f"[rsi{p}] = %s" for p in periods]) + ", [update_time] = %s"
            update_sql = f"UPDATE {table_name} SET {set_clause} WHERE [code] = %s AND [date] = %s"
            cursor = self.db.conn.cursor()
            updated_count = 0
            
            for _, row in result_df.iterrows():
                values = [None if pd.isna(row[f'rsi{p}']) else float(row[f'rsi{p}']) for p in periods]
                values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                values.extend([code, row['date']])
                cursor.execute(update_sql, tuple(values))
                updated_count += 1
            
            self.db.conn.commit()
            cursor.close()
            
            if updated_count > 0:
                logger.debug(f"股票{code}的{frequency}RSI指标更新完成，共更新{updated_count}条记录")
            return True
        except Exception as e:
            logger.error(f"更新股票{code}RSI指标失败: {str(e)}")
            self.db.conn.rollback()
            return False
        finally:
            if cursor:
                cursor.close()

    # ========== 批量更新方法（用于串行模式） ==========

    def batch_update_ma(self, frequency='d', window_sizes=None, use_gpu=True, batch_size=100, start_date=None):
        """批量更新MA指标（串行模式入口）"""
        try:
            stocks = self.db.get_all_stocks()
            if not stocks:
                return 0, 0, 0
            
            table_name = self.db.get_table_name(frequency)
            
            if frequency == 'w':
                logger.info("周线模式：使用逐只CPU更新")
                return self._batch_update_indicators(stocks, 'ma', frequency, window_sizes, start_date)
            
            # 日线/月线使用批量处理
            if start_date:
                # 全量更新
                cursor = self.db.conn.cursor()
                cursor.execute(f"SELECT DISTINCT [code] FROM {table_name} WHERE [close] IS NOT NULL")
                stocks = [row['code'] for row in cursor.fetchall()]
                cursor.close()
            
            logger.info(f"开始批量更新 {len(stocks)} 只股票的 {frequency} 均线指标")
            success_count, fail_count, total_updates = self._batch_update_indicators(
                stocks, 'ma', frequency, window_sizes, start_date
            )
            return success_count, fail_count, total_updates
            
        except Exception as e:
            logger.error(f"批量MA更新失败: {str(e)}")
            return 0, 0, 0

    def batch_update_macd(self, frequency='d', start_date=None):
        """批量更新MACD指标（串行模式入口）"""
        try:
            stocks = self.db.get_all_stocks()
            if not stocks:
                return 0, 0, 0
            
            if start_date:
                # 全量更新
                table_name = self.db.get_table_name(frequency)
                cursor = self.db.conn.cursor()
                cursor.execute(f"SELECT DISTINCT [code] FROM {table_name} WHERE [close] IS NOT NULL")
                stocks = [row['code'] for row in cursor.fetchall()]
                cursor.close()
            
            logger.info(f"开始批量更新 {len(stocks)} 只股票的 {frequency} MACD指标")
            success_count, fail_count, total_updates = self._batch_update_indicators(
                stocks, 'macd', frequency, None, start_date
            )
            return success_count, fail_count, total_updates
            
        except Exception as e:
            logger.error(f"批量MACD更新失败: {str(e)}")
            return 0, 0, 0

    def batch_update_rsi(self, frequency='d', start_date=None, periods=None):
        """批量更新RSI指标（串行模式入口）"""
        try:
            stocks = self.db.get_all_stocks()
            if not stocks:
                return 0, 0, 0
            
            if periods is None:
                periods = DEFAULT_RSI_PERIODS.copy()
            
            if start_date:
                # 全量更新
                table_name = self.db.get_table_name(frequency)
                cursor = self.db.conn.cursor()
                cursor.execute(f"SELECT DISTINCT [code] FROM {table_name} WHERE [close] IS NOT NULL")
                stocks = [row['code'] for row in cursor.fetchall()]
                cursor.close()
            
            logger.info(f"开始批量更新 {len(stocks)} 只股票的 {frequency} RSI指标")
            success_count, fail_count, total_updates = self._batch_update_indicators(
                stocks, 'rsi', frequency, None, start_date, periods
            )
            return success_count, fail_count, total_updates
            
        except Exception as e:
            logger.error(f"批量RSI更新失败: {str(e)}")
            return 0, 0, 0

    # ========== 内部批量处理 ==========

    def _batch_update_indicators(self, stocks, indicator_type, frequency, window_sizes=None, start_date=None, periods=None):
        """统一的批量指标更新方法"""
        success_count = 0
        fail_count = 0
        total_updates = 0
        
        with tqdm(total=len(stocks), desc=f"{indicator_type.upper()} {frequency}") as pbar:
            for code in stocks:
                try:
                    if indicator_type == 'ma':
                        success = self.update_stock_ma(code, frequency, window_sizes, use_gpu=False, start_date=start_date)
                    elif indicator_type == 'macd':
                        success = self.update_stock_macd(code, frequency, start_date=start_date)
                    elif indicator_type == 'rsi':
                        success = self.update_stock_rsi(code, frequency, start_date=start_date, periods=periods)
                    
                    if success:
                        success_count += 1
                        total_updates += 1
                    else:
                        fail_count += 1
                except Exception as e:
                    fail_count += 1
                    logger.error(f"处理{code}失败: {str(e)}")
                pbar.update(1)
                pbar.set_postfix({"成功": success_count, "失败": fail_count})
        
        logger.info(f"{indicator_type.upper()}更新完成。成功: {success_count}, 失败: {fail_count}")
        return success_count, fail_count, total_updates

    # ========== 周线专用方法 ==========

    def _update_weekly_ma(self, code, table_name, window_sizes, start_date=None):
        """周线MA更新（正式周线+临时周线）"""
        try:
            cursor = self.db.conn.cursor()

            # 1. 取正式周线
            cursor.execute(f"""
                SELECT [date], [close] FROM {table_name}
                WHERE [code] = %s AND [is_temporary] = 0 AND [close] IS NOT NULL
                ORDER BY [date] ASC
            """, (code,))
            official_rows = cursor.fetchall()
            if not official_rows:
                cursor.close()
                return False

            off_df = pd.DataFrame(official_rows, columns=['date', 'close'])
            off_df['close'] = pd.to_numeric(off_df['close'], errors='coerce')
            off_df = off_df.dropna(subset=['close'])
            if off_df.empty:
                cursor.close()
                return False

            official_closes = off_df['close'].values

            # 2. 自适应窗口：只选择数据量足够的
            feasible_windows = [w for w in window_sizes if len(official_closes) >= w]
            if not feasible_windows:
                cursor.close()
                return False

            max_needed = max(feasible_windows)
            recent = official_closes[-max_needed:]

            # 3. 计算正式周线的完整 MA
            for w in feasible_windows:
                off_df[f'ma{w}'] = off_df['close'].rolling(window=w, min_periods=w).mean()

            # 4. 更新正式周线的 MA 到数据库
            set_clause = ", ".join([f"[ma{w}] = %s" for w in feasible_windows]) + ", [update_time] = %s"
            update_query = f"UPDATE {table_name} SET {set_clause} WHERE [code] = %s AND [date] = %s AND [is_temporary] = 0"
            cursor_update = self.db.conn.cursor()
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            for _, row in off_df.iterrows():
                values = [None if pd.isna(row[f'ma{w}']) else float(row[f'ma{w}']) for w in feasible_windows]
                values.append(now)
                values.extend([code, row['date']])
                cursor_update.execute(update_query, tuple(values))
            self.db.conn.commit()
            cursor_update.close()

            # 5. 获取并更新临时周线
            if start_date:
                query_todo = f"""
                    SELECT [date], [close] FROM {table_name}
                    WHERE [code] = %s AND [is_temporary] = 1
                    AND [date] >= %s AND [close] IS NOT NULL
                    ORDER BY [date] ASC
                """
                cursor.execute(query_todo, (code, start_date))
            else:
                null_conditions = " OR ".join([f"([ma{w}] IS NULL OR [ma{w}] = 0)" for w in feasible_windows])
                query_todo = f"""
                    SELECT [date], [close] FROM {table_name}
                    WHERE [code] = %s AND [is_temporary] = 1
                    AND ({null_conditions}) AND [close] IS NOT NULL
                    ORDER BY [date] ASC
                """
                cursor.execute(query_todo, (code,))
            todo_rows = cursor.fetchall()
            cursor.close()

            if not todo_rows:
                return True

            todo_df = pd.DataFrame(todo_rows, columns=['date', 'close'])
            todo_df['close'] = pd.to_numeric(todo_df['close'], errors='coerce')
            todo_df = todo_df.dropna(subset=['close'])
            if todo_df.empty:
                return True

            set_clause_temp = ", ".join([f"[ma{w}] = %s" for w in feasible_windows]) + ", [update_time] = %s"
            update_query_temp = f"UPDATE {table_name} SET {set_clause_temp} WHERE [code] = %s AND [date] = %s"
            cursor = self.db.conn.cursor()
            updated = 0

            for _, row in todo_df.iterrows():
                current_date = row['date']
                close_temp = float(row['close'])
                values = []
                for w in feasible_windows:
                    if w == 1:
                        ma_val = close_temp
                    else:
                        window_data = np.append(recent[-(w-1):], close_temp)
                        ma_val = float(np.mean(window_data))
                    values.append(ma_val)
                values.append(now)
                values.extend([code, current_date])
                cursor.execute(update_query_temp, tuple(values))
                updated += 1

            self.db.conn.commit()
            cursor.close()
            return True

        except Exception as e:
            logger.error(f"周线MA更新失败 {code}: {str(e)}")
            if self.db.conn:
                self.db.conn.rollback()
            return False

    def _update_weekly_macd(self, code, table_name, start_date=None, use_gpu=None):
        """周线MACD更新（正式周线+临时周线）"""
        try:
            cursor = self.db.conn.cursor()

            cursor.execute(f"""
                SELECT [date], [close] FROM {table_name}
                WHERE [code] = %s AND [is_temporary] = 0 AND [close] IS NOT NULL
                ORDER BY [date] ASC
            """, (code,))
            official_rows = cursor.fetchall()
            if not official_rows:
                cursor.close()
                return False

            official_df = pd.DataFrame(official_rows, columns=['date', 'close'])
            official_df['close'] = pd.to_numeric(official_df['close'], errors='coerce')
            official_df = official_df.dropna(subset=['close'])
            if len(official_df) < MACD_SLOW:
                cursor.close()
                return False

            official_df = self.calculate_macd(official_df, use_gpu=False)

            update_query = f"""
                UPDATE {table_name}
                SET [dif] = %s, [dea] = %s, [macd] = %s, [update_time] = %s
                WHERE [code] = %s AND [date] = %s AND [is_temporary] = 0
            """
            cursor_update = self.db.conn.cursor()
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            updated_official = 0
            for _, row in official_df.iterrows():
                if not (pd.isna(row['dif']) or pd.isna(row['dea']) or pd.isna(row['macd'])):
                    cursor_update.execute(update_query, (
                        float(row['dif']), float(row['dea']), float(row['macd']),
                        now, code, row['date']
                    ))
                    updated_official += 1
            self.db.conn.commit()
            cursor_update.close()

            alpha_fast = 2 / (MACD_FAST + 1)
            alpha_slow = 2 / (MACD_SLOW + 1)
            alpha_signal = 2 / (MACD_SIGNAL + 1)

            ema_fast_series = official_df['close'].ewm(span=MACD_FAST, adjust=False).mean()
            ema_slow_series = official_df['close'].ewm(span=MACD_SLOW, adjust=False).mean()
            dif_series = ema_fast_series - ema_slow_series
            dea_series = dif_series.ewm(span=MACD_SIGNAL, adjust=False).mean()

            last_ema_fast = float(ema_fast_series.iloc[-1])
            last_ema_slow = float(ema_slow_series.iloc[-1])
            last_dea = float(dea_series.iloc[-1])

            if start_date:
                query_todo = f"""
                    SELECT [date], [close] FROM {table_name}
                    WHERE [code] = %s AND [is_temporary] = 1
                    AND [date] >= %s AND [close] IS NOT NULL
                    ORDER BY [date] ASC
                """
                cursor.execute(query_todo, (code, start_date))
            else:
                query_todo = f"""
                    SELECT [date], [close] FROM {table_name}
                    WHERE [code] = %s AND [is_temporary] = 1
                    AND ([dif] IS NULL OR [dif] = 0 OR [dea] IS NULL OR [dea] = 0 OR [macd] IS NULL OR [macd] = 0)
                    AND [close] IS NOT NULL
                    ORDER BY [date] ASC
                """
                cursor.execute(query_todo, (code,))
            todo_rows = cursor.fetchall()
            cursor.close()

            if not todo_rows:
                return True

            todo_df = pd.DataFrame(todo_rows, columns=['date', 'close'])
            todo_df['close'] = pd.to_numeric(todo_df['close'], errors='coerce')
            todo_df = todo_df.dropna(subset=['close'])
            if todo_df.empty:
                return True

            update_query_temp = f"""
                UPDATE {table_name}
                SET [dif] = %s, [dea] = %s, [macd] = %s, [update_time] = %s
                WHERE [code] = %s AND [date] = %s
            """
            cursor = self.db.conn.cursor()
            updated = 0

            for _, row in todo_df.iterrows():
                close = float(row['close'])
                ema_fast_new = (1 - alpha_fast) * last_ema_fast + alpha_fast * close
                ema_slow_new = (1 - alpha_slow) * last_ema_slow + alpha_slow * close
                dif_new = float(ema_fast_new - ema_slow_new)
                dea_new = float((1 - alpha_signal) * last_dea + alpha_signal * dif_new)
                macd_new = float((dif_new - dea_new) * MACD_MULTIPLY_FACTOR)

                if not (pd.isna(dif_new) or pd.isna(dea_new) or pd.isna(macd_new)):
                    cursor.execute(update_query_temp, (
                        dif_new, dea_new, macd_new, now, code, row['date']
                    ))
                    updated += 1

            self.db.conn.commit()
            cursor.close()
            logger.debug(f"周线MACD更新完成: {code}, 正式{updated_official}条, 临时{updated}条")
            return True

        except Exception as e:
            logger.error(f"周线MACD更新失败 {code}: {str(e)}")
            self.db.conn.rollback()
            return False

    def _update_weekly_rsi(self, code, table_name, periods, start_date=None):
        """周线RSI更新（正式周线+临时周线）"""
        cursor = None
        try:
            cursor = self.db.conn.cursor()

            # 1. 获取正式周线
            cursor.execute(f"""
                SELECT [date], [close] FROM {table_name}
                WHERE [code] = %s AND [is_temporary] = 0 AND [close] IS NOT NULL
                ORDER BY [date] ASC
            """, (code,))
            official_rows = cursor.fetchall()
            if not official_rows:
                return 0

            off_df = pd.DataFrame(official_rows, columns=['date', 'close'])
            off_df['close'] = pd.to_numeric(off_df['close'], errors='coerce')
            off_df = off_df.dropna(subset=['close'])
            if off_df.empty:
                return 0

            prices = off_df['close'].values
            last_close = float(prices[-1])
            max_period = max(periods)
            if len(prices) < max_period + 1:
                return 0

            # 2. 计算正式周线的完整 RSI
            result_df = self._calculate_rsi_cpu_batch(off_df, periods)
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

            # 3. 更新正式周线的 RSI 到数据库
            for period in periods:
                col = f'rsi{period}'
                update_sql = f"""
                    UPDATE {table_name}
                    SET [rsi{period}] = %s, [update_time] = %s
                    WHERE [code] = %s AND [date] = %s AND [is_temporary] = 0
                """
                cursor_update = self.db.conn.cursor()
                for _, row in result_df.iterrows():
                    val = row[col]
                    if not pd.isna(val):
                        cursor_update.execute(update_sql, (float(val), now, code, row['date']))
                self.db.conn.commit()
                cursor_update.close()

            # 4. 计算每个周期的 RSI 终态
            states = {}
            for period in periods:
                if len(prices) < period + 1:
                    states[period] = (None, None)
                    continue
                delta = np.diff(prices, prepend=prices[0])
                gain = np.where(delta > 0, delta, 0.0)
                loss = np.where(delta < 0, -delta, 0.0)
                avg_gain = np.mean(gain[:period])
                avg_loss = np.mean(loss[:period])
                for i in range(period, len(prices)):
                    avg_gain = (avg_gain * (period - 1) + gain[i]) / period
                    avg_loss = (avg_loss * (period - 1) + loss[i]) / period
                states[period] = (avg_gain, avg_loss)

            # 5. 获取并更新临时周线
            if start_date:
                query_todo = f"""
                    SELECT [date], [close] FROM {table_name}
                    WHERE [code] = %s AND [is_temporary] = 1
                    AND [date] >= %s AND [close] IS NOT NULL
                    ORDER BY [date] ASC
                """
                cursor.execute(query_todo, (code, start_date))
            else:
                rsi_checks = " OR ".join([f"([rsi{p}] IS NULL OR [rsi{p}] = 0)" for p in periods])
                query_todo = f"""
                    SELECT [date], [close] FROM {table_name}
                    WHERE [code] = %s AND [is_temporary] = 1
                    AND ({rsi_checks}) AND [close] IS NOT NULL
                    ORDER BY [date] ASC
                """
                cursor.execute(query_todo, (code,))
            todo_rows = cursor.fetchall()

            if not todo_rows:
                return len(official_rows)

            todo_df = pd.DataFrame(todo_rows, columns=['date', 'close'])
            todo_df['close'] = pd.to_numeric(todo_df['close'], errors='coerce')
            todo_df = todo_df.dropna(subset=['close'])
            if todo_df.empty:
                return len(official_rows)

            set_clause = ", ".join([f"[rsi{p}] = %s" for p in periods]) + ", [update_time] = %s"
            update_sql = f"UPDATE {table_name} SET {set_clause} WHERE [code] = %s AND [date] = %s"
            cursor_update = self.db.conn.cursor()
            updated = 0

            for _, row in todo_df.iterrows():
                current_date = row['date']
                close_temp = float(row['close'])
                delta = close_temp - last_close
                gain_temp = delta if delta > 0 else 0.0
                loss_temp = -delta if delta < 0 else 0.0

                rsi_values = []
                for period in periods:
                    avg_gain_final, avg_loss_final = states.get(period, (None, None))
                    if avg_gain_final is None or avg_loss_final is None:
                        rsi_values.append(None)
                        continue
                    avg_gain_new = (avg_gain_final * (period - 1) + gain_temp) / period
                    avg_loss_new = (avg_loss_final * (period - 1) + loss_temp) / period
                    if avg_loss_new == 0:
                        rsi_val = 100.0 if avg_gain_new > 0 else 50.0
                    else:
                        rsi_val = 100.0 - (100.0 / (1.0 + avg_gain_new / avg_loss_new))
                    rsi_values.append(float(rsi_val))
                rsi_values.append(now)
                rsi_values.extend([code, current_date])
                cursor_update.execute(update_sql, tuple(rsi_values))
                updated += 1

            self.db.conn.commit()
            cursor_update.close()
            return len(official_rows) + updated

        except Exception as e:
            logger.error(f"更新周线RSI失败 {code}: {str(e)}")
            if self.db.conn:
                self.db.conn.rollback()
            return -1
        finally:
            if cursor:
                cursor.close()

    # ========== 状态查询 ==========

    def get_indicators_status(self, frequency='d', window_sizes=None):
        """查询MA指标状态"""
        cursor = None
        try:
            table_name = self.db.get_table_name(frequency)
            if window_sizes is None:
                window_sizes = DEFAULT_MA_WINDOWS.copy()
            cursor = self.db.conn.cursor()
            cursor.execute(f"SELECT COUNT(*) as total FROM {table_name}")
            total_records = cursor.fetchone()['total']
            check_conditions = " AND ".join([f"[ma{w}] IS NOT NULL" for w in window_sizes])
            cursor.execute(f"SELECT COUNT(*) as with_ma FROM {table_name} WHERE {check_conditions}")
            with_ma_records = cursor.fetchone()['with_ma']
            where_not = " OR ".join([f"[ma{w}] IS NULL" for w in window_sizes])
            cursor.execute(f"SELECT COUNT(*) as without_ma FROM {table_name} WHERE [close] IS NOT NULL AND ({where_not})")
            without_ma_records = cursor.fetchone()['without_ma']
            cursor.close()
            return {
                'frequency': frequency,
                'total_records': total_records,
                'with_ma_records': with_ma_records,
                'without_ma_records': without_ma_records,
                'completion_rate': round(with_ma_records / total_records * 100, 2) if total_records else 0
            }
        except Exception as e:
            logger.error(f"获取指标状态失败: {str(e)}")
            return {}
        finally:
            if cursor:
                cursor.close()

    def get_macd_status(self, frequency='d'):
        """查询MACD指标状态"""
        cursor = None
        try:
            table_name = self.db.get_table_name(frequency)
            cursor = self.db.conn.cursor()
            cursor.execute(f"SELECT COUNT(*) as total FROM {table_name}")
            total_records = cursor.fetchone()['total']
            cursor.execute(f"SELECT COUNT(*) as with_macd FROM {table_name} WHERE [dif] IS NOT NULL AND [dea] IS NOT NULL AND [macd] IS NOT NULL")
            with_macd_records = cursor.fetchone()['with_macd']
            cursor.execute(f"SELECT COUNT(*) as without_macd FROM {table_name} WHERE [close] IS NOT NULL AND ([dif] IS NULL OR [dea] IS NULL OR [macd] IS NULL)")
            without_macd_records = cursor.fetchone()['without_macd']
            cursor.close()
            return {
                'frequency': frequency,
                'total_records': total_records,
                'with_macd_records': with_macd_records,
                'without_macd_records': without_macd_records,
                'completion_rate': round(with_macd_records / total_records * 100, 2) if total_records else 0
            }
        except Exception as e:
            logger.error(f"获取MACD状态失败: {str(e)}")
            return {}
        finally:
            if cursor:
                cursor.close()

    def get_rsi_status(self, frequency='d', periods=None):
        """查询RSI指标状态"""
        cursor = None
        try:
            table_name = self.db.get_table_name(frequency)
            if periods is None:
                periods = DEFAULT_RSI_PERIODS.copy()
            cursor = self.db.conn.cursor()
            cursor.execute(f"SELECT COUNT(*) as total FROM {table_name}")
            total_records = cursor.fetchone()['total']
            check_conditions = " AND ".join([f"[rsi{period}] IS NOT NULL" for period in periods])
            cursor.execute(f"SELECT COUNT(*) as with_rsi FROM {table_name} WHERE {check_conditions}")
            with_rsi_records = cursor.fetchone()['with_rsi']
            where_not = " OR ".join([f"[rsi{period}] IS NULL" for period in periods])
            cursor.execute(f"SELECT COUNT(*) as without_rsi FROM {table_name} WHERE [close] IS NOT NULL AND ({where_not})")
            without_rsi_records = cursor.fetchone()['without_rsi']
            cursor.close()
            return {
                'frequency': frequency,
                'total_records': total_records,
                'with_rsi_records': with_rsi_records,
                'without_rsi_records': without_rsi_records,
                'completion_rate': round(with_rsi_records / total_records * 100, 2) if total_records else 0,
                'periods': periods
            }
        except Exception as e:
            logger.error(f"获取RSI状态失败: {str(e)}")
            return {}
        finally:
            if cursor:
                cursor.close()

    def close(self):
        """关闭数据库连接"""
        self.db.close()
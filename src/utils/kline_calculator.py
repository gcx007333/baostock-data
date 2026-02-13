# src/utils/kline_calculator.py
"""
K线数据计算工具类
用于计算不同频率的K线数据（特别是周K线和月K线）
"""
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from ..utils.logger import logger
import warnings
warnings.filterwarnings('ignore')

class KLineCalculator:
    """K线数据计算器"""
    
    @staticmethod
    def daily_to_weekly(daily_df):
        """
        将日K线数据转换为周K线数据
        
        Args:
            daily_df: 日K线DataFrame，包含date, open, high, low, close, volume, amount等字段
        
        Returns:
            周K线DataFrame
        """
        if daily_df.empty:
            return daily_df
        
        # 确保数据按日期排序
        daily_df = daily_df.sort_values('date').copy()
        daily_df['date_dt'] = pd.to_datetime(daily_df['date'])
        
        # 计算周数（周一到周日为一周，周一为一周的开始）
        # 使用ISO周，year+week作为分组依据
        daily_df['year'] = daily_df['date_dt'].dt.year
        daily_df['week'] = daily_df['date_dt'].dt.isocalendar().week
        daily_df['year_week'] = daily_df['year'].astype(str) + '_' + daily_df['week'].astype(str).str.zfill(2)
        
        # 按周分组计算周K线
        weekly_data = []
        
        for week_key, group in daily_df.groupby('year_week'):
            if group.empty:
                continue
                
            # 取该周的数据
            week_df = group.sort_values('date')
            
            # 周K线的计算规则：
            # 开盘价：周一的开盘价（如果有多个交易日，取第一个交易日的开盘价）
            # 收盘价：周五的收盘价（如果有多个交易日，取最后一个交易日的收盘价）
            # 最高价：本周所有交易日的最高价
            # 最低价：本周所有交易日的最低价
            # 成交量：本周所有交易日的成交量之和
            # 成交额：本周所有交易日的成交额之和
            # 其他字段：取最后一个交易日的数据
            
            weekly_row = {
                'date': week_df['date'].iloc[-1],  # 使用本周最后一个交易日作为日期
                'open': week_df['open'].iloc[0],
                'high': week_df['high'].max(),
                'low': week_df['low'].min(),
                'close': week_df['close'].iloc[-1],
                'volume': int(week_df['volume'].sum()),
                'amount': week_df['amount'].sum(),
            }
            
            # 如果有其他字段，取最后一个交易日的值
            for col in ['adjustflag', 'turn', 'pctChg']:
                if col in week_df.columns and not week_df[col].isnull().all():
                    weekly_row[col] = week_df[col].iloc[-1]
                elif col == 'adjustflag':
                    weekly_row[col] = '2'  # 默认前复权
                else:
                    weekly_row[col] = 0.0
            
            weekly_data.append(weekly_row)
        
        if not weekly_data:
            return pd.DataFrame()
        
        weekly_df = pd.DataFrame(weekly_data)
        
        # 按日期排序
        weekly_df = weekly_df.sort_values('date')
        
        logger.debug(f"日K线转周K线完成，原始{len(daily_df)}条日线 -> {len(weekly_df)}条周线")
        return weekly_df
    
    @staticmethod
    def daily_to_monthly(daily_df):
        """
        将日K线数据转换为月K线数据
        
        Args:
            daily_df: 日K线DataFrame
        
        Returns:
            月K线DataFrame
        """
        if daily_df.empty:
            return daily_df
        
        # 确保数据按日期排序
        daily_df = daily_df.sort_values('date').copy()
        daily_df['date_dt'] = pd.to_datetime(daily_df['date'])
        
        # 计算年月
        daily_df['year'] = daily_df['date_dt'].dt.year
        daily_df['month'] = daily_df['date_dt'].dt.month
        daily_df['year_month'] = daily_df['year'].astype(str) + '_' + daily_df['month'].astype(str).str.zfill(2)
        
        # 按月分组计算月K线
        monthly_data = []
        
        for month_key, group in daily_df.groupby('year_month'):
            if group.empty:
                continue
                
            # 取该月的数据
            month_df = group.sort_values('date')
            
            monthly_row = {
                'date': month_df['date'].iloc[-1],  # 使用本月最后一个交易日作为日期
                'open': month_df['open'].iloc[0],
                'high': month_df['high'].max(),
                'low': month_df['low'].min(),
                'close': month_df['close'].iloc[-1],
                'volume': int(month_df['volume'].sum()),
                'amount': month_df['amount'].sum(),
            }
            
            # 如果有其他字段，取最后一个交易日的值
            for col in ['adjustflag', 'turn', 'pctChg']:
                if col in month_df.columns and not month_df[col].isnull().all():
                    monthly_row[col] = month_df[col].iloc[-1]
                elif col == 'adjustflag':
                    monthly_row[col] = '2'  # 默认前复权
                else:
                    monthly_row[col] = 0.0
            
            monthly_data.append(monthly_row)
        
        if not monthly_data:
            return pd.DataFrame()
        
        monthly_df = pd.DataFrame(monthly_data)
        
        # 按日期排序
        monthly_df = monthly_df.sort_values('date')
        
        logger.debug(f"日K线转月K线完成，原始{len(daily_df)}条日线 -> {len(monthly_df)}条月线")
        return monthly_df
    
    @staticmethod
    def calculate_cycle_date_range(end_date, frequency):
        """
        计算给定日期所属周期的日期范围
        修正：对于周K线，周期为周一到周五（交易日）
        对于月K线，周期为当月第一个交易日到最后一个交易日
        """
        try:
            end_dt = datetime.strptime(end_date, '%Y-%m-%d')
            
            if frequency == 'w':
                # 对于周K线，周期为周一到周五
                weekday = end_dt.weekday()  # 0=周一, 1=周二, ..., 4=周五, 5=周六, 6=周日
                
                if weekday >= 5:  # 周六或周日
                    # 如果是周末，向前找到最近的周五
                    days_to_subtract = weekday - 4  # 周六减1天到周五，周日减2天到周五
                    end_dt = end_dt - timedelta(days=days_to_subtract)
                    weekday = 4  # 周五
                
                # 计算周一开始日期
                days_to_monday = weekday
                start_dt = end_dt - timedelta(days=days_to_monday)
                
                # 对于周K线，结束日期是周五（即使当前日期是周一至周四，我们也以周五作为周期结束）
                end_of_week = start_dt + timedelta(days=4)  # 从周一到周五是5天
                
                return start_dt.strftime('%Y-%m-%d'), end_of_week.strftime('%Y-%m-%d')
                
            elif frequency == 'm':
                # 月的第一天
                start_dt = end_dt.replace(day=1)
                
                # 月的最后一天（下个月第一天减一天）
                if end_dt.month == 12:
                    next_month = end_dt.replace(year=end_dt.year+1, month=1, day=1)
                else:
                    next_month = end_dt.replace(month=end_dt.month+1, day=1)
                end_of_month = next_month - timedelta(days=1)
                
                # 调整：如果月末是周末，找到最后一个交易日（周五）
                while end_of_month.weekday() >= 5:  # 周六或周日
                    end_of_month = end_of_month - timedelta(days=1)
                
                return start_dt.strftime('%Y-%m-%d'), end_of_month.strftime('%Y-%m-%d')
                
            else:
                return end_date, end_date
                
        except Exception as e:
            logger.error(f"计算周期日期范围失败: {str(e)}")
            return end_date, end_date
    
    @staticmethod
    def get_frequency_name(frequency):
        """获取频率的名称"""
        frequency_names = {
            'd': '日',
            'w': '周',
            'm': '月',
            '5': '5分钟',
            '15': '15分钟',
            '30': '30分钟',
            '60': '60分钟'
        }
        return frequency_names.get(frequency, frequency)
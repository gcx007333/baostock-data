# src/utils/date_utils.py
"""
日期时间工具类
"""

import pandas as pd
from datetime import datetime, timedelta
import pandas_market_calendars as mcal
from ..utils.logger import logger

class DateUtils:
    """日期时间工具类"""
    
    @staticmethod
    def get_trading_calendar():
        """获取中国A股交易日历"""
        try:
            # 注意：这里需要使用pandas_market_calendars库
            # 如果未安装，可以使用简单的方法
            return None
        except ImportError:
            logger.warning("未安装pandas_market_calendars，使用简单日期计算")
            return None
    
    @staticmethod
    def estimate_trading_days(start_date, end_date, frequency='d'):
        """估算两个日期之间的交易日数量
        
        Args:
            start_date: 开始日期（字符串或datetime）
            end_date: 结束日期（字符串或datetime）
            frequency: 频率
            
        Returns:
            估算的交易日数量
        """
        try:
            # 转换为datetime对象
            if isinstance(start_date, str):
                start_dt = datetime.strptime(start_date, '%Y-%m-%d')
            else:
                start_dt = start_date
                
            if isinstance(end_date, str):
                end_dt = datetime.strptime(end_date, '%Y-%m-%d')
            else:
                end_dt = end_date
            
            # 计算总天数
            total_days = (end_dt - start_dt).days
            
            if total_days <= 0:
                return 0
            
            # 粗略估算交易日（假设一年250个交易日）
            trading_days = int(total_days * 250 / 365)
            
            # 根据频率调整
            if frequency == 'w':  # 周线
                trading_days = trading_days // 5  # 每周大约1个数据点
            elif frequency == 'm':  # 月线
                trading_days = trading_days // 20  # 每月大约1个数据点
            
            return max(1, trading_days)  # 至少返回1
            
        except Exception as e:
            logger.error(f"估算交易日失败: {str(e)}")
            return 0
    
    @staticmethod
    def calculate_start_date_by_records(end_date_str, records_needed, frequency='d'):
        """根据所需数据条数计算开始日期
        
        Args:
            end_date_str: 结束日期
            records_needed: 所需数据条数
            frequency: 频率
            
        Returns:
            开始日期字符串
        """
        try:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
            
            # 根据频率计算需要覆盖的天数
            if frequency == 'd':  # 日线
                days_needed = records_needed * 1.4  # 考虑非交易日
            elif frequency == 'w':  # 周线
                days_needed = records_needed * 7 * 1.4  # 每周7天
            elif frequency == 'm':  # 月线
                days_needed = records_needed * 30 * 1.4  # 每月30天
            else:  # 分钟线
                days_needed = records_needed * 1.4  # 按交易日
            
            # 计算开始日期
            start_date = end_date - timedelta(days=int(days_needed))
            
            # 确保开始日期不早于1990-12-19
            earliest_date = datetime(1990, 12, 19)
            if start_date < earliest_date:
                start_date = earliest_date
            
            logger.debug(f"计算开始日期: 需要{records_needed}条{frequency}数据，"
                        f"开始日期为{start_date.strftime('%Y-%m-%d')}")
            
            return start_date.strftime('%Y-%m-%d')
            
        except Exception as e:
            logger.error(f"计算开始日期失败: {str(e)}")
            return "1990-12-19"
    
    @staticmethod
    def get_latest_trading_day():
        """获取最新的交易日"""
        today = datetime.now()
        
        # 如果是周末，返回上一个周五
        if today.weekday() >= 5:  # 5=周六, 6=周日
            days_to_subtract = today.weekday() - 4
            latest_trading_day = today - timedelta(days=days_to_subtract)
        else:
            latest_trading_day = today
        
        return latest_trading_day.strftime('%Y-%m-%d')
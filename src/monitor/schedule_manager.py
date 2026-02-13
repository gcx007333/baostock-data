"""
交易时间调度器
管理交易时间、节假日，控制监控任务的启停
"""

import logging
from datetime import datetime, time, date, timedelta
from typing import Dict, List, Optional, Tuple
import threading
import time as time_module
import json
from pathlib import Path
from ..utils.logger import get_logger

logger = get_logger('monitor')

class TradingSchedule:
    """交易时间表"""
    
    # A股标准交易时间
    TRADING_HOURS = {
        'morning': {
            'start': time(9, 30),
            'end': time(11, 30)
        },
        'afternoon': {
            'start': time(13, 0),
            'end': time(15, 0)
        }
    }
    
    def __init__(self, config: Optional[Dict] = None):
        """
        初始化交易时间表
        
        Args:
            config: 配置字典，可以覆盖默认交易时间
        """
        self.config = config or {}
        
        # 从配置读取交易时间
        self.trading_hours = self._load_trading_hours()
        
        # 节假日缓存
        self.holidays = []
        self.holidays_file = None
        
        # 加载节假日
        self._load_holidays()
        
        # 交易日缓存
        self.trading_days_cache = {}
    
    def _load_trading_hours(self) -> Dict:
        """从配置加载交易时间"""
        hours = self.TRADING_HOURS.copy()
        
        # 尝试从配置覆盖
        if 'trade_start_am' in self.config:
            try:
                start_am = time.fromisoformat(self.config['trade_start_am'])
                hours['morning']['start'] = start_am
            except:
                logger.warning(f"无法解析交易开始时间: {self.config['trade_start_am']}")
        
        if 'trade_end_am' in self.config:
            try:
                end_am = time.fromisoformat(self.config['trade_end_am'])
                hours['morning']['end'] = end_am
            except:
                logger.warning(f"无法解析交易结束时间: {self.config['trade_end_am']}")
        
        if 'trade_start_pm' in self.config:
            try:
                start_pm = time.fromisoformat(self.config['trade_start_pm'])
                hours['afternoon']['start'] = start_pm
            except:
                logger.warning(f"无法解析交易开始时间: {self.config['trade_start_pm']}")
        
        if 'trade_end_pm' in self.config:
            try:
                end_pm = time.fromisoformat(self.config['trade_end_pm'])
                hours['afternoon']['end'] = end_pm
            except:
                logger.warning(f"无法解析交易结束时间: {self.config['trade_end_pm']}")
        
        logger.info(f"交易时间配置: 上午 {hours['morning']['start']}-{hours['morning']['end']}, "
                   f"下午 {hours['afternoon']['start']}-{hours['afternoon']['end']}")
        
        return hours
    
    def _load_holidays(self):
        """加载节假日数据"""
        try:
            # 尝试从文件加载节假日
            holidays_file = Path(__file__).parent.parent.parent / 'data' / 'holidays.json'
            if holidays_file.exists():
                with open(holidays_file, 'r', encoding='utf-8') as f:
                    holiday_data = json.load(f)
                    self.holidays = [date.fromisoformat(d) for d in holiday_data.get('holidays', [])]
                self.holidays_file = holidays_file
                logger.info(f"从文件加载了 {len(self.holidays)} 个节假日")
            else:
                # 如果没有文件，使用内置的常见节假日
                self._load_default_holidays()
                
        except Exception as e:
            logger.error(f"加载节假日数据失败: {e}")
            self._load_default_holidays()
    
    def _load_default_holidays(self):
        """加载默认节假日数据（示例数据）"""
        # 这里可以添加一些常见的节假日
        # 注意：这只是一个示例，实际使用需要准确的节假日数据
        current_year = datetime.now().year
        
        # 示例节假日（元旦、春节、清明、劳动节、端午、中秋、国庆）
        # 注意：实际日期需要根据农历调整
        self.holidays = [
            # 2024年示例节假日
            date(current_year, 1, 1),   # 元旦
            date(current_year, 10, 1),  # 国庆节
            date(current_year, 10, 2),
            date(current_year, 10, 3),
            date(current_year, 10, 4),
            date(current_year, 10, 5),
            date(current_year, 10, 6),
            date(current_year, 10, 7),
        ]
        
        logger.warning(f"使用内置节假日数据，共 {len(self.holidays)} 天。建议在 data/holidays.json 中配置准确的节假日。")
    
    def is_trading_day(self, check_date: date = None) -> bool:
        """
        检查指定日期是否为交易日
        
        Args:
            check_date: 要检查的日期，默认为今天
            
        Returns:
            如果是交易日返回True，否则False
        """
        if check_date is None:
            check_date = date.today()
        
        # 检查缓存
        cache_key = check_date.isoformat()
        if cache_key in self.trading_days_cache:
            return self.trading_days_cache[cache_key]
        
        # 检查是否为周末
        weekday = check_date.weekday()  # 0=周一, 6=周日
        if weekday >= 5:  # 周六或周日
            self.trading_days_cache[cache_key] = False
            return False
        
        # 检查是否为节假日
        if check_date in self.holidays:
            self.trading_days_cache[cache_key] = False
            return False
        
        # 检查是否为调休工作日（需要额外数据）
        # 这里可以添加调休工作日的检查逻辑
        
        self.trading_days_cache[cache_key] = True
        return True
    
    def is_trading_time(self, check_time: datetime = None) -> bool:
        """
        检查指定时间是否为交易时间
        
        Args:
            check_time: 要检查的时间，默认为当前时间
            
        Returns:
            如果是交易时间返回True，否则False
        """
        if check_time is None:
            check_time = datetime.now()
        
        # 首先检查是否为交易日
        if not self.is_trading_day(check_time.date()):
            return False
        
        # 检查时间是否在交易时段内
        current_time = check_time.time()
        
        # 检查上午交易时间
        morning_start = self.trading_hours['morning']['start']
        morning_end = self.trading_hours['morning']['end']
        
        if morning_start <= current_time <= morning_end:
            return True
        
        # 检查下午交易时间
        afternoon_start = self.trading_hours['afternoon']['start']
        afternoon_end = self.trading_hours['afternoon']['end']
        
        if afternoon_start <= current_time <= afternoon_end:
            return True
        
        return False
    
    def next_trading_time(self, current_time: datetime = None) -> Tuple[datetime, str]:
        """
        计算下一个交易时间点
        
        Args:
            current_time: 当前时间，默认为现在
            
        Returns:
            (下一个交易时间点, 状态描述)
        """
        if current_time is None:
            current_time = datetime.now()
        
        current_date = current_time.date()
        current_time_of_day = current_time.time()
        
        # 如果不是交易日，找到下一个交易日
        check_date = current_date
        while not self.is_trading_day(check_date):
            check_date += timedelta(days=1)
        
        if check_date != current_date:
            # 下一个交易日
            next_time = datetime.combine(check_date, self.trading_hours['morning']['start'])
            status = f"等待下一个交易日: {check_date}"
            return next_time, status
        
        # 今天就是交易日，检查当前时间
        morning_start = self.trading_hours['morning']['start']
        morning_end = self.trading_hours['morning']['end']
        afternoon_start = self.trading_hours['afternoon']['start']
        afternoon_end = self.trading_hours['afternoon']['end']
        
        if current_time_of_day < morning_start:
            # 在上午交易开始前
            next_time = datetime.combine(current_date, morning_start)
            status = "等待上午交易开始"
        elif morning_end < current_time_of_day < afternoon_start:
            # 在午间休市
            next_time = datetime.combine(current_date, afternoon_start)
            status = "等待下午交易开始"
        elif current_time_of_day > afternoon_end:
            # 今天交易已结束，找下一个交易日
            next_date = current_date + timedelta(days=1)
            while not self.is_trading_day(next_date):
                next_date += timedelta(days=1)
            next_time = datetime.combine(next_date, morning_start)
            status = f"今日交易结束，等待下一个交易日: {next_date}"
        else:
            # 当前就在交易时间内
            next_time = current_time
            status = "当前为交易时间"
        
        return next_time, status
    
    def get_trading_day_range(self, start_date: date, end_date: date) -> List[date]:
        """
        获取指定日期范围内的所有交易日
        
        Args:
            start_date: 开始日期
            end_date: 结束日期
            
        Returns:
            交易日列表
        """
        trading_days = []
        current_date = start_date
        
        while current_date <= end_date:
            if self.is_trading_day(current_date):
                trading_days.append(current_date)
            current_date += timedelta(days=1)
        
        return trading_days
    
    def add_holiday(self, holiday_date: date):
        """添加节假日"""
        if holiday_date not in self.holidays:
            self.holidays.append(holiday_date)
            self.trading_days_cache = {}  # 清空缓存
            logger.info(f"添加节假日: {holiday_date}")
    
    def remove_holiday(self, holiday_date: date):
        """移除节假日"""
        if holiday_date in self.holidays:
            self.holidays.remove(holiday_date)
            self.trading_days_cache = {}  # 清空缓存
            logger.info(f"移除节假日: {holiday_date}")
    
    def save_holidays(self):
        """保存节假日到文件"""
        if self.holidays_file:
            try:
                holiday_data = {
                    'holidays': [d.isoformat() for d in sorted(self.holidays)],
                    'updated': datetime.now().isoformat()
                }
                
                # 确保目录存在
                self.holidays_file.parent.mkdir(parents=True, exist_ok=True)
                
                with open(self.holidays_file, 'w', encoding='utf-8') as f:
                    json.dump(holiday_data, f, indent=2, ensure_ascii=False)
                
                logger.info(f"节假日数据已保存到 {self.holidays_file}")
            except Exception as e:
                logger.error(f"保存节假日数据失败: {e}")


class ScheduleManager:
    """调度管理器"""
    
    def __init__(self, config: Dict, schedule: TradingSchedule = None):
        """
        初始化调度管理器
        
        Args:
            config: 配置字典
            schedule: 交易时间表，如果为None则创建新的
        """
        self.config = config
        self.schedule = schedule or TradingSchedule(config)
        
        # 监控间隔（秒）
        self.monitor_interval = config.get('interval', 300)
        
        # 状态
        self.is_running = False
        self.is_paused = False
        self.last_check_time = None
        self.next_check_time = None
        
        # 回调函数
        self.on_trading_start = None
        self.on_trading_end = None
        self.on_monitor_cycle = None
        
        # 线程控制
        self.monitor_thread = None
        self.stop_event = threading.Event()
        
        logger.info(f"调度管理器初始化完成，监控间隔: {self.monitor_interval}秒")
    
    def start(self):
        """启动调度管理器"""
        if self.is_running:
            logger.warning("调度管理器已经在运行")
            return
        
        self.is_running = True
        self.stop_event.clear()
        
        # 启动监控线程
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()
        
        logger.info("调度管理器已启动")
    
    def stop(self):
        """停止调度管理器"""
        if not self.is_running:
            return
        
        logger.info("正在停止调度管理器...")
        self.is_running = False
        self.stop_event.set()
        
        if self.monitor_thread:
            self.monitor_thread.join(timeout=5)
            if self.monitor_thread.is_alive():
                logger.warning("监控线程未正常退出，强制终止")
        
        logger.info("调度管理器已停止")
    
    def pause(self):
        """暂停监控"""
        self.is_paused = True
        logger.info("监控已暂停")
    
    def resume(self):
        """恢复监控"""
        self.is_paused = False
        logger.info("监控已恢复")
    
    def _monitor_loop(self):
        """监控循环"""
        logger.info("监控循环开始")
        
        last_trading_status = None
        
        while self.is_running and not self.stop_event.is_set():
            try:
                current_time = datetime.now()
                
                # 检查交易状态
                is_trading = self.schedule.is_trading_time(current_time)
                
                # 交易状态变化回调
                if is_trading != last_trading_status:
                    if is_trading:
                        logger.info("进入交易时间")
                        if self.on_trading_start:
                            self.on_trading_start()
                    else:
                        logger.info("离开交易时间")
                        if self.on_trading_end:
                            self.on_trading_end()
                    
                    last_trading_status = is_trading
                
                # 如果在交易时间且未暂停，执行监控周期
                if is_trading and not self.is_paused:
                    logger.debug("执行监控周期")
                    if self.on_monitor_cycle:
                        self.on_monitor_cycle()
                    
                    # 记录最后检查时间
                    self.last_check_time = current_time
                    
                    # 等待下一个周期
                    self.stop_event.wait(self.monitor_interval)
                else:
                    # 非交易时间或暂停状态，计算等待时间
                    next_trading_time, status = self.schedule.next_trading_time(current_time)
                    wait_seconds = (next_trading_time - current_time).total_seconds()
                    
                    if wait_seconds > 0:
                        # 限制最大等待时间，避免无限等待
                        max_wait = min(wait_seconds, 3600)  # 最多等待1小时
                        logger.debug(f"非交易时间，{status}，等待 {max_wait:.0f} 秒")
                        self.stop_event.wait(max_wait)
                    else:
                        # 如果没有等待时间，短暂等待后重试
                        self.stop_event.wait(60)
                
            except Exception as e:
                logger.error(f"监控循环异常: {e}")
                # 避免异常导致循环过快
                self.stop_event.wait(60)
        
        logger.info("监控循环结束")
    
    def get_status(self) -> Dict:
        """获取调度器状态"""
        current_time = datetime.now()
        is_trading = self.schedule.is_trading_time(current_time)
        next_trading_time, status = self.schedule.next_trading_time(current_time)
        
        return {
            'is_running': self.is_running,
            'is_paused': self.is_paused,
            'is_trading_time': is_trading,
            'last_check_time': self.last_check_time,
            'next_check_time': next_trading_time,
            'status_message': status,
            'monitor_interval': self.monitor_interval,
            'next_trading_time': next_trading_time
        }


# 测试代码
if __name__ == "__main__":
    import sys
    import os
    
    # 添加项目根目录到Python路径
    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    
    # 测试配置
    test_config = {
        'interval': 10,  # 10秒，用于测试
        'trade_start_am': '09:30',
        'trade_end_am': '11:30',
        'trade_start_pm': '13:00',
        'trade_end_pm': '15:00'
    }
    
    print("测试交易时间调度器:")
    
    # 测试交易时间表
    schedule = TradingSchedule(test_config)
    current_time = datetime.now()
    
    print(f"\n当前时间: {current_time}")
    print(f"是否为交易日: {schedule.is_trading_day(current_time.date())}")
    print(f"是否为交易时间: {schedule.is_trading_time(current_time)}")
    
    next_time, status = schedule.next_trading_time(current_time)
    print(f"下一个交易时间: {next_time}")
    print(f"状态: {status}")
    
    # 测试调度管理器
    print("\n测试调度管理器:")
    manager = ScheduleManager(test_config, schedule)
    
    # 设置回调函数
    def on_trading_start():
        print("回调: 交易开始")
    
    def on_trading_end():
        print("回调: 交易结束")
    
    def on_monitor_cycle():
        print(f"回调: 监控周期执行 - {datetime.now().strftime('%H:%M:%S')}")
    
    manager.on_trading_start = on_trading_start
    manager.on_trading_end = on_trading_end
    manager.on_monitor_cycle = on_monitor_cycle
    
    # 运行一段时间（测试用）
    print("\n启动调度管理器，运行30秒...")
    manager.start()
    
    try:
        time_module.sleep(30)
    except KeyboardInterrupt:
        print("\n用户中断")
    
    print("\n停止调度管理器...")
    manager.stop()
    
    print("\n调度器状态:")
    status_info = manager.get_status()
    for key, value in status_info.items():
        print(f"  {key}: {value}")
# src/monitor/realtime_monitor.py
"""
实时监控主程序
整合所有模块，实现完整的监控功能
"""

import json
import logging
import time
import sys
import os
from datetime import datetime, date
from typing import List, Dict, Optional
from pathlib import Path

# 添加项目根目录到Python路径
#sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from .config_manager import ConfigManager
from .price_fetcher import PriceFetcher
from .database_helper import DatabaseHelper
from .alert_checker import AlertChecker
from .notifier import NotificationManager
from .schedule_manager import ScheduleManager, TradingSchedule
from ..utils.logger import get_logger

logger = get_logger('monitor')


class RealtimeMonitor:
    """实时监控主类"""
    
    def __init__(self, config_file: str = None):
        """
        初始化实时监控器
        
        Args:
            config_file: 配置文件路径
        """
        self._setup_logging()
        
        logger.info("开始初始化实时监控器...")
        try:    
            # 加载配置
            self.config_manager = ConfigManager(config_file)
            self.config = self._get_merged_config()
            
            # 初始化各模块
            self.db_helper = None
            self.price_fetcher = None
            self.alert_checker = None
            self.notification_manager = None
            self.schedule_manager = None
            
            self._init_modules()
            
            # 状态变量
            self.is_running = False
            self.current_stock_pool = []
            self.today = date.today().isoformat()
            
            # 统计信息
            self.stats = {
                'cycles_completed': 0,
                'stocks_checked_total': 0,
                'alerts_triggered_total': 0,
                'notifications_sent_total': 0,
                'start_time': None,
                'last_cycle_time': None
            }
            
            logger.info("实时监控器初始化完成")

        except Exception as e:
            logger.error(f"实时监控器初始化失败: {e}", exc_info=True)
            raise
    
    def _setup_logging(self):
        """设置日志"""
        logger.setLevel(logging.DEBUG)  # 设置为DEBUG级别，确保所有日志都能输出
    
    def _get_merged_config(self) -> Dict:
        """获取合并后的配置"""
        config = {}
        
        # 合并各个部分的配置
        config.update(self.config_manager.get_monitor_config())
        config.update(self.config_manager.get_price_source_config())
        config.update(self.config_manager.get_notification_config())
        config.update(self.config_manager.get_database_config())
        
        return config
    
    def _init_modules(self):
        """初始化所有模块"""
        logger.info("初始化监控模块...")
        
        try:
            # 数据库助手
            self.db_helper = DatabaseHelper()
            logger.info("数据库助手初始化完成")
            
            # 价格获取器
            price_config = {
                'primary_source': self.config['primary_source'],
                'fallback_sources': self.config['fallback_sources'],
                'timeout': self.config['timeout'],
                'max_retries': self.config['max_retries'],
                'retry_delay': self.config['retry_delay']
            }
            self.price_fetcher = PriceFetcher(price_config)
            logger.info(f"价格获取器初始化完成，主数据源: {self.config['primary_source']}")
            
            # 警报检查器
            alert_config = {
                'alert_threshold_ma5': self.config['alert_threshold_ma5'],
                'alert_threshold_ma10': self.config['alert_threshold_ma10']
            }
            self.alert_checker = AlertChecker(alert_config)
            logger.info(f"警报检查器初始化完成，阈值: MA5×{self.config['alert_threshold_ma5']}, MA10×{self.config['alert_threshold_ma10']}")
            
            # 通知管理器
            notification_config = {
                'email_enabled': self.config['email_enabled'],
                'smtp_server': self.config['smtp_server'],
                'smtp_port': self.config['smtp_port'],
                'smtp_username': self.config['smtp_username'],
                'smtp_password': self.config['smtp_password'],
                'from_email': self.config['from_email'],
                'to_emails': self.config['to_emails'],
                'email_subject': self.config['email_subject'],
                'wechat_enabled': self.config['wechat_enabled'],
                'wechat_type': self.config['wechat_type'],
                'server_chan_sendkey': self.config['server_chan_sendkey'],
                'wecom_webhook': self.config['wecom_webhook']
            }
            self.notification_manager = NotificationManager(notification_config)
            logger.info("通知管理器初始化完成")
            
            # 调度管理器
            schedule_config = {
                'interval': self.config['interval'],
                'trade_start_am': self.config['trade_start_am'],
                'trade_end_am': self.config['trade_end_am'],
                'trade_start_pm': self.config['trade_start_pm'],
                'trade_end_pm': self.config['trade_end_pm']
            }
            self.schedule_manager = ScheduleManager(schedule_config)
            
            # 设置调度器回调
            self.schedule_manager.on_trading_start = self._on_trading_start
            self.schedule_manager.on_trading_end = self._on_trading_end
            self.schedule_manager.on_monitor_cycle = self._monitor_cycle
            
            logger.info("调度管理器初始化完成")
            
        except Exception as e:
            logger.error(f"初始化模块失败: {e}")
            raise
    
    def _on_trading_start(self):
        """交易开始回调"""
        logger.info("交易时间开始，重新加载股票池")
        self._load_stock_pool()
        
        # 记录日志
        self.db_helper.log_monitor_event(
            level='INFO',
            message='交易时间开始',
            check_type='trading_start'
        )
    
    def _on_trading_end(self):
        """交易结束回调"""
        logger.info("交易时间结束")
        
        # 记录日志
        self.db_helper.log_monitor_event(
            level='INFO',
            message='交易时间结束',
            check_type='trading_end'
        )
        
        # 清理旧的日志
        self.db_helper.cleanup_old_logs(days_to_keep=30)
    
    def _load_stock_pool(self):
        """加载股票池"""
        try:
            max_pool_size = self.config['max_pool_size']
            self.current_stock_pool = self.db_helper.get_today_stock_pool(max_pool_size)
            
            logger.info(f"股票池加载完成，共 {len(self.current_stock_pool)} 只股票")
            
            # 记录到日志表
            self.db_helper.log_monitor_event(
                level='INFO',
                message=f'加载股票池，共 {len(self.current_stock_pool)} 只股票',
                check_type='stock_pool_load',
                details=','.join([s['code'] for s in self.current_stock_pool[:5]])  # 记录前5只股票
            )
            
        except Exception as e:
            logger.error(f"加载股票池失败: {e}")
            self.current_stock_pool = []
    
    def _monitor_cycle(self):
        """监控周期执行"""
        cycle_start = datetime.now()
        logger.info(f"开始监控周期 #{self.stats['cycles_completed'] + 1}")
        
        try:
            # 检查是否需要重新加载股票池（每天第一次运行或股票池为空）
            if not self.current_stock_pool:
                self._load_stock_pool()
            
            # 获取实时价格
            stock_codes = [stock['code'] for stock in self.current_stock_pool]
            logger.debug(f"获取 {len(stock_codes)} 只股票的实时价格...")
            
            realtime_prices = self.price_fetcher.get_batch_prices(stock_codes)
            
            # 检查警报
            logger.debug("检查价格警报...")
            triggered_alerts = self.alert_checker.check_batch_alerts(
                self.current_stock_pool, 
                realtime_prices
            )
            
            # 处理触发的警报
            alerts_sent = 0
            for alert_data in triggered_alerts:
                stock_code = alert_data['stock_code']
                alert_type = alert_data['alert_type']
                
                # 检查今天是否已经发送过通知
                already_notified = self.db_helper.check_already_notified_today(
                    stock_code, 
                    alert_type
                )
                
                if not already_notified:
                    # 发送通知
                    logger.info(f"发送通知: {stock_code} - {alert_type}")
                    
                    # 添加额外数据
                    alert_data['alert_date'] = date.today().isoformat()
                    
                    # 发送通知
                    notification_sent = self.notification_manager.send_alert(alert_data)
                    
                    if notification_sent:
                        alerts_sent += 1
                        self.stats['notifications_sent_total'] += 1
                        
                         # 记录到数据库
                        notification_record = {
                                                    'stock_code': stock_code,
                                                    'stock_name': alert_data.get('stock_name'),
                                                    'alert_date': alert_data['alert_date'],
                                                    'alert_type': alert_type,
                                                    'trigger_price': alert_data.get('trigger_price'),
                                                    'current_price': alert_data.get('current_price'),
                                                    'daily_ma5': alert_data.get('daily_ma5'),
                                                    'break_pct': alert_data.get('break_pct'),
                                                    'total_score': alert_data.get('total_score'),
                                                    'low_date': alert_data.get('low_date'),
                                                    'notified_via': alert_data.get('notified_via', 'unknown'),
                                                    'notes': alert_data.get('alert_reason', '')
                                                }
                        
                        self.db_helper.record_notification(notification_record)
                        
                        # 记录日志
                        self.db_helper.log_monitor_event(
                            level='INFO',
                            message=f'发送警报通知: {stock_code} - {alert_type}',
                            stock_code=stock_code,
                            check_type='alert_sent',
                            details=f"触发价格: {alert_data.get('trigger_price')}, 当前价格: {alert_data.get('current_price')}"
                        )
                    else:
                        logger.error(f"发送通知失败: {stock_code}")
                        self.db_helper.log_monitor_event(
                            level='ERROR',
                            message=f'发送通知失败: {stock_code}',
                            stock_code=stock_code,
                            check_type='alert_failed'
                        )
                else:
                    logger.debug(f"今日已通知过 {stock_code} 的 {alert_type} 警报，跳过")
            
            # 更新统计
            self.stats['cycles_completed'] += 1
            self.stats['stocks_checked_total'] += len(self.current_stock_pool)
            self.stats['alerts_triggered_total'] += len(triggered_alerts)
            self.stats['last_cycle_time'] = datetime.now()
            
            # 计算周期耗时
            cycle_duration = (datetime.now() - cycle_start).total_seconds()
            
            logger.info(f"监控周期完成: "
                       f"检查 {len(self.current_stock_pool)} 只股票, "
                       f"触发 {len(triggered_alerts)} 个警报, "
                       f"发送 {alerts_sent} 个通知, "
                       f"耗时 {cycle_duration:.2f} 秒")
            
            # 记录周期日志
            self.db_helper.log_monitor_event(
                level='INFO',
                message=f'监控周期完成: 检查{len(self.current_stock_pool)}只股票，触发{len(triggered_alerts)}个警报',
                check_type='cycle_complete',
                details=f"耗时: {cycle_duration:.2f}秒, 发送通知: {alerts_sent}"
            )
            
        except Exception as e:
            logger.error(f"监控周期执行失败: {e}", exc_info=True)
            
            # 记录错误日志
            self.db_helper.log_monitor_event(
                level='ERROR',
                message=f'监控周期失败: {str(e)}',
                check_type='cycle_failed'
            )
    
    def start(self):
        """启动监控"""
        if self.is_running:
            logger.warning("监控已经在运行")
            return
        
        logger.info("启动实时监控...")
        self.is_running = True
        self.stats['start_time'] = datetime.now()
        
        # 验证配置
        errors = self.config_manager.validate_config()
        if errors:
            logger.error("配置验证失败:")
            for error in errors:
                logger.error(f"  - {error}")
            logger.error("请修正配置后再启动监控")
            return
        
        # 记录启动日志
        self.db_helper.log_monitor_event(
            level='INFO',
            message='监控系统启动',
            check_type='system_start'
        )
        
        # 初始加载股票池
        self._load_stock_pool()
        
        # 启动调度管理器
        self.schedule_manager.start()
        
        logger.info("实时监控已启动")
    
    def stop(self):
        """停止监控"""
        if not self.is_running:
            return
        
        logger.info("停止实时监控...")
        
        # 停止调度管理器
        self.schedule_manager.stop()
        
        # 更新状态
        self.is_running = False
        
        # 记录停止日志
        self.db_helper.log_monitor_event(
            level='INFO',
            message='监控系统停止',
            check_type='system_stop'
        )
        
        logger.info("实时监控已停止")
    
    def pause(self):
        """暂停监控"""
        if not self.is_running:
            return
        
        self.schedule_manager.pause()
        logger.info("监控已暂停")
    
    def resume(self):
        """恢复监控"""
        if not self.is_running:
            return
        
        self.schedule_manager.resume()
        logger.info("监控已恢复")
    
    def get_status(self) -> Dict:
        """获取监控状态"""
        if not self.schedule_manager:
            return {'error': '调度管理器未初始化'}
        
        # 基础状态
        status = {
            'is_running': self.is_running,
            'start_time': self.stats['start_time'],
            'today': self.today,
            'stock_pool_size': len(self.current_stock_pool),
            'statistics': self.get_statistics()
        }
        
        # 添加调度器状态
        schedule_status = self.schedule_manager.get_status()
        status.update(schedule_status)
        
        # 添加各模块统计
        status['modules'] = {
            'price_fetcher': self.price_fetcher.get_stats() if self.price_fetcher else None,
            'alert_checker': self.alert_checker.get_stats() if self.alert_checker else None,
            'notification_manager': self.notification_manager.get_stats() if self.notification_manager else None
        }
        
        return status
    
    def get_statistics(self) -> Dict:
        """获取统计信息"""
        uptime = None
        if self.stats['start_time']:
            uptime = (datetime.now() - self.stats['start_time']).total_seconds()
        
        cycles_per_hour = 0
        if uptime and uptime > 0:
            cycles_per_hour = self.stats['cycles_completed'] / (uptime / 3600)
        
        return {
            'cycles_completed': self.stats['cycles_completed'],
            'stocks_checked_total': self.stats['stocks_checked_total'],
            'alerts_triggered_total': self.stats['alerts_triggered_total'],
            'notifications_sent_total': self.stats['notifications_sent_total'],
            'start_time': self.stats['start_time'],
            'last_cycle_time': self.stats['last_cycle_time'],
            'uptime_seconds': uptime,
            'cycles_per_hour': round(cycles_per_hour, 2),
            'alerts_per_cycle': round(self.stats['alerts_triggered_total'] / self.stats['cycles_completed'], 2) 
                if self.stats['cycles_completed'] > 0 else 0
        }
    
    def run_interactive(self):
        """交互式运行模式"""
        print("=" * 60)
        print("Baostock-data 股票价格监控系统")
        print("=" * 60)
        
        # 显示配置摘要
        print("\n配置摘要:")
        print(f"  监控间隔: {self.config['interval']} 秒")
        print(f"  最大股票池: {self.config['max_pool_size']} 只")
        print(f"  警报阈值: MA5×{self.config['alert_threshold_ma5']}, MA10×{self.config['alert_threshold_ma10']}")
        print(f"  邮件通知: {'已启用' if self.config['email_enabled'] else '未启用'}")
        print(f"  微信通知: {'已启用' if self.config['wechat_enabled'] else '未启用'}")
        
        # 显示交易时间
        schedule = TradingSchedule(self.config)
        current_time = datetime.now()
        is_trading = schedule.is_trading_time(current_time)
        next_time, status = schedule.next_trading_time(current_time)
        
        print(f"\n当前状态: {'交易时间' if is_trading else '非交易时间'}")
        print(f"  当前时间: {current_time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"  状态: {status}")
        print(f"  下一个交易时间: {next_time.strftime('%Y-%m-%d %H:%M:%S')}")
        
        # 显示股票池
        print(f"\n今日股票池: {len(self.current_stock_pool)} 只股票")
        if self.current_stock_pool:
            for i, stock in enumerate(self.current_stock_pool[:5], 1):  # 显示前5只
                print(f"  {i}. {stock['stock_name']} ({stock['code']})")
            if len(self.current_stock_pool) > 5:
                print(f"  ... 还有 {len(self.current_stock_pool) - 5} 只")
        
        print("\n" + "=" * 60)
        
        # 交互式命令
        while True:
            try:
                print("\n命令: [s]tart启动 [p]ause暂停 [r]esume恢复 [t]est测试 [q]uit退出")
                cmd = input("请输入命令: ").strip().lower()
                
                if cmd == 's' or cmd == 'start':
                    if not self.is_running:
                        print("启动监控...")
                        self.start()
                        print("监控已启动，按 Ctrl+C 停止")
                        
                        # 等待监控运行
                        try:
                            while self.is_running:
                                time.sleep(1)
                        except KeyboardInterrupt:
                            print("\n收到停止信号...")
                            self.stop()
                    else:
                        print("监控已经在运行")
                
                elif cmd == 'p' or cmd == 'pause':
                    self.pause()
                    print("监控已暂停")
                
                elif cmd == 'r' or cmd == 'resume':
                    self.resume()
                    print("监控已恢复")
                
                elif cmd == 't' or cmd == 'test':
                    self._run_test()
                
                elif cmd == 'q' or cmd == 'quit':
                    if self.is_running:
                        print("正在停止监控...")
                        self.stop()
                    print("退出程序")
                    break
                
                elif cmd == 'status':
                    status = self.get_status()
                    print("\n系统状态:")
                    for key, value in status.items():
                        if key != 'modules':
                            print(f"  {key}: {value}")
                
                else:
                    print("未知命令")
            
            except KeyboardInterrupt:
                print("\n收到中断信号")
                if self.is_running:
                    self.stop()
                break
            
            except Exception as e:
                print(f"命令执行错误: {e}")
    
    def _run_test(self):
        """运行测试"""
        print("\n运行系统测试...")
        
        # 测试数据库连接
        try:
            stock_pool = self.db_helper.get_today_stock_pool(5)
            print(f"  ✓ 数据库连接正常，获取到 {len(stock_pool)} 只测试股票")
        except Exception as e:
            print(f"  ✗ 数据库连接失败: {e}")
        
        # 测试价格获取
        if stock_pool:
            test_stock = stock_pool[0]
            try:
                price_data = self.price_fetcher.get_realtime_price(test_stock['code'])
                if price_data:
                    print(f"  ✓ 价格获取正常: {test_stock['code']} = {price_data.get('current')}")
                else:
                    print(f"  ✗ 价格获取失败: {test_stock['code']}")
            except Exception as e:
                print(f"  ✗ 价格获取异常: {e}")
        
        # 测试通知
        print("  i 通知测试请在实际监控中查看")
        
        print("测试完成")


# 主函数
def main():
    """主函数"""
    # 创建监控器
    monitor = RealtimeMonitor()
    
    # 检查命令行参数

    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        
        if command == 'start':
            # 后台运行模式
            print("启动后台监控...")
            monitor.start()
            
            try:
                # 保持程序运行
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                print("\n停止监控...")
                monitor.stop()
        
        elif command == 'test':
            # 测试模式
            monitor._run_test()
        
        elif command == 'status':
            # 状态查看
            status = monitor.get_status()
            print(json.dumps(status, indent=2, default=str))
        
        else:
            print(f"未知命令: {command}")
            print("可用命令: start, test, status")
    else:
        # 交互式模式
        monitor.run_interactive()


if __name__ == "__main__":
    main()
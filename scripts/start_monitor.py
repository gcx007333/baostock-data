# scripts/start_monitor.py
#!/usr/bin/env python3
"""
监控系统启动脚本
"""

import sys
import os
import logging
from pathlib import Path

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
sys.path.insert(0, project_root)

from src.monitor.realtime_monitor import RealtimeMonitor
from src.utils.logger import setup_logger

def main():
    """主函数"""
    # 设置日志
    logger = setup_logger(
        name='monitor',
        log_file='results/logs/monitor.log',
        level='INFO'
    )
    
    logger.info("=" * 60)
    logger.info("启动股票价格监控系统")
    logger.info("=" * 60)
    
    try:
        # 创建监控器
        monitor = RealtimeMonitor()
        
        # 检查命令行参数
        if len(sys.argv) > 1:
            command = sys.argv[1].lower()
            
            if command == 'start':
                # 后台运行模式
                logger.info("启动后台监控模式")
                monitor.start()
                
                try:
                    # 保持程序运行
                    import time
                    while monitor.is_running:
                        time.sleep(1)
                        
                        # 每10分钟记录一次状态
                        if int(time.time()) % 600 == 0:
                            stats = monitor.get_statistics()
                            logger.info(f"运行状态: {stats['cycles_completed']}周期, "
                                       f"{stats['alerts_triggered_total']}警报, "
                                       f"{stats['notifications_sent_total']}通知")
                
                except KeyboardInterrupt:
                    logger.info("收到停止信号")
                    monitor.stop()
                
                except Exception as e:
                    logger.error(f"运行异常: {e}", exc_info=True)
                    monitor.stop()
            
            elif command == 'interactive' or command == 'i':
                # 交互式模式
                logger.info("启动交互式模式")
                monitor.run_interactive()
            
            elif command == 'test':
                # 测试模式
                logger.info("运行系统测试")
                monitor._run_test()
            
            elif command == 'status':
                # 状态查看
                status = monitor.get_status()
                import json
                print(json.dumps(status, indent=2, default=str))
            
            elif command == 'help' or command == '--help' or command == '-h':
                print_help()
            
            else:
                logger.error(f"未知命令: {command}")
                print_help()
                return 1
        
        else:
            # 默认交互式模式
            logger.info("启动默认交互式模式")
            monitor.run_interactive()
        
        logger.info("监控系统正常退出")
        return 0
    
    except Exception as e:
        logger.error(f"监控系统启动失败: {e}", exc_info=True)
        return 1

def print_help():
    """打印帮助信息"""
    help_text = """
Baostock-data 股票价格监控系统

用法: python start_monitor.py [命令]

命令:
  start          启动后台监控模式
  interactive    启动交互式模式（默认）
  test           运行系统测试
  status         查看系统状态
  help           显示此帮助信息

示例:
  python start_monitor.py start         # 后台运行
  python start_monitor.py interactive   # 交互式运行
  python start_monitor.py test          # 运行测试
    """
    print(help_text)

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
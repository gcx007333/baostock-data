# scripts/download_kline.py
#!/usr/bin/env python3
"""
Baostock K线数据下载脚本 - 命令行入口点
"""

import sys
import os
import argparse
from datetime import datetime

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
sys.path.insert(0, project_root)

try:
    from src.data.data_downloader import BaoStockDownloader
    from src.data.database import BaoStockDatabase
    from src.utils.logger import logger
except ImportError as e:
    print(f"导入模块失败: {e}")
    print("请确保您已经安装了项目依赖并正确设置了Python路径")
    sys.exit(1)

def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description='Baostock K线数据下载工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  python scripts/download_kline.py --code sh.600000 --end-date 2024-12-31 --frequency d
  python scripts/download_kline.py --all-stocks --end-date 2024-12-31 --frequency d --mode incremental
  python scripts/download_kline.py --update-basic
        '''
    )
    
    parser.add_argument('--code', type=str, 
                       help='股票代码，如 sh.600000，不指定则下载所有股票')
    parser.add_argument('--start-date', type=str, default=None,
                       help='开始日期，格式：YYYY-MM-DD，增量下载时使用')
    parser.add_argument('--end-date', type=str, 
                       help='结束日期，格式：YYYY-MM-DD')
    parser.add_argument('--frequency', type=str, default='d',
                       choices=['d', 'w', 'm', '5', '15', '30', '60'],
                       help='K线频率：d=日线, w=周线, m=月线, 5=5分钟, 15=15分钟, 30=30分钟, 60=60分钟')
    parser.add_argument('--mode', type=str, default='initial',
                       choices=['initial', 'incremental'],
                       help='下载模式：initial=初期下载, incremental=增量下载')
    parser.add_argument('--all-stocks', action='store_true',
                       help='下载所有股票数据，忽略--code参数')
    parser.add_argument('--update-basic', action='store_true',
                       help='更新股票基本信息')
    parser.add_argument('--config', type=str, default='config.ini',
                       help='配置文件路径，默认: config.ini')
    
    # sys.argv = ['download_kline.py',  '--all-stocks', '--end-date', '2026-02-05', '--frequency', 'm', '--mode', 'incremental']
    
    return parser.parse_args()

def main():
    """主函数"""
    args = parse_args()
    
    # 检查参数
    if not args.update_basic and not args.end_date:
        logger.error("请指定结束日期（--end-date）或使用--update-basic更新股票基本信息")
        return
    
    if args.update_basic and args.all_stocks:
        logger.error("--update-basic和--all-stocks不能同时使用")
        return
    
    # 创建下载器和数据库
    db = BaoStockDatabase()
    downloader = BaoStockDownloader()
    downloader.set_database(db)  # 设置数据库实例
    
    try:
        # 登录
        if not downloader.login():
            logger.error("登录失败，程序退出")
            return
        
        # 更新股票基本信息
        if args.update_basic:
            logger.info("开始更新股票基本信息")
            basic_df = downloader.download_stock_basic()
            if not basic_df.empty:
                success = db.save_stock_basic(basic_df)
                if success:
                    logger.info(f"股票基本信息更新完成，共{len(basic_df)}条记录")
                else:
                    logger.error("股票基本信息保存失败")
            else:
                logger.warning("未获取到股票基本信息")
            return
        
        # 下载K线数据
        if args.all_stocks:
            # 下载所有股票
            logger.info(f"开始下载所有股票的{args.frequency}数据，模式：{args.mode}")
            success = downloader.download_all_stocks_kline(
                start_date=args.start_date,
                end_date=args.end_date,
                frequency=args.frequency,
                mode=args.mode,
                db=db  # 传递数据库实例
            )
            if success:
                logger.info("所有股票数据下载完成")
            else:
                logger.error("下载所有股票数据失败")
                
        elif args.code:
            # 下载单只股票
            logger.info(f"开始下载股票 {args.code} 的{args.frequency}数据")
            
            # 获取最新日期（如果是增量下载）
            latest_date = None
            latest_time = None
            if args.mode == 'incremental':
                latest_date, latest_time = db.get_latest_date(args.code, args.frequency)
                if latest_date:
                    logger.info(f"找到最新记录: {latest_date} {latest_time if latest_time else ''}")
                else:
                    logger.info("未找到历史记录，将进行初期下载")
            
            # 下载数据
            df = downloader.download_kline(
                code=args.code,
                start_date=args.start_date,
                end_date=args.end_date,
                frequency=args.frequency,
                mode=args.mode,
                latest_date=latest_date
            )
            
            # 保存数据
            if not df.empty:
                success = db.save_kline_data(df, args.code, args.frequency)
                if success:
                    logger.info(f"股票 {args.code} 数据保存成功，共{len(df)}条记录")
                else:
                    logger.error(f"股票 {args.code} 数据保存失败")
            else:
                logger.warning(f"股票 {args.code} 无新数据")
        else:
            logger.error("请指定股票代码（--code）或使用--all-stocks参数")
        
        logger.info("数据下载任务完成")
        
    except KeyboardInterrupt:
        logger.info("用户中断程序")
    except Exception as e:
        logger.error(f"程序异常: {str(e)}", exc_info=True)
    finally:
        # 登出
        downloader.logout()
        # 关闭数据库
        db.close()

if __name__ == "__main__":
    main()
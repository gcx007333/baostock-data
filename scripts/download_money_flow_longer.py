
#scripts/download_money_flow_longer.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
下载K线数据脚本 - 支持分组模式
详细日志通过logger写入文件，关键进度通过 [进度] 标记输出到控制台
"""

import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import argparse
from datetime import datetime, timedelta
import time
import configparser

from src.data.database import BaoStockDatabase
from src.data.data_downloader import BaoStockDownloader
from src.utils.logger import logger

def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(description='下载K线数据')
    
    parser.add_argument('--all-stocks', action='store_true', help='下载所有股票')
    parser.add_argument('--code', type=str, help='单只股票代码')
    parser.add_argument('--end-date', type=str, default=datetime.now().strftime('%Y-%m-%d'), 
                       help='结束日期，格式：YYYY-MM-DD')
    parser.add_argument('--start-date', type=str, default=None,
                       help='开始日期，格式：YYYY-MM-DD')
    parser.add_argument('--frequency', type=str, default='d', 
                       choices=['d', 'w', 'm', '5', '15', '30', '60'],
                       help='频率：d=日线, w=周线, m=月线, 5=5分钟, 15=15分钟, 30=30分钟, 60=60分钟')
    parser.add_argument('--mode', type=str, default='incremental',
                       choices=['initial', 'incremental'],
                       help='下载模式：initial=全量, incremental=增量')
    
    parser.add_argument('--stock-file', type=str, help='包含股票代码的文件，每行一个代码')
    parser.add_argument('--group-index', type=int, default=0, help='当前组索引')
    parser.add_argument('--total-groups', type=int, default=1, help='总组数')
    parser.add_argument('--single-window', action='store_true', help=argparse.SUPPRESS)
    
    return parser.parse_args()

def load_stocks_from_file(file_path):
    """从文件加载股票列表"""
    stocks = []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                code = line.strip()
                if code and not code.startswith('#'):
                    stocks.append(code)
        logger.info(f"从文件 {file_path} 加载了 {len(stocks)} 只股票")
        if stocks:
            logger.info(f"股票范围: {stocks[0]} 到 {stocks[-1]}")
    except Exception as e:
        logger.error(f"加载股票文件失败: {e}")
    return stocks

def get_stock_batches(stocks, batch_size=50):
    """将股票列表分批"""
    for i in range(0, len(stocks), batch_size):
        yield stocks[i:i + batch_size]

def download_stock_batch(downloader, db, stock_batch, end_date, frequency, mode, start_date, batch_id, total_stocks, processed_before_batch):
    """下载一批股票"""
    success_count = 0
    fail_count = 0
    skip_count = 0

    logger.info(f"[批{batch_id}] 开始处理 {len(stock_batch)} 只股票")

    for idx, code in enumerate(stock_batch):
        try:
            latest_date = None
            if mode == 'incremental' and not start_date:
                latest_date, _ = db.get_latest_date(code, frequency)
                if latest_date:
                    logger.debug(f"[批{batch_id}] {code} 最新数据: {latest_date}")

            df = downloader.download_kline(
                code=code,
                end_date=end_date,
                frequency=frequency,
                mode=mode,
                latest_date=latest_date,
                start_date=start_date
            )

            if df is not None and not df.empty:
                if db.save_kline_data(df, code, frequency):
                    success_count += 1
                else:
                    fail_count += 1
            else:
                skip_count += 1

            # ✅ 每10只输出一次进度（[进度] 标记，会显示在控制台）
            if (idx + 1) % 10 == 0 or (idx + 1) == len(stock_batch):
                current_total = processed_before_batch + success_count + fail_count + skip_count
                progress_percent = (current_total / total_stocks) * 100
                
                group_idx = os.environ.get('BAOSTOCK_GROUP_INDEX', '?')
                
                # [进度] 标记的行会被父进程输出到控制台
                print(f"[进度] {current_total}/{total_stocks} ({progress_percent:.1f}%) | "
                      f"本批:{idx+1}/{len(stock_batch)} | "
                      f"成功:{success_count} 失败:{fail_count} 跳过:{skip_count}", flush=True)
                
                # logger.info 写入详细日志文件
                logger.info(f"[批{batch_id}] 进度: {current_total}/{total_stocks} ({progress_percent:.1f}%), "
                          f"成功:{success_count}, 失败:{fail_count}, 跳过:{skip_count}")

            time.sleep(0.1)

        except Exception as e:
            fail_count += 1
            logger.error(f"[批{batch_id}] {code} 异常: {e}")

    logger.info(f"[批{batch_id}] 完成: 成功={success_count}, 失败={fail_count}, 跳过={skip_count}")
    return success_count, fail_count, skip_count

def main():
    args = parse_args()
    
    pid = os.getpid()
    group_idx = args.group_index
    total_groups = args.total_groups
    
    if 'BAOSTOCK_GROUP_INDEX' not in os.environ:
        os.environ['BAOSTOCK_GROUP_INDEX'] = str(group_idx)
    
    from src.utils.logger import get_logger
    logger = get_logger(process_safe=True)
    
    # ✅ 启动信息（logger写入文件，print [进度] 显示在控制台）
    logger.info(f"进程 {pid} 启动 - 组 {group_idx}/{total_groups}")
    print(f"[进度] 进程 {pid} 启动 - 组 {group_idx}/{total_groups}", flush=True)
    
    db = BaoStockDatabase()
    
    stocks = []
    if args.stock_file:
        stocks = load_stocks_from_file(args.stock_file)
        logger.info(f"使用文件模式: 从 {args.stock_file} 加载了 {len(stocks)} 只股票")
    elif args.all_stocks:
        stocks = db.get_all_stocks()
        logger.info(f"使用全量模式: 从数据库获取到 {len(stocks)} 只股票")
    elif args.code:
        stocks = [args.code]
        logger.info(f"使用单股票模式: {args.code}")
    else:
        logger.error("请指定 --code、--all-stocks 或 --stock-file")
        return
    
    if not stocks:
        logger.error("股票列表为空")
        return
    
    logger.info(f"进程 {pid} 最终需要处理 {len(stocks)} 只股票")
    
    # 显示股票范围
    if stocks:
        print(f"[进度] 股票范围: {stocks[0]} 到 {stocks[-1]}，共 {len(stocks)} 只", flush=True)
        logger.info(f"股票范围: {stocks[0]} 到 {stocks[-1]}，共 {len(stocks)} 只")
    
    downloader = BaoStockDownloader()
    downloader.set_database(db)
    
    try:
        if not downloader.login():
            logger.error("登录Baostock失败")
            return
        
        batch_size = 50
        total_batches = (len(stocks) + batch_size - 1) // batch_size
        
        logger.info(f"总共分为 {total_batches} 批，每批最多 {batch_size} 只")
        print(f"[进度] 共 {total_batches} 批，每批 {batch_size} 只", flush=True)
        
        total_success = 0
        total_fail = 0
        total_skip = 0
        processed_before_batch = 0
        
        for batch_idx, stock_batch in enumerate(get_stock_batches(stocks, batch_size)):
            logger.info(f"进程 {pid} 开始处理第 {batch_idx+1}/{total_batches} 批")
            
            success, fail, skip = download_stock_batch(
                downloader, db, stock_batch, 
                args.end_date, args.frequency, args.mode, args.start_date,
                f"{group_idx}-{batch_idx}",
                total_stocks=len(stocks),
                processed_before_batch=processed_before_batch
            )
            
            total_success += success
            total_fail += fail
            total_skip += skip
            processed_before_batch += len(stock_batch)
            
            # 每批完成后的累计统计
            logger.info(f"进程 {pid} 完成第 {batch_idx+1}/{total_batches} 批, "
                       f"累计: 成功={total_success}, 失败={total_fail}, 跳过={total_skip}")
            
            time.sleep(1)
        
        # ✅ 最终完成
        final_msg = (f"进程 {pid} 完成! "
                    f"成功:{total_success} 失败:{total_fail} 跳过:{total_skip}")
        print(f"[进度] {final_msg}", flush=True)
        logger.info(final_msg)
        
    finally:
        downloader.logout()
        db.close()

if __name__ == '__main__':
    main()
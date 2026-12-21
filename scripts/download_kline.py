#scripts/download_kline.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
下载K线数据脚本 - 支持分组模式
详细日志通过logger写入文件，进度通过 [PROGRESS] 标记
"""

import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import argparse
from datetime import datetime, timedelta
import time

from src.data.database import BaoStockDatabase
from src.data.data_downloader import BaoStockDownloader
from src.utils.logger import logger

def parse_args():
    parser = argparse.ArgumentParser(description='下载K线数据')
    parser.add_argument('--all-stocks', action='store_true')
    parser.add_argument('--code', type=str)
    parser.add_argument('--end-date', type=str, default=datetime.now().strftime('%Y-%m-%d'))
    parser.add_argument('--start-date', type=str, default=None)
    parser.add_argument('--frequency', type=str, default='d',
                       choices=['d', 'w', 'm', '5', '15', '30', '60'])
    parser.add_argument('--mode', type=str, default='incremental',
                       choices=['initial', 'incremental'])
    parser.add_argument('--stock-file', type=str)
    parser.add_argument('--group-index', type=int, default=0)
    parser.add_argument('--total-groups', type=int, default=1)
    parser.add_argument('--single-window', action='store_true', help=argparse.SUPPRESS)
    return parser.parse_args()

def load_stocks_from_file(file_path):
    stocks = []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                code = line.strip()
                if code and not code.startswith('#'):
                    stocks.append(code)
        logger.info(f"从文件加载了 {len(stocks)} 只股票")
    except Exception as e:
        logger.error(f"加载股票文件失败: {e}")
    return stocks

def get_stock_batches(stocks, batch_size=50):
    for i in range(0, len(stocks), batch_size):
        yield stocks[i:i + batch_size]

def download_stock_batch(downloader, db, stock_batch, end_date, frequency, mode, start_date,
                         batch_id, total_stocks, processed_before_batch, is_WeeklyClose=False, is_MonthlyClose=False):

    success_count = 0
    fail_count = 0
    skip_count = 0

    logger.info(f"[批{batch_id}] 开始处理 {len(stock_batch)} 只股票")

    for idx, code in enumerate(stock_batch):
        try:
            latest_date = None
            if mode == 'incremental' and not start_date:
                latest_date, _ = db.get_latest_date(code, frequency)

            df = downloader.download_kline(
                code=code, end_date=end_date, frequency=frequency,
                mode=mode, latest_date=latest_date, start_date=start_date, is_WeeklyClose=is_WeeklyClose, is_MonthlyClose=is_MonthlyClose
            )

            if df is not None and not df.empty:
                if db.save_kline_data(df, code, frequency):
                    success_count += 1
                else:
                    fail_count += 1
            else:
                skip_count += 1

            if (idx + 1) % 10 == 0 or (idx + 1) == len(stock_batch):
                current_total = processed_before_batch + success_count + fail_count + skip_count
                progress_percent = (current_total / total_stocks) * 100
                
                logger.info(f"[批{batch_id}] {current_total}/{total_stocks} ({progress_percent:.1f}%) "
                           f"成功:{success_count} 失败:{fail_count} 跳过:{skip_count}")
                
                # [PROGRESS] 标记，父进程从日志文件解析
                print(f"[PROGRESS] {current_total}/{total_stocks} ({progress_percent:.1f}%)", flush=True)

            # time.sleep(0.1)

        except Exception as e:
            fail_count += 1
            logger.error(f"[批{batch_id}] {code} 异常: {e}")

    logger.info(f"[批{batch_id}] 完成: 成功={success_count} 失败={fail_count} 跳过={skip_count}")
    return success_count, fail_count, skip_count

def main():
    args = parse_args()
    
    pid = os.getpid()
    group_idx = args.group_index
    
    if 'BAOSTOCK_GROUP_INDEX' not in os.environ:
        os.environ['BAOSTOCK_GROUP_INDEX'] = str(group_idx)
    
    from src.utils.logger import get_logger
    logger = get_logger(process_safe=True)
    
    logger.info(f"进程 {pid} 启动 - 组 {group_idx}/{args.total_groups}")
    
    db = BaoStockDatabase()
    
    stocks = []
    if args.stock_file:
        stocks = load_stocks_from_file(args.stock_file)
    elif args.all_stocks:
        stocks = db.get_all_stocks()
    elif args.code:
        stocks = [args.code]
    else:
        logger.error("请指定 --code、--all-stocks 或 --stock-file")
        return
    
    if not stocks:
        logger.error("股票列表为空")
        return
    

    downloader = BaoStockDownloader()
    downloader.set_database(db)
    if not downloader.login():
        logger.error("登录Baostock失败")
        return
    fields = downloader._get_fields_by_frequency(args.frequency)
    if not args.end_date:
        end_date = datetime.now().strftime('%Y-%m-%d')
    else:
        end_date = args.end_date

    logger.info(f"共 {len(stocks)} 只: {stocks[0]} ~ {stocks[-1]}")
  
    try:
        
        batch_size = 50
        total_batches = (len(stocks) + batch_size - 1) // batch_size
        logger.info(f"共 {total_batches} 批，每批 {batch_size} 只")
        
        total_success = 0
        total_fail = 0
        total_skip = 0
        processed = 0
        import baostock as bs
        rs = bs.query_history_k_data_plus(
            code='sh.000001',
            fields=fields,
            start_date=end_date,
            end_date=end_date,
            frequency=args.frequency,
            adjustflag='3'
        )

        is_WeeklyClose = False
        is_MonthlyClose = False   
        if rs.error_code == '0':
            data_list = []
            while rs.next():
                data_list.append(rs.get_row_data())
            
            if data_list:      
                if args.frequency == 'w':
                    is_WeeklyClose = True       
                if args.frequency == 'm':
                    is_MonthlyClose = True 

        logger.info(f"是否月末is_MonthlyClose={is_MonthlyClose}, 是否周末is_WeeklyClose={is_WeeklyClose}")          
        
        for batch_idx, stock_batch in enumerate(get_stock_batches(stocks, batch_size)):
            logger.info(f"开始第 {batch_idx+1}/{total_batches} 批")
            
            success, fail, skip = download_stock_batch(
                downloader, db, stock_batch,
                args.end_date, args.frequency, args.mode, args.start_date,
                f"{group_idx}-{batch_idx}",
                total_stocks=len(stocks),
                processed_before_batch=processed,
                is_WeeklyClose=is_WeeklyClose,
                is_MonthlyClose=is_MonthlyClose
            )
            
            total_success += success
            total_fail += fail
            total_skip += skip
            processed += len(stock_batch)
            
            #time.sleep(1)
        
        logger.info(f"完成! 成功:{total_success} 失败:{total_fail} 跳过:{total_skip}")
        print(f"[PROGRESS] {len(stocks)}/{len(stocks)} (100.0%)", flush=True)
        
    finally:
        downloader.logout()
        db.close()

if __name__ == '__main__':
    main()
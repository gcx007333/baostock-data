#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
指标更新脚本（支持多进程并行，Ctrl+C 可终止）
"""

import argparse
import logging
import multiprocessing
from multiprocessing import Pool
import signal
import sys
import os
from tqdm import tqdm

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.indicators import IndicatorsCalculator, DEFAULT_MA_WINDOWS, DEFAULT_RSI_PERIODS

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - [%(processName)s] - %(message)s'
)
logger = logging.getLogger(__name__)


def _update_batch_worker(args_tuple):
    """
    每个子进程执行：创建独立数据库连接，更新一批股票
    忽略 SIGINT，由主进程统一管理
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # 子进程忽略 Ctrl+C
    
    batch_index, stocks, frequency, indicator, start_date, windows, total_batches = args_tuple

    calc = IndicatorsCalculator()
    table_name = calc.db.get_table_name(frequency)
    updated = 0
    success = 0
    fail = 0

    try:
        pbar = tqdm(
            stocks,
            desc=f"P{batch_index+1}/{total_batches} {frequency}-{indicator}",
            position=batch_index,
            leave=True,
            unit="stock"
        )

        if indicator == 'ma':
            # MA指标：周线特殊处理，日线/月线使用批量方法
            if frequency == 'w':
                for code in pbar:
                    try:
                        if calc.update_stock_ma(code, frequency, windows or DEFAULT_MA_WINDOWS, use_gpu=False, start_date=start_date):
                            success += 1
                            updated += 1
                        else:
                            fail += 1
                    except Exception as e:
                        fail += 1
                        logger.error(f"P{batch_index+1}: 股票{code}失败: {str(e)}")
                    pbar.set_postfix({"成功": success, "失败": fail})
            else:
                for code in pbar:
                    try:
                        if calc.update_stock_ma(code, frequency, windows or DEFAULT_MA_WINDOWS, use_gpu=False, start_date=start_date):
                            success += 1
                            updated += 1
                        else:
                            fail += 1
                    except Exception as e:
                        fail += 1
                        logger.error(f"P{batch_index+1}: 股票{code}失败: {str(e)}")
                    pbar.set_postfix({"成功": success, "失败": fail})

        elif indicator == 'macd':
            # MACD指标：简洁调用
            for code in pbar:
                try:
                    if calc.update_stock_macd(code, frequency, start_date=start_date):
                        success += 1
                        updated += 1
                    else:
                        fail += 1
                except Exception as e:
                    fail += 1
                    logger.error(f"P{batch_index+1}: 股票{code}失败: {str(e)}")
                pbar.set_postfix({"成功": success, "失败": fail})

        elif indicator == 'rsi':
            # RSI指标：和MACD一样的简洁调用
            for code in pbar:
                try:
                    if calc.update_stock_rsi(code, frequency, start_date=start_date):
                        success += 1
                        updated += 1
                    else:
                        fail += 1
                except Exception as e:
                    fail += 1
                    logger.error(f"P{batch_index+1}: 股票{code}失败: {str(e)}")
                pbar.set_postfix({"成功": success, "失败": fail})

        pbar.close()
        logger.debug(f"P{batch_index+1}: 完成 {success} 成功, {fail} 失败, {updated} 更新")
        return (batch_index, updated, success, fail)

    except Exception as e:
        logger.error(f"P{batch_index+1}: 批次处理失败: {str(e)}")
        return (batch_index, 0, 0, len(stocks))
    finally:
        try:
            calc.db.close()
        except:
            pass


def update_single_frequency(frequency, args):
    """支持多进程并行更新指标，Ctrl+C 可终止"""
    try:
        calc = IndicatorsCalculator()
        stocks = calc.db.get_all_stocks()
        calc.db.close()

        if not stocks:
            logger.info("没有股票需要更新")
            return (0, 0, 0)

        num_workers = getattr(args, 'workers', 1)
        num_workers = min(num_workers, len(stocks))

        # 并行数为 1 → 直接串行
        if num_workers <= 1:
            return _update_serial(frequency, args, stocks)

        # 计算每个批次的大小
        chunk_size = (len(stocks) + num_workers - 1) // num_workers

        batches = []
        for i in range(0, len(stocks), chunk_size):
            batches.append(stocks[i:i + chunk_size])

        logger.info(f"使用 {len(batches)} 个进程并行更新 {frequency} 线 {args.indicator}")
        logger.info("按 Ctrl+C 可终止所有进程")

        worker_args = [
            (i, batch, frequency, args.indicator, args.start_date,
             args.windows if hasattr(args, 'windows') else None, len(batches))
            for i, batch in enumerate(batches)
        ]

        # 信号处理：主进程处理 SIGINT，子进程忽略
        original_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
        
        try:
            with Pool(processes=len(batches)) as pool:
                signal.signal(signal.SIGINT, original_sigint)
                results = pool.map(_update_batch_worker, worker_args)
        except KeyboardInterrupt:
            logger.warning("收到 Ctrl+C，正在终止所有子进程...")
            pool.terminate()
            pool.join()
            logger.warning("所有子进程已终止")
            return (0, 1, 0)
        finally:
            signal.signal(signal.SIGINT, original_sigint)

        total_updated = sum(r[1] for r in results)
        total_success = sum(r[2] for r in results)
        total_fail = sum(r[3] for r in results)

        logger.info(f"并行更新完成: 成功 {total_success}, 失败 {total_fail}, 更新 {total_updated} 条记录")
        return (total_success, total_fail, total_updated)

    except Exception as e:
        logger.error(f"更新失败: {str(e)}")
        return (0, 1, 0)


def _update_serial(frequency, args, stocks):
    """原来的串行逻辑（workers=1 时调用）"""
    calculator = IndicatorsCalculator()
    try:
        if args.indicator == 'ma':
            success_count, fail_count, updates = calculator.batch_update_ma(
                frequency=frequency,
                window_sizes=getattr(args, 'windows', None),
                start_date=args.start_date
            )
            return success_count, fail_count, updates

        elif args.indicator == 'macd':
            success_count, fail_count, updates = calculator.batch_update_macd(
                frequency=frequency,
                start_date=args.start_date
            )
            return success_count, fail_count, updates

        elif args.indicator == 'rsi':
            success_count, fail_count, updates = calculator.batch_update_rsi(
                frequency=frequency,
                start_date=args.start_date
            )
            return success_count, fail_count, updates

    except Exception as e:
        logger.error(f"串行更新失败: {str(e)}")
        return (0, 1, 0)


def main():
    parser = argparse.ArgumentParser(description='更新股票技术指标')
    parser.add_argument('--frequency', '-f', required=True, choices=['d', 'w', 'm'],
                       help='K线频率: d=日线, w=周线, m=月线')
    parser.add_argument('--indicator', '-i', required=True, choices=['ma', 'macd', 'rsi'],
                       help='指标类型')
    parser.add_argument('--start-date', type=str, default=None,
                       help='起始日期 (YYYY-MM-DD)，不指定则增量更新')
    parser.add_argument('--workers', type=int, default=1,
                       help='并行进程数 (1=串行, 4=4进程并行)')

    args = parser.parse_args()

    logger.info("=" * 60)
    if args.start_date:
        logger.info(f"增量更新 {args.indicator.upper()} - {args.frequency}线")
        logger.info(f"起始日期: {args.start_date}")
    else:
        logger.info(f"增量更新 {args.indicator.upper()} - {args.frequency}线 (仅空值)")
    logger.info("=" * 60)

    success, fail, updates = update_single_frequency(args.frequency, args)

    logger.info("=" * 60)
    logger.info(f"完成 - 成功: {success}, 失败: {fail}, 更新记录: {updates}")
    logger.info("=" * 60)


if __name__ == '__main__':
    main()
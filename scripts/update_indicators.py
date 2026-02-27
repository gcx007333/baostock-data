#!/usr/bin/env python3
"""
更新技术指标脚本
支持均线(MA)、MACD和RSI指标，支持多K线串行更新（SQLite安全模式）
"""

import sys
import os
import argparse
import time
import gc

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
sys.path.insert(0, project_root)

try:
    from src.data.indicators import IndicatorsCalculator
    from src.utils.logger import logger
except ImportError as e:
    print(f"导入模块失败: {e}")
    print("请确保您已经安装了项目依赖并正确设置了Python路径")
    sys.exit(1)

def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description='更新技术指标工具（支持MA、MACD和RSI，多K线串行更新）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  # 日线RSI差分更新（最常用）
  python scripts/update_indicators.py --frequency d --indicator rsi --incremental
  
  # 更新所有频率的RSI（日线差分，周/月线全量）
  python scripts/update_indicators.py --all-frequencies --indicator rsi
  
  # 全量更新所有频率的MACD
  python scripts/update_indicators.py --all-frequencies --indicator macd --full
  
  # 更新日线和周线的均线
  python scripts/update_indicators.py --frequencies d,w --indicator ma
  
  # 查看所有指标状态
  python scripts/update_indicators.py --status
  
  # 指定RSI周期
  python scripts/update_indicators.py --frequency d --indicator rsi --rsi-periods 6,12,24
        '''
    )
    
    # 频率参数（互斥）
    freq_group = parser.add_mutually_exclusive_group()
    freq_group.add_argument('--frequency', type=str, default='d',
                          choices=['d', 'w', 'm'],
                          help='K线频率：d=日线, w=周线, m=月线（默认d）')
    freq_group.add_argument('--frequencies', type=str,
                          help='K线频率列表，用逗号分隔，如"d,w,m"')
    freq_group.add_argument('--all-frequencies', action='store_true',
                          help='更新所有频率（d,w,m）')
    
    parser.add_argument('--indicator', type=str, default='rsi',
                       choices=['ma', 'macd', 'rsi'],
                       help='要更新的指标（默认rsi）')
    parser.add_argument('--incremental', action='store_true',
                       help='使用差分更新（只更新缺失的）')
    parser.add_argument('--full', action='store_true',
                       help='使用全量更新（重新计算所有）')
    parser.add_argument('--batch-size', type=int, default=50,
                       help='批量处理大小，RSI默认50')
    parser.add_argument('--status', action='store_true',
                       help='查看指标计算状态')
    parser.add_argument('--rsi-periods', type=str, default='6,12,24',
                       help='RSI周期，用逗号分隔，如"6,12,24"')
    parser.add_argument('--ma-windows', type=str, default='5,10,20,30,60',
                       help='均线窗口，用逗号分隔，如"5,10,20,30,60"')
    parser.add_argument('--start-date', type=str,
                       help='MACD指标更新的起始日期（格式：YYYY-MM-DD）')
    parser.add_argument('--config', type=str, default='config.ini',
                       help='配置文件路径，默认: config.ini')
    
    return parser.parse_args()

def get_frequencies(args):
    """获取要更新的频率列表"""
    if args.all_frequencies:
        return ['d', 'w', 'm']
    elif args.frequencies:
        # 解析频率列表
        freq_map = {
            'd': 'd', '日线': 'd', 'daily': 'd',
            'w': 'w', '周线': 'w', 'weekly': 'w',
            'm': 'm', '月线': 'm', 'monthly': 'm'
        }
        frequencies = []
        for f in args.frequencies.split(','):
            f = f.strip().lower()
            if f in freq_map:
                frequencies.append(freq_map[f])
            else:
                logger.warning(f"忽略未知频率: {f}")
        return frequencies if frequencies else ['d']
    else:
        # 默认单频率
        return [args.frequency]

def parse_rsi_periods(rsi_periods_str):
    """解析RSI周期字符串"""
    if not rsi_periods_str:
        return [6, 12, 24]
    
    try:
        periods = [int(p.strip()) for p in rsi_periods_str.split(',')]
        return periods
    except:
        logger.warning(f"解析RSI周期失败，使用默认值: {rsi_periods_str}")
        return [6, 12, 24]

def parse_ma_windows(ma_windows_str):
    """解析均线窗口字符串"""
    if not ma_windows_str:
        return [5, 10, 20, 30, 60]
    
    try:
        windows = [int(w.strip()) for w in ma_windows_str.split(',')]
        return windows
    except:
        logger.warning(f"解析均线窗口失败，使用默认值: {ma_windows_str}")
        return [5, 10, 20, 30, 60]

def show_status(args):
    """显示所有频率的指标状态"""
    calculator = IndicatorsCalculator()
    
    frequencies = ['d', 'w', 'm']
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    
    print("\n" + "=" * 100)
    print("技术指标计算状态")
    print("=" * 100)
    
    # 表头
    print(f"{'频率':<6} {'指标':<8} {'总记录':<12} {'已完成':<12} {'未完成':<12} {'完成率':<8} {'股票数':<8}")
    print("-" * 100)
    
    for freq in frequencies:
        freq_name = frequency_names[freq]
        
        # 均线状态
        ma_status = calculator.get_indicators_status(freq)
        if ma_status:
            print(f"{freq_name:<6} {'MA':<8} "
                  f"{ma_status['total_records']:<12,} "
                  f"{ma_status['with_ma_records']:<12,} "
                  f"{ma_status['without_ma_records']:<12,} "
                  f"{ma_status['completion_rate']:<7.1f}% "
                  f"{ma_status['stock_count']:<8,}")
        
        # MACD状态
        macd_status = calculator.get_macd_status(freq)
        if macd_status:
            print(f"{freq_name:<6} {'MACD':<8} "
                  f"{macd_status['total_records']:<12,} "
                  f"{macd_status['with_macd_records']:<12,} "
                  f"{macd_status['without_macd_records']:<12,} "
                  f"{macd_status['completion_rate']:<7.1f}% "
                  f"{'N/A':<8}")
        
        # RSI状态
        rsi_status = calculator.get_rsi_status(freq)
        if rsi_status:
            print(f"{freq_name:<6} {'RSI':<8} "
                  f"{rsi_status['total_records']:<12,} "
                  f"{rsi_status['with_rsi_records']:<12,} "
                  f"{rsi_status['without_rsi_records']:<12,} "
                  f"{rsi_status['completion_rate']:<7.1f}% "
                  f"{'N/A':<8}")
        
        if freq != frequencies[-1]:
            print("-" * 100)
    
    print("=" * 100)
    calculator.close()

def update_single_frequency(frequency, args):
    """更新单个频率的指标"""
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    freq_name = frequency_names.get(frequency, frequency)
    
    # 确定更新模式
    if args.full:
        incremental = False
        mode_str = "全量"
    elif args.incremental:
        incremental = True
        mode_str = "差分"
    else:
        # 默认策略：日线用差分，周/月线用全量
        incremental = (frequency == 'd')
        mode_str = "差分" if incremental else "全量"
    
    logger.info(f"[{freq_name}] 开始更新{args.indicator.upper()}指标，使用{mode_str}模式")
    
    calculator = IndicatorsCalculator()
    start_time = time.time()
    
    try:
        if args.indicator == 'ma':
            ma_windows = parse_ma_windows(args.ma_windows)
            logger.info(f"[{freq_name}] 均线窗口: {ma_windows}")
            
            if incremental:
                # 均线差分更新
                success = calculator.incremental_update_ma_indicators(
                    frequency, ma_windows, use_gpu=True, batch_size=args.batch_size
                )
                success_count = 1 if success else 0
                fail_count = 0
                updates = 0
            else:
                # 均线全量更新
                success_count, fail_count = calculator.update_all_stocks_ma_indicators(
                    frequency, args.batch_size, ma_windows, use_gpu=True
                )
                updates = 0
            
        elif args.indicator == 'macd':
            if incremental:
                # MACD差分更新（通过start_date实现）
                success_count, fail_count = calculator.update_all_stocks_macd(
                    frequency, args.batch_size, args.start_date, use_gpu=True
                )
            else:
                # MACD全量更新
                success_count, fail_count = calculator.update_all_stocks_macd(
                    frequency, args.batch_size, None, use_gpu=True
                )
            updates = 0
            
        else:  # rsi
            rsi_periods = parse_rsi_periods(args.rsi_periods)
            logger.info(f"[{freq_name}] RSI周期: {rsi_periods}")
            
            # 调用批量RSI更新方法
            success_count, fail_count, updates = calculator.batch_update_rsi(
                frequency=frequency,
                batch_size=args.batch_size,
                periods=rsi_periods,
                incremental=incremental
            )
        
        elapsed = time.time() - start_time
        logger.info(f"[{freq_name}] 更新完成 - "
                   f"成功: {success_count}, 失败: {fail_count}, "
                   f"更新记录: {updates}, 耗时: {elapsed:.1f}秒")
        
        return {
            'frequency': frequency,
            'success': success_count,
            'fail': fail_count,
            'updates': updates,
            'time': elapsed
        }
        
    except Exception as e:
        logger.error(f"[{freq_name}] 更新失败: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return {
            'frequency': frequency,
            'success': 0,
            'fail': 0,
            'updates': 0,
            'time': time.time() - start_time,
            'error': str(e)
        }
    finally:
        calculator.close()

def update_frequencies(args):
    """更新多个频率的指标（安全串行执行）"""
    frequencies = get_frequencies(args)
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    
    if not frequencies:
        logger.error("没有指定有效的频率")
        return
    
    logger.info("=" * 80)
    logger.info(f"开始更新指标: {args.indicator.upper()}")
    logger.info(f"更新频率: {', '.join([frequency_names[f] for f in frequencies])}")
    
    if args.full:
        logger.info(f"更新模式: 全量更新")
    elif args.incremental:
        logger.info(f"更新模式: 差分更新")
    else:
        logger.info(f"更新模式: 智能策略（日线差分，周/月线全量）")
    
    logger.info(f"执行方式: 串行执行（SQLite安全模式）")
    logger.info("=" * 80)
    
    results = []
    total_start_time = time.time()
    
    # 串行更新各个频率，避免数据库锁
    for i, freq in enumerate(frequencies, 1):
        freq_name = frequency_names.get(freq, freq)
        logger.info(f"\n[{i}/{len(frequencies)}] 开始处理{freq_name}...")
        
        # 更新单个频率
        result = update_single_frequency(freq, args)
        results.append(result)
        
        # 强制垃圾回收，释放内存
        gc.collect()
        
        # 如果不是最后一个频率，显示进度
        if i < len(frequencies):
            elapsed = time.time() - total_start_time
            logger.info(f"当前进度: {i}/{len(frequencies)}，已用时间: {int(elapsed//60)}分{int(elapsed%60)}秒")
    
    # 汇总统计
    total_time = time.time() - total_start_time
    
    logger.info("\n" + "=" * 80)
    logger.info("更新汇总:")
    logger.info("-" * 60)
    
    total_success = 0
    total_fail = 0
    total_updates = 0
    
    for result in results:
        freq_name = frequency_names.get(result['frequency'], result['frequency'])
        if 'error' in result:
            logger.info(f"  {freq_name}: ❌ 失败 - {result['error']}")
        else:
            status = "✅" if result['success'] > 0 else "⚠️"
            logger.info(f"  {freq_name}: {status} 成功={result['success']}, "
                       f"失败={result['fail']}, 更新={result['updates']}, "
                       f"耗时={result['time']:.1f}秒")
            total_success += result['success']
            total_fail += result['fail']
            total_updates += result['updates']
    
    logger.info("-" * 60)
    logger.info(f"总计: 成功={total_success}, 失败={total_fail}, "
               f"更新记录={total_updates}")
    logger.info(f"总耗时: {int(total_time//60)}分{int(total_time%60)}秒")
    logger.info("=" * 80)

def main():
    """主函数"""
    args = parse_args()
    
    # 显示状态
    if args.status:
        show_status(args)
        return
    
    # 更新指标
    update_frequencies(args)

if __name__ == "__main__":
    main()
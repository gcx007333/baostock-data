#!/usr/bin/env python3
"""
更新技术指标脚本
支持均线(MA)和MACD指标
"""

import sys
import os
import argparse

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
        description='更新技术指标工具（支持MA和MACD）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  # 更新日线均线指标（默认5,10,25,30,50日均线）
  python scripts/update_indicators.py --frequency d --mode full --indicator ma
  
  # 更新日线指定均线（只计算5,10,25日均线）
  python scripts/update_indicators.py --frequency d --mode full --indicator ma --ma-windows 5,10,25
  
  # 更新周线MACD指标
  python scripts/update_indicators.py --frequency w --mode full --indicator macd
  
  # 查看指标状态
  python scripts/update_indicators.py --status
  
  # 批量更新所有频率的MACD指标
  python scripts/update_indicators.py --all-frequencies --indicator macd
        '''
    )
    
    parser.add_argument('--frequency', type=str, default='d',
                       choices=['d', 'w', 'm'],
                       help='K线频率：d=日线, w=周线, m=月线')
    parser.add_argument('--mode', type=str, default='incremental',
                       choices=['incremental', 'full', 'efficient', 'single'],
                       help='更新模式：incremental=增量, full=全量, efficient=高效(仅均线), single=单股票')
    parser.add_argument('--indicator', type=str, default='ma',
                       choices=['ma', 'macd'],
                       help='要更新的指标：ma=移动平均线, macd=MACD')
    parser.add_argument('--code', type=str,
                       help='股票代码（单股票模式使用），如 sh.600000')
    parser.add_argument('--all-frequencies', action='store_true',
                       help='更新所有频率的指标')
    parser.add_argument('--status', action='store_true',
                       help='查看指标计算状态')
    parser.add_argument('--start-date', type=str,
                       help='MACD指标更新的起始日期（格式：YYYY-MM-DD），只更新该日期及之后的数据')
    parser.add_argument('--batch-size', type=int, default=100,
                       help='批量处理大小，默认100')
    parser.add_argument('--ma-windows', type=str, default='5,10,25,30,50',
                       help='均线窗口，用逗号分隔，如"5,10,25,30,50"，默认全量')
    parser.add_argument('--config', type=str, default='config.ini',
                       help='配置文件路径，默认: config.ini')
    
    return parser.parse_args()

def parse_ma_windows(ma_windows_str):
    """解析均线窗口字符串"""
    if not ma_windows_str:
        return [5, 10, 25, 30, 50]
    
    try:
        windows = [int(w.strip()) for w in ma_windows_str.split(',')]
        return windows
    except:
        logger.warning(f"解析均线窗口失败，使用默认值: {ma_windows_str}")
        return [5, 10, 25, 30, 50]

def show_status(args):
    """显示指标状态"""
    calculator = IndicatorsCalculator()
    
    frequencies = ['d', 'w', 'm']
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    
    print("\n" + "="*80)
    print("技术指标计算状态")
    print("="*80)
    
    if args.indicator == 'ma':
        # 显示均线状态
        for freq in frequencies:
            status = calculator.get_indicators_status(freq)
            if status:
                print(f"\n{frequency_names[freq]}均线指标状态:")
                print(f"  股票数量: {status['stock_count']}")
                print(f"  总记录数: {status['total_records']:,}")
                print(f"  已计算均线: {status['with_ma_records']:,}")
                print(f"  未计算均线: {status['without_ma_records']:,}")
                print(f"  完成率: {status['completion_rate']}%")
    else:  # macd
        for freq in frequencies:
            status = calculator.get_macd_status(freq)
            if status:
                print(f"\n{frequency_names[freq]}MACD指标状态:")
                print(f"  总记录数: {status['total_records']:,}")
                print(f"  已计算MACD: {status['with_macd_records']:,}")
                print(f"  未计算MACD: {status['without_macd_records']:,}")
                print(f"  完成率: {status['completion_rate']}%")
    
    print("\n" + "="*80)
    calculator.close()

def update_single_stock(args):
    """更新单只股票的指标"""
    calculator = IndicatorsCalculator()
    
    try:
        if args.indicator == 'ma':
            ma_windows = parse_ma_windows(args.ma_windows)
            logger.info(f"开始更新股票 {args.code} 的{args.frequency}均线指标，窗口: {ma_windows}")
            success = calculator.update_stock_ma_indicators(args.code, args.frequency, ma_windows)
        else:  # macd
            logger.info(f"开始更新股票 {args.code} 的{args.frequency}MACD指标")
            success = calculator.update_stock_macd(args.code, args.frequency, args.start_date)
        
        if success:
            logger.info(f"股票 {args.code} 的{args.frequency}{args.indicator.upper()}指标更新成功")
        else:
            logger.error(f"股票 {args.code} 的{args.frequency}{args.indicator.upper()}指标更新失败")
        
        return success
    finally:
        calculator.close()

def update_frequency(args):
    """更新指定频率的指标"""
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    freq_name = frequency_names.get(args.frequency, args.frequency)
    
    logger.info(f"开始更新{freq_name}{args.indicator.upper()}指标，模式: {args.mode}")
    
    calculator = IndicatorsCalculator()
    
    try:
        if args.indicator == 'ma':
            ma_windows = parse_ma_windows(args.ma_windows)
            logger.info(f"均线窗口: {ma_windows}")
            
            # 均线更新
            if args.mode == 'incremental':
                success = calculator.incremental_update_ma_indicators(args.frequency)
            elif args.mode == 'full':
                success_count, fail_count = calculator.update_all_stocks_ma_indicators(
                    args.frequency, args.batch_size, ma_windows
                )
                success = success_count > 0
            elif args.mode == 'efficient':
                success = calculator.update_ma_indicators_efficient(args.frequency)
            else:
                logger.error(f"未知均线更新模式: {args.mode}")
                return False
        else:  # macd
            # MACD目前只支持全量更新（带起始日期）
            if args.mode in ['full', 'incremental']:
                # 对于MACD，full和incremental都调用全量更新，但可以传递start_date
                success_count, fail_count = calculator.update_all_stocks_macd(
                    args.frequency, args.batch_size, args.start_date
                )
                success = success_count > 0
            else:
                logger.error(f"MACD指标不支持模式: {args.mode}，请使用full或incremental")
                return False
        
        if success:
            logger.info(f"{freq_name}{args.indicator.upper()}指标更新成功")
        else:
            logger.warning(f"{freq_name}{args.indicator.upper()}指标更新失败或无新数据")
        
        return success
    finally:
        calculator.close()

def update_all_frequencies(args):
    """更新所有频率的指标"""
    frequencies = ['d', 'w', 'm']
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    
    logger.info(f"开始更新所有频率的{args.indicator.upper()}指标，模式: {args.mode}")
    
    success_count = 0
    total_count = len(frequencies)
    
    for freq in frequencies:
        logger.info(f"开始更新{frequency_names[freq]}{args.indicator.upper()}指标...")
        
        calculator = IndicatorsCalculator()
        
        try:
            if args.indicator == 'ma':
                ma_windows = parse_ma_windows(args.ma_windows)
                
                if args.mode == 'incremental':
                    success = calculator.incremental_update_ma_indicators(freq)
                elif args.mode == 'full':
                    s_count, f_count = calculator.update_all_stocks_ma_indicators(freq, args.batch_size, ma_windows)
                    success = s_count > 0
                elif args.mode == 'efficient':
                    success = calculator.update_ma_indicators_efficient(freq)
                else:
                    logger.error(f"未知均线更新模式: {args.mode}")
                    success = False
            else:  # macd
                if args.mode in ['full', 'incremental']:
                    s_count, f_count = calculator.update_all_stocks_macd(freq, args.batch_size, args.start_date)
                    success = s_count > 0
                else:
                    logger.error(f"MACD指标不支持模式: {args.mode}")
                    success = False
            
            if success:
                success_count += 1
                logger.info(f"{frequency_names[freq]}{args.indicator.upper()}指标更新成功")
            else:
                logger.warning(f"{frequency_names[freq]}{args.indicator.upper()}指标更新失败或无新数据")
        
        except Exception as e:
            logger.error(f"更新{frequency_names[freq]}{args.indicator.upper()}指标异常: {str(e)}")
        finally:
            calculator.close()
    
    logger.info(f"所有频率指标更新完成。成功: {success_count}/{total_count}")
    return success_count == total_count

def main():
    """主函数"""
    args = parse_args()
    
    # 显示状态
    if args.status:
        show_status(args)
        return
    
    # 单股票更新
    if args.mode == 'single':
        if not args.code:
            logger.error("单股票模式必须指定--code")
            return
        success = update_single_stock(args)
        if success:
            logger.info("单股票指标更新完成")
        else:
            logger.error("单股票指标更新失败")
        return
    
    # 全频率更新
    if args.all_frequencies:
        success = update_all_frequencies(args)
        if success:
            logger.info("全频率指标更新完成")
        else:
            logger.error("全频率指标更新失败")
        return
    
    # 单频率更新
    success = update_frequency(args)
    if success:
        logger.info("指标更新完成")
    else:
        logger.error("指标更新失败")

if __name__ == "__main__":
    main()
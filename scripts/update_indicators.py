# scripts/update_indicators.py
#!/usr/bin/env python3
"""
更新技术指标脚本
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
    from src.data.indicators import IndicatorsCalculator
    from src.utils.logger import logger
except ImportError as e:
    print(f"导入模块失败: {e}")
    print("请确保您已经安装了项目依赖并正确设置了Python路径")
    sys.exit(1)

def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description='更新技术指标工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  # 更新日线均线指标（增量更新）
  python scripts/update_indicators.py --frequency d --mode incremental
  
  # 更新周线均线指标（全量更新）
  python scripts/update_indicators.py --frequency w --mode full
  
  # 查看指标状态
  python scripts/update_indicators.py --status
  
  # 批量更新所有频率的指标
  python scripts/update_indicators.py --all-frequencies --mode full
  
  # 高效更新（使用优化算法）
  python scripts/update_indicators.py --frequency d --mode efficient
        '''
    )
    
    parser.add_argument('--frequency', type=str, default='d',
                       choices=['d', 'w', 'm'],
                       help='K线频率：d=日线, w=周线, m=月线')
    parser.add_argument('--mode', type=str, default='incremental',
                       choices=['incremental', 'full', 'efficient', 'single'],
                       help='更新模式：incremental=增量, full=全量, efficient=高效, single=单股票')
    parser.add_argument('--code', type=str,
                       help='股票代码（单股票模式使用），如 sh.600000')
    parser.add_argument('--all-frequencies', action='store_true',
                       help='更新所有频率的指标')
    parser.add_argument('--status', action='store_true',
                       help='查看指标计算状态')
    parser.add_argument('--batch-size', type=int, default=100,
                       help='批量处理大小，默认100')
    parser.add_argument('--config', type=str, default='config.ini',
                       help='配置文件路径，默认: config.ini')
    
    return parser.parse_args()

def show_status():
    """显示指标状态"""
    calculator = IndicatorsCalculator()
    
    frequencies = ['d', 'w', 'm']
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    
    print("\n" + "="*80)
    print("技术指标计算状态")
    print("="*80)
    
    for freq in frequencies:
        status = calculator.get_indicators_status(freq)
        if status:
            print(f"\n{frequency_names[freq]}指标状态:")
            print(f"  股票数量: {status['stock_count']}")
            print(f"  总记录数: {status['total_records']:,}")
            print(f"  已计算均线: {status['with_ma_records']:,}")
            print(f"  未计算均线: {status['without_ma_records']:,}")
            print(f"  完成率: {status['completion_rate']}%")
    
    print("\n" + "="*80)
    calculator.close()

def update_single_stock(code, frequency):
    """更新单只股票的指标"""
    logger.info(f"开始更新股票 {code} 的{frequency}均线指标")
    
    calculator = IndicatorsCalculator()
    
    try:
        success = calculator.update_stock_ma_indicators(code, frequency)
        if success:
            logger.info(f"股票 {code} 的{frequency}均线指标更新成功")
        else:
            logger.error(f"股票 {code} 的{frequency}均线指标更新失败")
        
        return success
    finally:
        calculator.close()

def update_frequency(frequency, mode, batch_size):
    """更新指定频率的指标"""
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    freq_name = frequency_names.get(frequency, frequency)
    
    logger.info(f"开始更新{freq_name}均线指标，模式: {mode}")
    
    calculator = IndicatorsCalculator()
    
    try:
        if mode == 'incremental':
            success = calculator.incremental_update_ma_indicators(frequency)
        elif mode == 'full':
            success_count, fail_count = calculator.update_all_stocks_ma_indicators(
                frequency, batch_size
            )
            success = success_count > 0
        elif mode == 'efficient':
            success = calculator.update_ma_indicators_efficient(frequency)
        else:
            logger.error(f"未知模式: {mode}")
            return False
        
        if success:
            logger.info(f"{freq_name}均线指标更新成功")
        else:
            logger.warning(f"{freq_name}均线指标更新失败或无新数据")
        
        return success
    finally:
        calculator.close()

def update_all_frequencies(mode, batch_size):
    """更新所有频率的指标"""
    frequencies = ['d', 'w', 'm']
    frequency_names = {'d': '日线', 'w': '周线', 'm': '月线'}
    
    logger.info(f"开始更新所有频率的均线指标，模式: {mode}")
    
    success_count = 0
    total_count = len(frequencies)
    
    for freq in frequencies:
        logger.info(f"开始更新{frequency_names[freq]}指标...")
        
        calculator = IndicatorsCalculator()
        
        try:
            if mode == 'incremental':
                success = calculator.incremental_update_ma_indicators(freq)
            elif mode == 'full':
                s_count, f_count = calculator.update_all_stocks_ma_indicators(freq, batch_size)
                success = s_count > 0
            elif mode == 'efficient':
                success = calculator.update_ma_indicators_efficient(freq)
            else:
                logger.error(f"未知模式: {mode}")
                success = False
            
            if success:
                success_count += 1
                logger.info(f"{frequency_names[freq]}指标更新成功")
            else:
                logger.warning(f"{frequency_names[freq]}指标更新失败或无新数据")
        
        except Exception as e:
            logger.error(f"更新{frequency_names[freq]}指标异常: {str(e)}")
        finally:
            calculator.close()
    
    logger.info(f"所有频率指标更新完成。成功: {success_count}/{total_count}")
    return success_count == total_count

def main():
    """主函数"""
    args = parse_args()
    
    # 显示状态
    if args.status:
        show_status()
        return
    
    # 单股票更新
    if args.mode == 'single' and args.code:
        success = update_single_stock(args.code, args.frequency)
        if success:
            logger.info("单股票指标更新完成")
        else:
            logger.error("单股票指标更新失败")
        return
    
    # 全频率更新
    if args.all_frequencies:
        success = update_all_frequencies(args.mode, args.batch_size)
        if success:
            logger.info("全频率指标更新完成")
        else:
            logger.error("全频率指标更新失败")
        return
    
    # 单频率更新
    success = update_frequency(args.frequency, args.mode, args.batch_size)
    if success:
        logger.info("指标更新完成")
    else:
        logger.error("指标更新失败")

if __name__ == "__main__":
    main()
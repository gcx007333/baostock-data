
# src/monitor/alert_checker.py
"""
警报条件检查器
检查股票价格是否达到预设的反弹价格
"""

import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from utils.logger import get_logger

logger = get_logger('monitor')

class AlertChecker:
    """警报检查器"""
    
    def __init__(self, config=None):
        """
        初始化警报检查器
        
        Args:
            config: 配置字典，包含阈值等配置
        """
        self.config = config or {}
        
        # 警报阈值
        self.threshold_ma5 = self.config.get('alert_threshold_ma5', 1.01)  # monthly_ma5 * 1.01
        self.threshold_ma10 = self.config.get('alert_threshold_ma10', 1.01)  # monthly_ma10 * 1.01
        self.threshold_daily_ma5 = self.config.get('alert_threshold_daily_ma5', 1.01)  # daily_ma5 * 1.01
        
        # 检查统计
        self.stats = {
            'total_checks': 0,
            'triggered_alerts': 0,
            'ma5_alerts': 0,
            'ma10_alerts': 0,
            'daily_ma5_alerts': 0
        }
    
    def check_stock_alert(self, stock_info: Dict, realtime_data: Dict) -> Tuple[bool, Optional[Dict]]:
        """
        检查单只股票是否触发警报
        
        Args:
            stock_info: 股票信息，包含月均线等
            realtime_data: 实时价格数据
            
        Returns:
            (是否触发, 警报详情) 元组
        """
        self.stats['total_checks'] += 1
        
        # 获取必要数据
        stock_code = stock_info.get('code')
        stock_name = stock_info.get('stock_name', '未知')
        
        # 获取月均线数据
        monthly_ma5 = stock_info.get('monthly_ma5')
        monthly_ma10 = stock_info.get('monthly_ma10')
        low_price = stock_info.get('low_price') 
        daily_ma5 = stock_info.get('daily_ma5')
        
        # 获取实时价格
        if not realtime_data:
            logger.warning(f"股票 {stock_code} 没有实时数据")
            return False, None
        
        current_price = realtime_data.get('current')
        current_low = realtime_data.get('low')
        
        # 优先使用low，如果没有则使用current
        price_to_check = current_low if current_low is not None else current_price
        
        if price_to_check is None:
            logger.warning(f"股票 {stock_code} 无法获取有效价格")
            return False, None
        
        # 检查三种警报条件
        alert_details = {
            'stock_code': stock_code,
            'stock_name': stock_name,
            'check_time': datetime.now(),
            'current_price': current_price,
            'current_low': current_low,
            'monthly_ma5': monthly_ma5,
            'monthly_ma10': monthly_ma10,
            'low_price': low_price,
            'daily_ma5': daily_ma5,
            'check_price': price_to_check
        }
        
        # 检查月线MA5警报
        if monthly_ma5 and monthly_ma5 > 0:
            trigger_price_ma5 = monthly_ma5 * self.threshold_ma5
            alert_details['trigger_price_ma5'] = trigger_price_ma5
            alert_details['deviation_ma5'] = (price_to_check - trigger_price_ma5) / trigger_price_ma5 * 100
            
            if price_to_check <= trigger_price_ma5:
                self.stats['triggered_alerts'] += 1
                self.stats['ma5_alerts'] += 1
                alert_details['alert_type'] = 'ma5'
                alert_details['alert_reason'] = f'价格({price_to_check:.2f}) <= MA5触发价({trigger_price_ma5:.2f})'
                alert_details['trigger_price'] = trigger_price_ma5
                alert_details['threshold'] = self.threshold_ma5
                
                logger.info(f"股票 {stock_code} 触发月线MA5警报: {price_to_check:.2f} <= {trigger_price_ma5:.2f}")
                return True, alert_details
        
        # 检查月线MA10警报
        if monthly_ma10 and monthly_ma10 > 0:
            trigger_price_ma10 = monthly_ma10 * self.threshold_ma10
            alert_details['trigger_price_ma10'] = trigger_price_ma10
            alert_details['deviation_ma10'] = (price_to_check - trigger_price_ma10) / trigger_price_ma10 * 100
            
            if price_to_check <= trigger_price_ma10:
                self.stats['triggered_alerts'] += 1
                self.stats['ma10_alerts'] += 1
                alert_details['alert_type'] = 'ma10'
                alert_details['alert_reason'] = f'价格({price_to_check:.2f}) <= MA10触发价({trigger_price_ma10:.2f})'
                alert_details['trigger_price'] = trigger_price_ma10
                alert_details['threshold'] = self.threshold_ma10
                
                logger.info(f"股票 {stock_code} 触发月线MA10警报: {price_to_check:.2f} <= {trigger_price_ma10:.2f}")
                return True, alert_details
            
        # 检查日线MA5警报
        if daily_ma5 and daily_ma5 > 0:
            trigger_price_daily_ma5 = daily_ma5 * self.threshold_daily_ma5
            alert_details['trigger_price_daily_ma5'] = trigger_price_daily_ma5
            alert_details['deviation_daily_ma5'] = (price_to_check - trigger_price_daily_ma5) / trigger_price_daily_ma5 * 100
            if price_to_check <= trigger_price_daily_ma5:
                self.stats['triggered_alerts'] += 1
                self.stats['daily_ma5_alerts'] += 1
                alert_details['alert_type'] = 'daily_ma5'
                alert_details['alert_reason'] = f'价格({price_to_check:.2f}) <= 日线MA5触发价({trigger_price_daily_ma5:.2f})'
                alert_details['trigger_price'] = trigger_price_daily_ma5
                alert_details['threshold'] = self.threshold_daily_ma5
                
                logger.info(f"股票 {stock_code} 触发日线MA5警报: {price_to_check:.2f} <= {trigger_price_daily_ma5:.2f}")
                return True, alert_details
        
        # 记录详细检查信息（调试用）
        if monthly_ma5 and monthly_ma10:
            logger.debug(f"股票 {stock_code} 检查结果: "
                        f"价格={price_to_check:.2f}, "
                        f"MA5触发价={monthly_ma5 * self.threshold_ma5:.2f}, "
                        f"MA10触发价={monthly_ma10 * self.threshold_ma10:.2f}")
        
        return False, alert_details
    
    def check_batch_alerts(self, stocks_info: List[Dict], 
                          realtime_data_dict: Dict[str, Dict]) -> List[Dict]:
        """
        批量检查多只股票的警报
        
        Args:
            stocks_info: 股票信息列表
            realtime_data_dict: 股票代码->实时数据的字典
            
        Returns:
            触发的警报列表
        """
        triggered_alerts = []
        
        for stock_info in stocks_info:
            stock_code = stock_info.get('code')
            
            # 检查是否已经有该股票的实时数据
            if stock_code not in realtime_data_dict:
                logger.warning(f"股票 {stock_code} 没有实时数据")
                continue
            
            realtime_data = realtime_data_dict[stock_code]
            if not realtime_data:
                continue
            
            # 检查警报
            is_triggered, alert_details = self.check_stock_alert(stock_info, realtime_data)
            
            if is_triggered and alert_details:
                triggered_alerts.append(alert_details)
        
        logger.info(f"批量检查完成: {len(stocks_info)} 只股票，触发 {len(triggered_alerts)} 个警报")
        return triggered_alerts
    
    def get_stats(self) -> Dict:
        """获取检查统计信息"""
        return {
            'total_checks': self.stats['total_checks'],
            'triggered_alerts': self.stats['triggered_alerts'],
            'ma5_alerts': self.stats['ma5_alerts'],
            'ma10_alerts': self.stats['ma10_alerts'],
            'alert_rate': f"{self.stats['triggered_alerts'] / self.stats['total_checks']:.2%}" 
                if self.stats['total_checks'] > 0 else "0.00%"
        }


class AdvancedAlertChecker(AlertChecker):
    """增强版警报检查器，支持更多条件"""
    
    def __init__(self, config=None):
        super().__init__(config)
        
        # 额外配置
        self.min_price = config.get('min_price', 1.0)  # 最低价格限制
        self.max_deviation = config.get('max_deviation', 0.1)  # 最大偏离度（10%）
        self.require_volume = config.get('require_volume', False)  # 是否要求成交量
    
    def check_stock_alert(self, stock_info: Dict, realtime_data: Dict) -> Tuple[bool, Optional[Dict]]:
        """
        增强版检查，支持更多条件
        """
        # 先进行基础检查
        is_triggered, alert_details = super().check_stock_alert(stock_info, realtime_data)
        
        if not is_triggered or not alert_details:
            return False, None
        
        # 额外的检查条件
        
        # 1. 价格不能太低（避免低价股）
        if alert_details['current_price'] < self.min_price:
            logger.debug(f"股票 {alert_details['stock_code']} 价格 {alert_details['current_price']:.2f} "
                        f"低于最低限制 {self.min_price:.2f}")
            return False, None
        
        # 2. 检查价格偏离度是否过大
        monthly_ma5 = stock_info.get('monthly_ma5')
        if monthly_ma5 and monthly_ma5 > 0:
            deviation = abs(alert_details['current_price'] - monthly_ma5) / monthly_ma5
            if deviation > self.max_deviation:
                logger.debug(f"股票 {alert_details['stock_code']} 价格偏离度 {deviation:.2%} "
                            f"超过最大限制 {self.max_deviation:.2%}")
                return False, None
        
        # 3. 检查成交量（如果要求）
        if self.require_volume:
            volume = realtime_data.get('volume', 0)
            if volume <= 0:
                logger.debug(f"股票 {alert_details['stock_code']} 成交量 {volume} 异常")
                return False, None
        
        # 4. 检查价格变化率（避免异常波动）
        open_price = realtime_data.get('open')
        if open_price and open_price > 0:
            change_rate = abs(alert_details['current_price'] - open_price) / open_price
            if change_rate > 0.1:  # 当日涨跌幅超过10%
                logger.debug(f"股票 {alert_details['stock_code']} 当日波动过大: {change_rate:.2%}")
                return False, None
        
        return True, alert_details


# 测试代码
if __name__ == "__main__":
    import sys
    import os
    
    # 添加项目根目录到Python路径
    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    
    # 配置日志
    logging.basicConfig(level=logging.DEBUG)
    
    # 创建测试数据
    test_stock_info = {
        'code': '600519.SH',
        'stock_name': '贵州茅台',
        'monthly_ma5': 1800.0,
        'monthly_ma10': 1750.0,
        'alert_type': '回踩5月均线'
    }
    
    # 测试不同的价格情况
    test_cases = [
        {
            'name': '触发MA5警报',
            'current': 1790.0,
            'low': 1785.0,
            'expected': True,
            'alert_type': 'ma5'
        },
        {
            'name': '触发MA10警报',
            'current': 1740.0,
            'low': 1735.0,
            'expected': True,
            'alert_type': 'ma10'
        },
        {
            'name': '不触发警报',
            'current': 1850.0,
            'low': 1845.0,
            'expected': False,
            'alert_type': None
        }
    ]
    
    checker = AlertChecker({
        'alert_threshold_ma5': 1.03,
        'alert_threshold_ma10': 1.03
    })
    
    print("测试警报检查器:")
    for i, test_case in enumerate(test_cases, 1):
        test_realtime_data = {
            'current': test_case['current'],
            'low': test_case['low'],
            'high': test_case['current'] + 10,
            'open': test_case['current'] - 5
        }
        
        is_triggered, alert_details = checker.check_stock_alert(test_stock_info, test_realtime_data)
        
        print(f"\n测试 {i}: {test_case['name']}")
        print(f"  预期: {test_case['expected']}, 实际: {is_triggered}")
        print(f"  价格: {test_case['current']}, 最低: {test_case['low']}")
        
        if is_triggered:
            print(f"  警报类型: {alert_details.get('alert_type')}")
            print(f"  触发价格: {alert_details.get('trigger_price', 'N/A')}")
    
    print(f"\n检查统计: {checker.get_stats()}")
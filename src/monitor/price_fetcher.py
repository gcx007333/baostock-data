
# src/monitor/price_fetcher.py
"""
实时价格获取模块
支持新浪、腾讯等多个免费数据源，具有重试和降级机制
"""

import requests
import time
import re
from typing import Dict, Optional, List, Tuple
from datetime import datetime
from ..utils.logger import get_logger

logger = get_logger('monitor')

class PriceFetcher:
    """实时价格获取器"""
    
    def __init__(self, config=None):
        """
        初始化价格获取器
        
        Args:
            config: 配置字典，包含price_source等配置
        """
        self.config = config or {}
        self.sources = self._init_sources()
        
        # 请求配置
        self.timeout = self.config.get('timeout', 5)
        self.max_retries = self.config.get('max_retries', 3)
        self.retry_delay = self.config.get('retry_delay', 1)
        
        # 状态统计
        self.stats = {
            'total_requests': 0,
            'failed_requests': 0,
            'last_success_time': None,
            'source_usage': {}
        }
    
    def _init_sources(self):
        """初始化数据源配置"""
        return {
            'sina': {
                'name': '新浪财经',
                'url_template': 'http://hq.sinajs.cn/list={code}',
                'parser': self._parse_sina_response,
                'weight': 1.0  # 优先级权重
            },
            'tencent': {
                'name': '腾讯财经',
                'url_template': 'http://qt.gtimg.cn/q={code}',
                'parser': self._parse_tencent_response,
                'weight': 0.8
            },
            'eastmoney': {
                'name': '东方财富',
                'url_template': 'http://push2.eastmoney.com/api/qt/stock/get?secid={market}.{code}',
                'parser': self._parse_eastmoney_response,
                'weight': 0.7
            }
        }
    
    def convert_stock_code(self, stock_code: str) -> Dict[str, str]:
        """
        将标准股票代码（sh.600756 / sz.300318）转换为各数据源需要的格式

        Args:
            stock_code: 标准格式，如 'sh.600756' 或 'sz.300318'

        Returns:
            包含各数据源格式的字典，如:
            {
                'sina': 'sh600756',
                'tencent': 'sz300318',
                'eastmoney': {'market': '1', 'code': '600756'},
                'original': 'sh.600756'
            }
        """
        # 分离交易所和代码
        # 你的格式是：sh.600756 -> parts[0]='sh', parts[1]='600756'
        if '.' in stock_code:
            exchange, code = stock_code.lower().split('.')
        else:
            # 容错处理：如果没有点，假设后6位是代码，前2位是交易所
            if len(stock_code) > 6:
                exchange = stock_code[:2].lower()
                code = stock_code[2:]
            else:
                # 如果无法解析，默认为上海股票
                exchange = 'sh'
                code = stock_code
        
        # 转换为新浪/腾讯格式 (直接拼接，如 sh600756)
        sina_code = f"{exchange}{code}"
        
        # 东方财富需要数字化的市场代码
        if exchange == 'sh':
            market = '1'  # 上海
        elif exchange == 'sz':
            market = '0'  # 深圳
        else:
            market = '1'  # 默认上海
        
        return {
            'sina': sina_code,          # 新浪/腾讯格式
            'tencent': sina_code,       # 腾讯格式与新浪相同
            'eastmoney': {
                'market': market,       # 东方财富市场代码
                'code': code            # 纯数字代码
            },
            'original': stock_code,     # 保持原始格式
            'exchange': exchange,       # 新增：交易所代码
            'pure_code': code           # 新增：纯数字代码
        }
    
    def _parse_sina_response(self, response_text: str) -> Dict:
        """
        解析新浪财经返回的数据
        
        格式: var hq_str_sh600519="贵州茅台,1815.00,1820.00,1810.50,1825.00,...";
        """
        try:
            # 提取数据部分
            match = re.search(r'="([^"]+)"', response_text)
            if not match:
                return None
            
            data_str = match.group(1)
            fields = data_str.split(',')
            
            if len(fields) < 32:
                return None
            
            return {
                'name': fields[0],
                'open': float(fields[1]) if fields[1] else None,
                'close': float(fields[2]) if fields[2] else None,  # 昨收
                'current': float(fields[3]) if fields[3] else None,  # 当前价
                'high': float(fields[4]) if fields[4] else None,
                'low': float(fields[5]) if fields[5] else None,
                'volume': float(fields[8]) if fields[8] else None,  # 成交量(手)
                'amount': float(fields[9]) if fields[9] else None,  # 成交额(万)
                'buy_price': float(fields[6]) if fields[6] else None,  # 买一价
                'sell_price': float(fields[7]) if fields[7] else None,  # 卖一价
                'timestamp': f"{fields[30]} {fields[31]}" if len(fields) > 31 else None,
                'source': 'sina'
            }
        except Exception as e:
            logger.error(f"解析新浪数据失败: {e}, 原始数据: {response_text[:100]}")
            return None
    
    def _parse_tencent_response(self, response_text: str) -> Dict:
        """
        解析腾讯财经返回的数据
        
        格式: v_sh600519="1~贵州茅台~600519~1815.00~...";
        """
        try:
            # 提取数据部分
            match = re.search(r'="([^"]+)"', response_text)
            if not match:
                return None
            
            data_str = match.group(1)
            fields = data_str.split('~')
            
            if len(fields) < 40:
                return None
            
            return {
                'name': fields[1],
                'code': fields[2],
                'current': float(fields[3]) if fields[3] else None,
                'close': float(fields[4]) if fields[4] else None,  # 昨收
                'open': float(fields[5]) if fields[5] else None,
                'high': float(fields[33]) if fields[33] else None,
                'low': float(fields[34]) if fields[34] else None,
                'volume': float(fields[36]) if fields[36] else None,  # 成交量(手)
                'amount': float(fields[37]) if fields[37] else None,  # 成交额(万)
                'buy_price': float(fields[9]) if fields[9] else None,  # 买一价
                'sell_price': float(fields[19]) if fields[19] else None,  # 卖一价
                'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'source': 'tencent'
            }
        except Exception as e:
            logger.error(f"解析腾讯数据失败: {e}, 原始数据: {response_text[:100]}")
            return None
    
    def _parse_eastmoney_response(self, response_text: str) -> Dict:
        """
        解析东方财富返回的数据
        """
        try:
            import json
            data = json.loads(response_text)
            
            if data.get('rc') != 0:
                return None
            
            item = data.get('data', {})
            
            # 东方财富返回的价格单位是分，需要除以100
            def safe_divide(value):
                return value / 100.0 if value else None
            
            return {
                'name': item.get('f14'),
                'code': item.get('f12'),
                'current': safe_divide(item.get('f2')),
                'close': safe_divide(item.get('f18')),  # 昨收
                'open': safe_divide(item.get('f17')),
                'high': safe_divide(item.get('f15')),
                'low': safe_divide(item.get('f16')),
                'volume': item.get('f5'),  # 成交量(手)
                'amount': item.get('f6'),  # 成交额(元)
                'buy_price': safe_divide(item.get('f9')),  # 买一价
                'sell_price': safe_divide(item.get('f8')),  # 卖一价
                'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'source': 'eastmoney'
            }
        except Exception as e:
            logger.error(f"解析东方财富数据失败: {e}")
            return None
    
    def _fetch_from_source(self, source_name: str, code_info: Dict) -> Optional[Dict]:
        """从指定数据源获取数据"""
        source = self.sources.get(source_name)
        if not source:
            return None
        
        try:
            # 构建请求URL
            if source_name == 'eastmoney':
                url = source['url_template'].format(
                    market=code_info['eastmoney']['market'],
                    code=code_info['eastmoney']['code']
                )
            else:
                url = source['url_template'].format(code=code_info[source_name])
            
            # 发送请求
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Referer': 'http://finance.sina.com.cn' if source_name == 'sina' else 'http://qt.gtimg.cn'
            }
            
            response = requests.get(url, headers=headers, timeout=self.timeout)
            response.raise_for_status()
            
            # 解析响应
            data = source['parser'](response.text)
            if data:
                self.stats['last_success_time'] = datetime.now()
                self.stats['source_usage'][source_name] = self.stats['source_usage'].get(source_name, 0) + 1
                return data
                
        except requests.exceptions.Timeout:
            logger.warning(f"数据源 {source['name']} 请求超时")
        except requests.exceptions.RequestException as e:
            logger.warning(f"数据源 {source['name']} 请求失败: {e}")
        except Exception as e:
            logger.error(f"数据源 {source['name']} 处理失败: {e}")
        
        return None
    
    def get_realtime_price(self, stock_code: str) -> Optional[Dict]:
        """
        获取单只股票的实时价格
        
        Args:
            stock_code: 股票代码，如 '000001.SZ'
            
        Returns:
            包含实时价格信息的字典，失败返回None
        """
        self.stats['total_requests'] += 1
        
        # 转换股票代码格式
        code_info = self.convert_stock_code(stock_code)
        
        # 确定数据源优先级
        primary_source = self.config.get('primary_source', 'sina')
        fallback_sources = self.config.get('fallback_sources', ['tencent', 'eastmoney'])
        
        # 按优先级尝试各个数据源
        all_sources = [primary_source] + [s for s in fallback_sources if s != primary_source]
        
        for source_name in all_sources:
            for attempt in range(self.max_retries):
                try:
                    data = self._fetch_from_source(source_name, code_info)
                    if data:
                        # 添加原始股票代码
                        data['stock_code'] = stock_code
                        data['code_info'] = code_info
                        return data
                    
                    if attempt < self.max_retries - 1:
                        time.sleep(self.retry_delay * (attempt + 1))
                        
                except Exception as e:
                    logger.error(f"尝试从 {source_name} 获取数据时异常: {e}")
                    if attempt < self.max_retries - 1:
                        time.sleep(self.retry_delay * (attempt + 1))
        
        self.stats['failed_requests'] += 1
        logger.error(f"所有数据源均失败，无法获取 {stock_code} 的实时价格")
        return None
    
    def get_batch_prices(self, stock_codes: List[str]) -> Dict[str, Optional[Dict]]:
        """
        批量获取多只股票的实时价格
        
        Args:
            stock_codes: 股票代码列表
            
        Returns:
            字典：股票代码 -> 价格数据 或 None
        """
        results = {}
        
        # 为了尊重免费接口的限制，分批获取，每批10只
        batch_size = 10
        delay_between_batches = 0.5  # 秒
        
        for i in range(0, len(stock_codes), batch_size):
            batch = stock_codes[i:i + batch_size]
            
            for stock_code in batch:
                results[stock_code] = self.get_realtime_price(stock_code)
            
            # 如果不是最后一批，等待一下
            if i + batch_size < len(stock_codes):
                time.sleep(delay_between_batches)
        
        return results
    
    def get_stats(self) -> Dict:
        """获取统计信息"""
        success_rate = 0
        if self.stats['total_requests'] > 0:
            success_rate = 1 - (self.stats['failed_requests'] / self.stats['total_requests'])
        
        return {
            'total_requests': self.stats['total_requests'],
            'failed_requests': self.stats['failed_requests'],
            'success_rate': f"{success_rate:.2%}",
            'last_success_time': self.stats['last_success_time'],
            'source_usage': self.stats['source_usage']
        }


class MockPriceFetcher(PriceFetcher):
    """模拟价格获取器，用于测试"""
    
    def __init__(self, config=None):
        super().__init__(config)
        self.mock_data = {}
        self.mock_counter = 0
    
    def set_mock_data(self, stock_code: str, price_data: Dict):
        """设置模拟数据"""
        self.mock_data[stock_code] = price_data
    
    def get_realtime_price(self, stock_code: str) -> Optional[Dict]:
        """模拟获取实时价格"""
        self.mock_counter += 1
        
        if stock_code in self.mock_data:
            data = self.mock_data[stock_code].copy()
            data['stock_code'] = stock_code
            data['source'] = 'mock'
            data['timestamp'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            return data
        
        # 如果没有设置模拟数据，返回一个模拟响应
        return {
            'stock_code': stock_code,
            'name': '测试股票',
            'current': 100.0,
            'open': 99.0,
            'high': 101.0,
            'low': 98.0,
            'close': 99.5,
            'volume': 10000,
            'amount': 1000000,
            'source': 'mock',
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }


# 测试代码
if __name__ == "__main__":
    import sys
    import os
    
    # 添加项目根目录到Python路径
    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    
    # 测试价格获取
    fetcher = PriceFetcher({
        'primary_source': 'sina',
        'fallback_sources': ['tencent', 'eastmoney'],
        'timeout': 5,
        'max_retries': 2
    })
    
    # 测试几只股票
    test_codes = ['600519.SH', '000001.SZ', '000858.SZ']
    
    print("测试单只股票获取:")
    for code in test_codes:
        data = fetcher.get_realtime_price(code)
        if data:
            print(f"{code}: {data.get('name')} 当前价: {data.get('current')} 最低: {data.get('low')}")
        else:
            print(f"{code}: 获取失败")
    
    print("\n测试批量获取:")
    batch_results = fetcher.get_batch_prices(test_codes)
    for code, data in batch_results.items():
        if data:
            print(f"{code}: {data.get('current')}")
        else:
            print(f"{code}: 失败")
    
    print("\n统计信息:")
    print(fetcher.get_stats())
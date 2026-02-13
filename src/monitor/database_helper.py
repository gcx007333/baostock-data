
# src/monitor/database_helper.py
"""
监控数据库工具，用于获取股票池和记录通知
"""

import sqlite3
import logging
from typing import List, Dict, Any
from datetime import datetime, date, timedelta
from pathlib import Path
from ..utils.logger import get_logger

logger = get_logger('monitor')

class DatabaseHelper:
    """数据库辅助类"""
    
    def __init__(self, db_path: str = None):
        """
        初始化数据库连接
        
        Args:
            db_path: 数据库文件路径，默认使用项目默认路径
        """
        if db_path is None:
            # 默认数据库路径
            base_dir = Path(__file__).parent.parent.parent
            db_path = base_dir / 'data' / 'database' / 'BaoStockData.db'
        
        self.db_path = Path(db_path)
        self._init_tables()
    
    def _get_connection(self):
        """获取数据库连接"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row  # 返回字典格式
        return conn
    
    def _init_tables(self):
        """初始化监控需要的表"""
        sqls = [
            # 通知记录表
            """
            CREATE TABLE IF NOT EXISTS alert_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stock_code TEXT NOT NULL,
                stock_name TEXT,
                alert_date DATE NOT NULL,
                alert_type TEXT,  -- 'ma5' 或 'ma10'
                trigger_price REAL,  -- 触发价格（月均线 * 阈值）
                current_price REAL,  -- 当前价格
                current_low REAL,    -- 当前最低价
                monthly_ma5 REAL,    -- 月线MA5
                monthly_ma10 REAL,   -- 月线MA10
                notified_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                notified_via TEXT,   -- 通知方式：email, wechat等
                is_sent BOOLEAN DEFAULT 0,
                notes TEXT,
                UNIQUE(stock_code, alert_date, alert_type)
            )
            """,
            
            # 监控日志表
            """
            CREATE TABLE IF NOT EXISTS monitor_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                level TEXT,
                message TEXT,
                stock_code TEXT,
                check_type TEXT,
                details TEXT
            )
            """,
            
            # 创建索引
            """
            CREATE INDEX IF NOT EXISTS idx_alert_notifications_date_code 
            ON alert_notifications(alert_date, stock_code)
            """,
            
            """
            CREATE INDEX IF NOT EXISTS idx_alert_notifications_sent 
            ON alert_notifications(is_sent, alert_date)
            """,
            
            """
            CREATE INDEX IF NOT EXISTS idx_monitor_logs_time 
            ON monitor_logs(log_time)
            """
        ]
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            for sql in sqls:
                cursor.execute(sql)
            conn.commit()
            conn.close()
            logger.info("监控数据库表初始化完成")
        except Exception as e:
            logger.error(f"初始化监控数据库表失败: {e}")
    
    def get_today_stock_pool(self, limit: int = 100) -> List[Dict]:
        """
        获取今日需要监控的股票池
        
        Args:
            limit: 限制返回的股票数量
            
        Returns:
            股票列表，每个股票包含代码、名称、月均线等信息
        """
        today = date.today().strftime('%Y-%m-%d')
        
        # 使用参数化查询，避免SQL注入
        query = """
        SELECT 
            *
        FROM v_candidate_pool       
        LIMIT ?
        """
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(query, (limit,))
            rows = cursor.fetchall()
            conn.close()
            
            # 转换为字典列表
            stocks = []
            for row in rows:
                stock = dict(row)
                
                # 确保股票代码格式为 sh.600756
                code = stock['code']
                
                # 如果代码没有点号，尝试添加
                if '.' not in code:
                    if code.startswith('6'):
                        code = f"sh.{code}"
                    elif code.startswith('0') or code.startswith('3'):
                        code = f"sz.{code}"
                    else:
                        # 未知类型，默认为上海
                        code = f"sh.{code}"
                
                stock['code'] = code
                stocks.append(stock)
            
            logger.info(f"获取到今日股票池，共 {len(stocks)} 只股票")
            return stocks
            
        except Exception as e:
            logger.error(f"获取股票池失败: {e}")
            # 如果视图不存在，返回空列表
            return []
    
    def check_already_notified_today(self, stock_code: str, alert_type: str = None) -> bool:
        """
        检查今天是否已经发送过通知
        
        Args:
            stock_code: 股票代码
            alert_type: 通知类型（可选），如果为None则检查任意类型
            
        Returns:
            True如果今天已经通知过，否则False
        """
        today = date.today().strftime('%Y-%m-%d')
        
        if alert_type:
            query = """
            SELECT COUNT(*) as count 
            FROM alert_notifications 
            WHERE stock_code = ? 
              AND alert_date = ? 
              AND alert_type = ?
              AND is_sent = 1
            """
            params = (stock_code, today, alert_type)
        else:
            query = """
            SELECT COUNT(*) as count 
            FROM alert_notifications 
            WHERE stock_code = ? 
              AND alert_date = ? 
              AND is_sent = 1
            """
            params = (stock_code, today)
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(query, params)
            result = cursor.fetchone()
            conn.close()
            
            return result['count'] > 0 if result else False
            
        except Exception as e:
            logger.error(f"检查通知记录失败: {e}")
            return False
    
    def record_notification(self, notification_data: Dict) -> bool:
        """
        记录通知到数据库
        
        Args:
            notification_data: 通知数据字典
            
        Returns:
            True如果记录成功，否则False
        """
        required_fields = ['stock_code', 'alert_date', 'alert_type', 'trigger_price', 'current_price']
        
        # 检查必需字段
        for field in required_fields:
            if field not in notification_data:
                logger.error(f"记录通知失败：缺少必需字段 {field}")
                return False
        
        # 构建SQL和参数
        fields = []
        placeholders = []
        values = []
        
        for key, value in notification_data.items():
            fields.append(key)
            placeholders.append('?')
            values.append(value)
        
        # 添加通知时间
        if 'notified_time' not in notification_data:
            fields.append('notified_time')
            placeholders.append('?')
            values.append(datetime.now().isoformat())
        
        # 标记为已发送
        if 'is_sent' not in notification_data:
            fields.append('is_sent')
            placeholders.append('?')
            values.append(1)
        
        sql = f"""
        INSERT OR REPLACE INTO alert_notifications 
        ({', '.join(fields)}) 
        VALUES ({', '.join(placeholders)})
        """
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(sql, values)
            conn.commit()
            conn.close()
            
            logger.info(f"成功记录通知: {notification_data['stock_code']} - {notification_data['alert_type']}")
            return True
            
        except Exception as e:
            logger.error(f"记录通知失败: {e}")
            return False
    
    def log_monitor_event(self, level: str, message: str, **kwargs):
        """
        记录监控事件到日志表
        
        Args:
            level: 日志级别
            message: 日志消息
            **kwargs: 额外字段（stock_code, check_type, details）
        """
        sql = """
        INSERT INTO monitor_logs 
        (level, message, stock_code, check_type, details) 
        VALUES (?, ?, ?, ?, ?)
        """
        
        params = (
            level,
            message,
            kwargs.get('stock_code'),
            kwargs.get('check_type'),
            kwargs.get('details')
        )
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(sql, params)
            conn.commit()
            conn.close()
        except Exception as e:
            # 如果日志表写入失败，至少打印到控制台
            print(f"[{level}] {message} - 数据库日志写入失败: {e}")
    
    def get_today_notifications(self) -> List[Dict]:
        """获取今天的通知记录"""
        today = date.today().strftime('%Y-%m-%d')
        
        query = """
        SELECT * FROM alert_notifications 
        WHERE alert_date = ? 
        ORDER BY notified_time DESC
        """
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(query, (today,))
            rows = cursor.fetchall()
            conn.close()
            
            return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"获取通知记录失败: {e}")
            return []
    
    def cleanup_old_logs(self, days_to_keep: int = 30):
        """清理旧的监控日志"""
        cutoff_date = (date.today() - timedelta(days=days_to_keep)).strftime('%Y-%m-%d')
        
        sql = "DELETE FROM monitor_logs WHERE date(log_time) < ?"
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(sql, (cutoff_date,))
            deleted_count = cursor.rowcount
            conn.commit()
            conn.close()
            
            logger.info(f"清理了 {deleted_count} 条 {days_to_keep} 天前的监控日志")
        except Exception as e:
            logger.error(f"清理监控日志失败: {e}")


# 测试代码
if __name__ == "__main__":
    # 配置日志
    logging.basicConfig(level=logging.INFO)
    
    # 测试数据库助手
    db_helper = DatabaseHelper()
    
    # 测试获取股票池
    print("测试获取股票池:")
    stock_pool = db_helper.get_today_stock_pool(limit=10)
    for stock in stock_pool[:5]:  # 只显示前5个
        print(f"  {stock['code']} - {stock['stock_name']}")
    
    print(f"\n共获取到 {len(stock_pool)} 只股票")
    
    # 测试记录通知
    test_notification = {
        'stock_code': '600519.SH',
        'stock_name': '贵州茅台',
        'alert_date': date.today().strftime('%Y-%m-%d'),
        'alert_type': 'ma5',
        'trigger_price': 1800.0,
        'current_price': 1795.0,
        'current_low': 1790.0,
        'monthly_ma5': 1800.0,
        'monthly_ma10': 1750.0,
        'notified_via': 'email',
        'notes': '测试通知'
    }
    
    success = db_helper.record_notification(test_notification)
    print(f"\n记录通知测试: {'成功' if success else '失败'}")
    
    # 测试检查是否已通知
    notified = db_helper.check_already_notified_today('600519.SH', 'ma5')
    print(f"检查是否已通知: {'是' if notified else '否'}")
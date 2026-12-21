# src/monitor/database_helper.py
"""
监控数据库工具，用于获取股票池和记录通知
"""

import pymssql
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, date, timedelta
from pathlib import Path
import configparser
import os
from ..utils.logger import get_logger

logger = get_logger('monitor')

class DatabaseHelper:
    """数据库辅助类"""
    
    def __init__(self, server: str = None, database: str = None, 
                 username: str = None, password: str = None):
        """
        初始化数据库连接
        
        Args:
            server: SQL Server地址
            database: 数据库名
            username: 用户名（None时使用Windows身份验证）
            password: 密码
        """
        if server is None:
            # 读取配置文件
            config = configparser.ConfigParser()
            
            # 获取配置文件路径
            current_dir = Path(__file__).parent.parent.parent
            config_path = current_dir / 'config.ini'
            
            if config_path.exists():
                config.read(str(config_path), encoding='utf-8')
                server = config.get('sqlserver', 'server', fallback='localhost')
                database = config.get('sqlserver', 'database', fallback='BaoStockData')
                username = config.get('sqlserver', 'username', fallback=None)
                password = config.get('sqlserver', 'password', fallback=None)
            else:
                # 默认值
                server = 'localhost'
                database = 'BaoStockData'
                username = None
                password = None
        
        self.server = server
        self.database = database
        self.username = username
        self.password = password
        self._init_tables()
    
    def _get_connection(self):
        """获取数据库连接（使用 SQL Server 认证）"""
        return pymssql.connect(
            server=self.server,
            database=self.database,
            user=self.username,
            password=self.password,
            as_dict=True,
            charset='UTF-8'
        )
    
    def _init_tables(self):
        """初始化监控需要的表"""
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            # 通知记录表
            cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='alert_notifications' AND xtype='U')
            CREATE TABLE alert_notifications (
                id INT IDENTITY(1,1) PRIMARY KEY,
                stock_code NVARCHAR(20) NOT NULL,
                stock_name NVARCHAR(100),
                alert_date DATE NOT NULL,
                alert_type NVARCHAR(20),  -- 'ma5' 或 'ma10'
                trigger_price DECIMAL(18,4),  -- 触发价格（月均线 * 阈值）
                current_price DECIMAL(18,4),  -- 当前价格
                current_low DECIMAL(18,4),    -- 当前最低价
                monthly_ma5 DECIMAL(18,4),    -- 月线MA5
                monthly_ma10 DECIMAL(18,4),   -- 月线MA10
                notified_time DATETIME DEFAULT GETDATE(),
                notified_via NVARCHAR(50),   -- 通知方式：email, wechat等
                is_sent INT DEFAULT 0,
                notes NVARCHAR(MAX),
                CONSTRAINT UQ_alert_notifications UNIQUE (stock_code, alert_date, alert_type)
            )
            """)
            
            # 监控日志表
            cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='monitor_logs' AND xtype='U')
            CREATE TABLE monitor_logs (
                id INT IDENTITY(1,1) PRIMARY KEY,
                log_time DATETIME DEFAULT GETDATE(),
                level NVARCHAR(20),
                message NVARCHAR(MAX),
                stock_code NVARCHAR(20),
                check_type NVARCHAR(50),
                details NVARCHAR(MAX)
            )
            """)
            
            # 创建索引
            cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name='idx_alert_notifications_date_code')
            CREATE INDEX idx_alert_notifications_date_code 
            ON alert_notifications(alert_date, stock_code)
            """)
            
            cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name='idx_alert_notifications_sent')
            CREATE INDEX idx_alert_notifications_sent 
            ON alert_notifications(is_sent, alert_date)
            """)
            
            cursor.execute("""
            IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name='idx_monitor_logs_time')
            CREATE INDEX idx_monitor_logs_time 
            ON monitor_logs(log_time)
            """)
            
            conn.commit()
            logger.info("监控数据库表初始化完成")
            
        except Exception as e:
            logger.error(f"初始化监控数据库表失败: {e}")
            if conn:
                conn.rollback()
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def get_today_stock_pool(self, limit: int = 100) -> List[Dict]:
        """
        获取今日需要监控的股票池（底背离后一直未收盘站上5日均线的股票）
        逻辑：
        1. 取 divergence_signal_history_v2 表中最新的 analysis_date
        2. 剔除 ST、股价<4 的股票
        3. 逐只检查从 low_date_2nd 次日起至 analysis_date（含）当天，是否所有收盘价均 <= 当日 ma5
        若是，说明尚未有效突破5日线，纳入监控池
        """
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()

            # ---- 第1步：获取最新的分析日期 ----
            cursor.execute("SELECT MAX(analysis_date) AS latest_date FROM dbo.divergence_signal_history_v2")
            row = cursor.fetchone()
            if not row or not row['latest_date']:
                logger.warning("信号表未找到任何 analysis_date")
                return []
            latest_date = row['latest_date']  # datetime.date 对象
            latest_date_str = latest_date.strftime('%Y-%m-%d')
            logger.info(f"最新信号日期: {latest_date_str}")

            # ---- 第2步：查询当天所有符合条件的信号，取指定字段 ----
            signal_query = """
                SELECT 
                    code, code_name, signal_phase, total_score_core, quality_grade, risk_count,
                    curr_price, curr_dif, curr_dea, last_golden_date, days_since_golden,
                    rise_since_golden_pct, ma_position, net_inflow_5d_wan, rsi6,
                    weekly_golden_strict, weekly_golden_loose,
                    top_div_days_since, top_div_cooling_penalty, is_daily_macd_death_cross,
                    prev_daily_gain, gain_3d, gain_5d, dist_20d_high,
                    low_date_2nd, low_price_2nd, low_dif_2nd,
                    death_date_2nd, low_date_1st, low_price_1st, low_dif_1st, death_date_1st,
                    prev_golden_date, death_interval_days
                FROM dbo.divergence_signal_history_v2
                WHERE analysis_date = %s
                AND code_name NOT LIKE '%ST%'
                AND curr_price >= 4
            """
            cursor.execute(signal_query, (latest_date_str,))
            signal_rows = cursor.fetchall()

            if not signal_rows:
                logger.info("无符合条件的信号")
                return []

            # ---- 第3步：逐只检查历史K线，判断是否从未站上5日线 ----
            stocks = []
            for srow in signal_rows:
                code = srow['code']
                code_name = srow['code_name']
                curr_price = float(srow['curr_price']) if srow.get('curr_price') else 0.0
                low_date = srow.get('low_date_2nd')
                if not low_date:
                    continue

                low_date_str = low_date.strftime('%Y-%m-%d') if hasattr(low_date, 'strftime') else str(low_date)

                # 查询从底背离次日到 analysis_date 当天（含）的 close 和 ma5
                kline_query = """
                    SELECT [date], [close], ma5
                    FROM dbo.kline_daily
                    WHERE code = %s
                    AND [date] > %s
                    AND [date] <= %s
                    ORDER BY [date]
                """
                cursor.execute(kline_query, (code, low_date_str, latest_date_str))
                klines = cursor.fetchall()

                # 检查是否有任意一天收盘价 > ma5（即已站上）
                has_break = False
                for k in klines:
                    close_val = k['close']
                    ma5_val = k['ma5']
                    if close_val is not None and ma5_val is not None and close_val > ma5_val:
                        has_break = True
                        break

                if not has_break:
                    # 从未站上5日线，将该股票信号信息加入监控池
                    stock_entry = dict(srow)  # 复制一份
                    stock_entry['low_date_str'] = low_date_str
                    stock_entry['analysis_date_str'] = latest_date_str

                    # 获取信号日当天的日线MA5
                    ma5_query = """
                        SELECT ma5 FROM dbo.kline_daily
                        WHERE code = %s AND [date] = %s
                    """
                    cursor.execute(ma5_query, (code, latest_date_str))
                    ma5_row = cursor.fetchone()
                    daily_ma5 = float(ma5_row['ma5']) if ma5_row and ma5_row['ma5'] else None
                    stock_entry['daily_ma5'] = daily_ma5

                    stocks.append(stock_entry)

                if len(stocks) >= limit:
                    break

            logger.info(f"今日监控池（未站上5日线）共 {len(stocks)} 只股票")
            return stocks

        except Exception as e:
            logger.error(f"获取股票池失败: {e}")
            return []
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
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
        
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            if alert_type:
                query = """
                SELECT COUNT(*) as count 
                FROM alert_notifications 
                WHERE stock_code = %s 
                  AND alert_date = %s 
                  AND alert_type = %s
                  AND is_sent = 1
                """
                params = (stock_code, today, alert_type)
            else:
                query = """
                SELECT COUNT(*) as count 
                FROM alert_notifications 
                WHERE stock_code = %s 
                  AND alert_date = %s 
                  AND is_sent = 1
                """
                params = (stock_code, today)
            
            cursor.execute(query, params)
            result = cursor.fetchone()
            
            return result['count'] > 0 if result else False
            
        except Exception as e:
            logger.error(f"检查通知记录失败: {e}")
            return False
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def record_notification(self, notification_data: Dict) -> bool:
        """
        记录通知到数据库（新表结构）
        """
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()

            sql = """
                INSERT INTO alert_notifications 
                (stock_code, stock_name, alert_date, alert_type, 
                trigger_price, current_price, daily_ma5, break_pct,
                total_score, low_date, notified_via, is_sent, notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)
                """

            alert_type = notification_data.get('alert_type', 'ma5_break')
            stock_code = notification_data.get('stock_code')

            params = (
                stock_code,
                notification_data.get('stock_name', '') or '',
                notification_data.get('alert_date', date.today().strftime('%Y-%m-%d')),
                alert_type,
                notification_data.get('trigger_price', 0),
                notification_data.get('current_price', 0),
                notification_data.get('daily_ma5'),
                notification_data.get('break_pct'),
                notification_data.get('total_score'),
                notification_data.get('low_date'),
                notification_data.get('notified_via', 'unknown'),
                notification_data.get('alert_reason', '')
            )

            cursor.execute(sql, params)
            conn.commit()
            logger.info(f"成功记录通知: {stock_code} - {alert_type}")
            return True

        except Exception as e:
            if hasattr(e, 'args') and len(e.args) > 0 and '2627' in str(e.args[0]):
                logger.debug(f"通知已存在，跳过: {stock_code} - {alert_type}")
                return False
            logger.error(f"记录通知失败: {e}")
            return False
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def log_monitor_event(self, level: str, message: str, **kwargs):
        """
        记录监控事件到日志表
        
        Args:
            level: 日志级别
            message: 日志消息
            **kwargs: 额外字段（stock_code, check_type, details）
        """
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            sql = """
            INSERT INTO monitor_logs 
            ([level], [message], [stock_code], [check_type], [details]) 
            VALUES (%s, %s, %s, %s, %s)
            """
            
            params = (
                level,
                message,
                kwargs.get('stock_code'),
                kwargs.get('check_type'),
                kwargs.get('details')
            )
            
            cursor.execute(sql, params)
            conn.commit()
            
        except Exception as e:
            # 如果日志表写入失败，至少打印到控制台
            print(f"[{level}] {message} - 数据库日志写入失败: {e}")
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def get_today_notifications(self) -> List[Dict]:
        """获取今天的通知记录"""
        today = date.today().strftime('%Y-%m-%d')
        
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            query = """
            SELECT * FROM alert_notifications 
            WHERE alert_date = %s 
            ORDER BY notified_time DESC
            """
            
            cursor.execute(query, (today,))
            rows = cursor.fetchall()
            
            return [dict(row) for row in rows]
            
        except Exception as e:
            logger.error(f"获取通知记录失败: {e}")
            return []
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def cleanup_old_logs(self, days_to_keep: int = 30):
        """清理旧的监控日志"""
        cutoff_date = (date.today() - timedelta(days=days_to_keep)).strftime('%Y-%m-%d')
        
        conn = None
        cursor = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            sql = "DELETE FROM monitor_logs WHERE CONVERT(date, log_time) < %s"
            cursor.execute(sql, (cutoff_date,))
            deleted_count = cursor.rowcount
            conn.commit()
            
            logger.info(f"清理了 {deleted_count} 条 {days_to_keep} 天前的监控日志")
            
        except Exception as e:
            logger.error(f"清理监控日志失败: {e}")
            if conn:
                conn.rollback()
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()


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
        print(f"  {stock.get('code', 'N/A')} - {stock.get('stock_name', 'N/A')}")
    
    print(f"\n共获取到 {len(stock_pool)} 只股票")
    
    # 测试记录通知
    test_notification = {
        'stock_code': 'sh.600519',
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
    notified = db_helper.check_already_notified_today('sh.600519', 'ma5')
    print(f"检查是否已通知: {'是' if notified else '否'}")
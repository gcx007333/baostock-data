
# src/monitor/config_manager.py
"""
监控配置管理器
"""

import configparser
import os
from pathlib import Path
from typing import Any, Dict, List

class ConfigManager:
    """配置管理器"""
    
    def __init__(self, config_file: str = None):
        """
        初始化配置管理器
        
        Args:
            config_file: 配置文件路径，默认使用项目根目录的config.ini
        """
        if config_file is None:
            base_dir = Path(__file__).parent.parent.parent
            config_file = base_dir / "src" / "config.ini"
        
        self.config_file = Path(config_file)
        self.config = configparser.ConfigParser()
        
        # 设置默认值
        self._set_defaults()
        
        # 读取配置文件
        self.load_config()
    
    def _set_defaults(self):
        """设置默认配置"""
        self.config['monitor'] = {
            'interval': '300',
            'trade_start_am': '09:30',
            'trade_end_am': '11:30',
            'trade_start_pm': '13:00',
            'trade_end_pm': '15:00',
            'enabled': 'true',
            'max_pool_size': '100',
            'alert_threshold_ma5': '1.03',
            'alert_threshold_ma10': '1.03',
            'alert_threshold_daily_ma5': '1.005'
        }
        
        self.config['price_source'] = {
            'primary_source': 'sina',
            'fallback_sources': 'tencent,eastmoney',
            'timeout': '5',
            'max_retries': '3',
            'retry_delay': '1',
            'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        self.config['notification'] = {
            'email_enabled': 'false',
            'smtp_server': '',
            'smtp_port': '587',
            'smtp_username': '',
            'smtp_password': '',
            'from_email': '',
            'to_emails': '',
            'email_subject': '股票价格提醒',
            'wechat_enabled': 'false',
            'wechat_type': 'server_chan',
            'server_chan_sendkey': '',
            'wecom_webhook': ''
        }
        
        self.config['database'] = {
            'alert_history_table': 'alert_notifications',
            'alert_daily_limit': '1'
        }
        
        self.config['logging'] = {
            'monitor_log_level': 'INFO',
            'monitor_log_file': 'results/logs/monitor.log',
            'max_log_size': '10MB',
            'backup_count': '5'
        }
    
    def load_config(self):
        """加载配置文件"""
        if self.config_file.exists():
            self.config.read(self.config_file, encoding='utf-8')
    
    def save_config(self):
        """保存配置文件"""
        with open(self.config_file, 'w', encoding='utf-8') as f:
            self.config.write(f)
    
    def get_monitor_config(self) -> Dict[str, Any]:
        """获取监控配置"""
        return {
            'interval': self.config.getint('monitor', 'interval'),
            'trade_start_am': self.config.get('monitor', 'trade_start_am'),
            'trade_end_am': self.config.get('monitor', 'trade_end_am'),
            'trade_start_pm': self.config.get('monitor', 'trade_start_pm'),
            'trade_end_pm': self.config.get('monitor', 'trade_end_pm'),
            'enabled': self.config.getboolean('monitor', 'enabled'),
            'max_pool_size': self.config.getint('monitor', 'max_pool_size'),
            'alert_threshold_ma5': self.config.getfloat('monitor', 'alert_threshold_ma5'),
            'alert_threshold_ma10': self.config.getfloat('monitor', 'alert_threshold_ma10'),
            'alert_threshold_daily_ma5': self.config.getfloat('monitor', 'alert_threshold_daily_ma5')
        }
    
    def get_price_source_config(self) -> Dict[str, Any]:
        """获取价格源配置"""
        fallback_sources = self.config.get('price_source', 'fallback_sources')
        if fallback_sources:
            fallback_list = [s.strip() for s in fallback_sources.split(',')]
        else:
            fallback_list = []
        
        return {
            'primary_source': self.config.get('price_source', 'primary_source'),
            'fallback_sources': fallback_list,
            'timeout': self.config.getint('price_source', 'timeout'),
            'max_retries': self.config.getint('price_source', 'max_retries'),
            'retry_delay': self.config.getint('price_source', 'retry_delay'),
            'user_agent': self.config.get('price_source', 'user_agent')
        }
    
    def get_notification_config(self) -> Dict[str, Any]:
        """获取通知配置"""
        to_emails = self.config.get('notification', 'to_emails')
        if to_emails:
            email_list = [email.strip() for email in to_emails.split(',')]
        else:
            email_list = []
        
        return {
            'email_enabled': self.config.getboolean('notification', 'email_enabled'),
            'smtp_server': self.config.get('notification', 'smtp_server'),
            'smtp_port': self.config.getint('notification', 'smtp_port'),
            'smtp_username': self.config.get('notification', 'smtp_username'),
            'smtp_password': self.config.get('notification', 'smtp_password'),
            'from_email': self.config.get('notification', 'from_email'),
            'to_emails': email_list,
            'email_subject': self.config.get('notification', 'email_subject'),
            'wechat_enabled': self.config.getboolean('notification', 'wechat_enabled'),
            'wechat_type': self.config.get('notification', 'wechat_type'),
            'server_chan_sendkey': self.config.get('notification', 'server_chan_sendkey'),
            'wecom_webhook': self.config.get('notification', 'wecom_webhook')
        }
    
    def get_database_config(self) -> Dict[str, Any]:
        """获取数据库配置"""
        return {
            'alert_history_table': self.config.get('database', 'alert_history_table'),
            'alert_daily_limit': self.config.getint('database', 'alert_daily_limit')
        }
    
    def get_logging_config(self) -> Dict[str, Any]:
        """获取日志配置"""
        return {
            'monitor_log_level': self.config.get('logging', 'monitor_log_level'),
            'monitor_log_file': self.config.get('logging', 'monitor_log_file'),
            'max_log_size': self.config.get('logging', 'max_log_size'),
            'backup_count': self.config.getint('logging', 'backup_count')
        }
    
    def update_config(self, section: str, key: str, value: str):
        """更新配置项"""
        if section not in self.config:
            self.config[section] = {}
        
        self.config.set(section, key, str(value))
        self.save_config()
    
    def validate_config(self) -> List[str]:
        """验证配置，返回错误信息列表"""
        errors = []
        
        # 验证监控配置
        monitor_config = self.get_monitor_config()
        if monitor_config['interval'] < 60:
            errors.append("监控间隔不能小于60秒")
        
        # 验证通知配置
        notification_config = self.get_notification_config()
        if notification_config['email_enabled']:
            if not all([notification_config['smtp_server'], 
                       notification_config['from_email'], 
                       notification_config['to_emails']]):
                errors.append("邮件通知已启用，但SMTP服务器、发件人或收件人未配置")
        
        if notification_config['wechat_enabled']:
            if notification_config['wechat_type'] == 'server_chan':
                if not notification_config['server_chan_sendkey']:
                    errors.append("Server酱通知已启用，但SendKey未配置")
            elif notification_config['wechat_type'] == 'wecom':
                if not notification_config['wecom_webhook']:
                    errors.append("企业微信通知已启用，但Webhook未配置")
        
        return errors


# 测试代码
if __name__ == "__main__":
    config_manager = ConfigManager()
    
    print("监控配置:")
    print(config_manager.get_monitor_config())
    
    print("\n价格源配置:")
    print(config_manager.get_price_source_config())
    
    print("\n通知配置:")
    print(config_manager.get_notification_config())
    
    print("\n配置验证:")
    errors = config_manager.validate_config()
    if errors:
        print("配置错误:")
        for error in errors:
            print(f"  - {error}")
    else:
        print("配置验证通过")
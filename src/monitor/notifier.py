# src/monitor/notifier.py
"""
通知发送模块
支持邮件、微信等多种通知方式
"""

import smtplib
import logging
import requests
import json
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formatdate
from typing import Dict, List, Optional, Union
from datetime import datetime
from ..utils.logger import get_logger
import time

logger = get_logger('monitor')

class BaseNotifier:
    """通知器基类"""
    
    def __init__(self, config: Dict):
        """
        初始化通知器
        
        Args:
            config: 通知配置
        """
        self.config = config
        self.enabled = config.get('enabled', False)
        self.notifier_type = 'base'
        
        # 发送统计
        self.stats = {
            'total_sent': 0,
            'successful_sent': 0,
            'failed_sent': 0,
            'last_sent_time': None
        }
    
    def send(self, alert_data: Dict) -> bool:
        """
        发送通知（子类必须实现）
        
        Args:
            alert_data: 警报数据
            
        Returns:
            发送成功返回True，否则False
        """
        raise NotImplementedError("子类必须实现send方法")
    
    def format_message(self, alert_data: Dict) -> str:
        """
        格式化通知消息
        
        Args:
            alert_data: 警报数据
            
        Returns:
            格式化后的消息字符串
        """
        # 默认消息格式
        stock_code = alert_data.get('stock_code', '未知')
        stock_name = alert_data.get('stock_name', '未知')
        alert_type = alert_data.get('alert_type', '未知')
        current_price = alert_data.get('current_price', 0)
        trigger_price = alert_data.get('trigger_price', 0)
        current_low = alert_data.get('current_low', 0)
        check_time = alert_data.get('check_time', datetime.now())
        
        if isinstance(check_time, datetime):
            time_str = check_time.strftime('%Y-%m-%d %H:%M:%S')
        else:
            time_str = str(check_time)
        
        # 计算折扣幅度
        if trigger_price > 0:
            discount = (current_price - trigger_price) / trigger_price * 100
            discount_str = f"{discount:+.2f}%"
        else:
            discount_str = "N/A"
        
        message = f"""【股票价格警报】

股票: {stock_name} ({stock_code})
警报类型: {alert_type}
触发价格: ¥{trigger_price:.2f}
当前价格: ¥{current_price:.2f}
最低价格: ¥{current_low:.2f}
折扣幅度: {discount_str}
检查时间: {time_str}

详细信息:
- 月线MA5: ¥{alert_data.get('monthly_ma5', 'N/A')}
- 月线MA10: ¥{alert_data.get('monthly_ma10', 'N/A')}
- MA5触发价: ¥{alert_data.get('trigger_price_ma5', 'N/A')}
- MA10触发价: ¥{alert_data.get('trigger_price_ma10', 'N/A')}

注意: 此为系统自动通知，投资需谨慎。"""
        
        return message
    
    def get_stats(self) -> Dict:
        """获取统计信息"""
        success_rate = 0
        if self.stats['total_sent'] > 0:
            success_rate = self.stats['successful_sent'] / self.stats['total_sent']
        
        return {
            'notifier_type': self.notifier_type,
            'enabled': self.enabled,
            'total_sent': self.stats['total_sent'],
            'successful_sent': self.stats['successful_sent'],
            'failed_sent': self.stats['failed_sent'],
            'success_rate': f"{success_rate:.2%}",
            'last_sent_time': self.stats['last_sent_time']
        }


class EmailNotifier(BaseNotifier):
    """邮件通知器"""
    
    def __init__(self, config: Dict):
        super().__init__(config)
        self.notifier_type = 'email'
        
        # 邮件配置
        self.smtp_server = config.get('smtp_server', '')
        self.smtp_port = config.get('smtp_port', 587)
        self.smtp_username = config.get('smtp_username', '')
        self.smtp_password = config.get('smtp_password', '')
        self.from_email = config.get('from_email', '')
        self.to_emails = config.get('to_emails', [])
        self.subject = config.get('subject', '股票价格提醒')
        
        # 验证配置
        if self.enabled and not all([self.smtp_server, self.from_email, self.to_emails]):
            logger.warning("邮件通知已启用但配置不完整，将禁用邮件通知")
            self.enabled = False
    
    def send(self, alert_data: Dict) -> bool:
        """发送邮件通知"""
        if not self.enabled:
            logger.debug("邮件通知已禁用")
            return False
        
        self.stats['total_sent'] += 1
        
        try:
            # 准备邮件内容
            message = self.format_message(alert_data)
            html_message = self._format_html_message(alert_data)
            
            # 创建邮件
            msg = MIMEMultipart('alternative')
            msg['From'] = self.from_email
            msg['To'] = ', '.join(self.to_emails)
            msg['Subject'] = f"{self.subject} - {alert_data.get('stock_name')}"
            msg['Date'] = formatdate(localtime=True)
            
            # 添加文本和HTML版本
            msg.attach(MIMEText(message, 'plain', 'utf-8'))
            msg.attach(MIMEText(html_message, 'html', 'utf-8'))
            
            # 连接SMTP服务器并发送
            logger.info(f"发送邮件通知到 {', '.join(self.to_emails)}")
            
            # 根据端口选择加密方式
            if self.smtp_port == 465:
                # SSL连接
                server = smtplib.SMTP_SSL(self.smtp_server, self.smtp_port, timeout=10)
            else:
                # TLS连接
                server = smtplib.SMTP(self.smtp_server, self.smtp_port, timeout=10)
                server.starttls()
            
            # 登录
            if self.smtp_username and self.smtp_password:
                server.login(self.smtp_username, self.smtp_password)
            
            # 发送邮件
            server.sendmail(self.from_email, self.to_emails, msg.as_string())
            server.quit()
            
            self.stats['successful_sent'] += 1
            self.stats['last_sent_time'] = datetime.now()
            logger.info(f"邮件发送成功: {alert_data.get('stock_code')}")
            return True
            
        except Exception as e:
            self.stats['failed_sent'] += 1
            logger.error(f"邮件发送失败: {e}")
            return False
    
    def _format_html_message(self, alert_data: Dict) -> str:
        """格式化HTML邮件内容"""
        stock_code = alert_data.get('stock_code', '未知')
        stock_name = alert_data.get('stock_name', '未知')
        alert_type = alert_data.get('alert_type', '未知')
        current_price = alert_data.get('current_price', 0)
        trigger_price = alert_data.get('trigger_price', 0)
        current_low = alert_data.get('current_low', 0)
        check_time = alert_data.get('check_time', datetime.now())
        
        if isinstance(check_time, datetime):
            time_str = check_time.strftime('%Y-%m-%d %H:%M:%S')
        else:
            time_str = str(check_time)
        
        # 颜色标记
        if current_price <= trigger_price * 0.99:
            price_color = "red"
            price_icon = "🔴"
        elif current_price <= trigger_price * 1.01:
            price_color = "orange"
            price_icon = "🟠"
        else:
            price_color = "green"
            price_icon = "🟢"
        
        # 计算折扣
        if trigger_price > 0:
            discount = (current_price - trigger_price) / trigger_price * 100
            discount_str = f"{discount:+.2f}%"
            if discount < 0:
                discount_color = "red"
            else:
                discount_color = "green"
        else:
            discount_str = "N/A"
            discount_color = "gray"
        
        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <title>股票价格警报</title>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
                .container {{ max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #ddd; border-radius: 5px; }}
                .header {{ background-color: #f8f9fa; padding: 10px; border-radius: 5px; margin-bottom: 20px; }}
                .stock-info {{ margin-bottom: 20px; }}
                .price-info {{ background-color: #f0f8ff; padding: 15px; border-radius: 5px; margin-bottom: 20px; }}
                .alert-details {{ margin-bottom: 20px; }}
                .footer {{ margin-top: 30px; font-size: 12px; color: #666; text-align: center; }}
                .highlight {{ font-weight: bold; }}
                .red {{ color: #dc3545; }}
                .green {{ color: #28a745; }}
                .orange {{ color: #fd7e14; }}
                .blue {{ color: #007bff; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>📈 股票价格警报</h2>
                </div>
                
                <div class="stock-info">
                    <h3>{price_icon} {stock_name} ({stock_code})</h3>
                    <p><span class="highlight">警报类型:</span> <span class="blue">{alert_type}</span></p>
                </div>
                
                <div class="price-info">
                    <h4>价格信息</h4>
                    <table style="width:100%;">
                        <tr>
                            <td><span class="highlight">当前价格:</span></td>
                            <td><span class="{price_color} highlight">¥{current_price:.2f}</span></td>
                        </tr>
                        <tr>
                            <td><span class="highlight">最低价格:</span></td>
                            <td>¥{current_low:.2f}</td>
                        </tr>
                        <tr>
                            <td><span class="highlight">触发价格:</span></td>
                            <td>¥{trigger_price:.2f}</td>
                        </tr>
                        <tr>
                            <td><span class="highlight">折扣幅度:</span></td>
                            <td><span class="{discount_color}">{discount_str}</span></td>
                        </tr>
                    </table>
                </div>
                
                <div class="alert-details">
                    <h4>详细数据</h4>
                    <table style="width:100%;">
                        <tr>
                            <td>月线MA5:</td>
                            <td>¥{alert_data.get('monthly_ma5', 'N/A')}</td>
                        </tr>
                        <tr>
                            <td>月线MA10:</td>
                            <td>¥{alert_data.get('monthly_ma10', 'N/A')}</td>
                        </tr>
                        <tr>
                            <td>MA5触发价:</td>
                            <td>¥{alert_data.get('trigger_price_ma5', 'N/A')}</td>
                        </tr>
                        <tr>
                            <td>MA10触发价:</td>
                            <td>¥{alert_data.get('trigger_price_ma10', 'N/A')}</td>
                        </tr>
                    </table>
                </div>
                
                <div class="footer">
                    <p>检查时间: {time_str}</p>
                    <p style="color: #888; font-style: italic;">
                        💡 此为系统自动通知，投资有风险，决策需谨慎。
                    </p>
                    <p style="color: #aaa; font-size: 10px;">
                        Baostock-data 监控系统 | 自动生成
                    </p>
                </div>
            </div>
        </body>
        </html>
        """
        
        return html


class WeChatNotifier(BaseNotifier):
    """微信通知器"""
    
    def __init__(self, config: Dict):
        super().__init__(config)
        self.notifier_type = 'wechat'
        
        # 微信配置
        self.wechat_type = config.get('wechat_type', 'server_chan')  # server_chan 或 wecom
        self.server_chan_sendkey = config.get('server_chan_sendkey', '')
        self.wecom_webhook = config.get('wecom_webhook', '')
        
        # 验证配置
        if self.enabled:
            if self.wechat_type == 'server_chan' and not self.server_chan_sendkey:
                logger.warning("Server酱通知已启用但SendKey未配置")
                self.enabled = False
            elif self.wechat_type == 'wecom' and not self.wecom_webhook:
                logger.warning("企业微信通知已启用但Webhook未配置")
                self.enabled = False
    
    def send(self, alert_data: Dict) -> bool:
        """发送微信通知"""
        if not self.enabled:
            logger.debug("微信通知已禁用")
            return False
        
        self.stats['total_sent'] += 1
        
        try:
            if self.wechat_type == 'server_chan':
                return self._send_server_chan(alert_data)
            elif self.wechat_type == 'wecom':
                return self._send_wecom(alert_data)
            else:
                logger.error(f"不支持的微信通知类型: {self.wechat_type}")
                return False
                
        except Exception as e:
            self.stats['failed_sent'] += 1
            logger.error(f"微信通知发送失败: {e}")
            return False
    
    def _send_server_chan(self, alert_data: Dict) -> bool:
        """通过Server酱发送"""
        try:
            stock_code = alert_data.get('stock_code', '')
            stock_name = alert_data.get('stock_name', '')
            current_price = alert_data.get('current_price', 0)
            trigger_price = alert_data.get('trigger_price', 0)
            
            # 计算折扣
            if trigger_price > 0:
                discount = (current_price - trigger_price) / trigger_price * 100
                discount_str = f"{discount:+.2f}%"
            else:
                discount_str = "N/A"
            
            # Server酱消息格式
            title = f"📈 {stock_name} 价格提醒"
            content = f"""
## {stock_name} ({stock_code})
            
**当前价格:** {current_price:.2f}元  
**触发价格:** {trigger_price:.2f}元  
**距离均线:** {discount_str}
            
[点击查看详情](http://quote.eastmoney.com/{stock_code.replace('.', '')}.html)
            """
            
            url = f"https://sctapi.ftqq.com/{self.server_chan_sendkey}.send"
            data = {
                "title": title,
                "desp": content,
                "channel": 9  # 9表示同时发送到微信和手机
            }
            
            response = requests.post(url, data=data, timeout=10)
            response.raise_for_status()
            
            result = response.json()
            if result.get('code') == 0:
                self.stats['successful_sent'] += 1
                self.stats['last_sent_time'] = datetime.now()
                logger.info(f"Server酱通知发送成功: {stock_code}")
                return True
            else:
                logger.error(f"Server酱返回错误: {result}")
                return False
                
        except Exception as e:
            logger.error(f"Server酱发送失败: {e}")
            return False
    
    def _send_wecom(self, alert_data: Dict) -> bool:
        """通过企业微信发送"""
        try:
            stock_code = alert_data.get('stock_code', '')
            stock_name = alert_data.get('stock_name', '')
            current_price = alert_data.get('current_price', 0)
            trigger_price = alert_data.get('trigger_price', 0)
            alert_type = alert_data.get('alert_type', '未知')
            
            # 计算折扣
            if trigger_price > 0:
                discount = (current_price - trigger_price) / trigger_price * 100
                discount_str = f"{discount:+.2f}%"
            else:
                discount_str = "N/A"
            
            # 企业微信消息格式
            message = {
                "msgtype": "markdown",
                "markdown": {
                    "content": f"""## 🚨 股票价格提醒
                    
**股票:** {stock_name} ({stock_code})  
**警报类型:** {alert_type}  
**当前价格:** {current_price:.2f}元  
**触发价格:** {trigger_price:.2f}元  
**折扣幅度:** {discount_str}  
**检查时间:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
                    
> 此为自动提醒，请注意投资风险。
                    
[查看详情](http://quote.eastmoney.com/{stock_code.replace('.', '')}.html)"""
                }
            }
            
            response = requests.post(self.wecom_webhook, 
                                   json=message, 
                                   timeout=10)
            response.raise_for_status()
            
            result = response.json()
            if result.get('errcode') == 0:
                self.stats['successful_sent'] += 1
                self.stats['last_sent_time'] = datetime.now()
                logger.info(f"企业微信通知发送成功: {stock_code}")
                return True
            else:
                logger.error(f"企业微信返回错误: {result}")
                return False
                
        except Exception as e:
            logger.error(f"企业微信发送失败: {e}")
            return False


class ConsoleNotifier(BaseNotifier):
    """控制台通知器（用于测试）"""
    
    def __init__(self, config: Dict):
        super().__init__(config)
        self.notifier_type = 'console'
        self.enabled = True  # 控制台通知始终启用
    
    def send(self, alert_data: Dict) -> bool:
        """发送控制台通知"""
        self.stats['total_sent'] += 1
        
        try:
            message = self.format_message(alert_data)
            
            # 添加分隔线
            separator = "=" * 60
            print(f"\n{separator}")
            print("控制台通知:")
            print(f"{separator}")
            print(message)
            print(f"{separator}\n")
            
            self.stats['successful_sent'] += 1
            self.stats['last_sent_time'] = datetime.now()
            return True
            
        except Exception as e:
            self.stats['failed_sent'] += 1
            logger.error(f"控制台通知失败: {e}")
            return False


class NotificationManager:
    """通知管理器，管理多种通知方式"""
    
    def __init__(self, config: Dict):
        """
        初始化通知管理器
        
        Args:
            config: 通知配置字典
        """
        self.notifiers = []
        self.config = config
        
        # 初始化各种通知器
        self._init_notifiers()
        
        # 统计
        self.stats = {
            'total_alerts': 0,
            'total_notifications_sent': 0
        }
    
    def _init_notifiers(self):
        """初始化所有通知器"""
        # 控制台通知器（始终启用，用于调试）
        console_config = {'enabled': True}
        self.notifiers.append(ConsoleNotifier(console_config))
        
        # 邮件通知器
        email_config = {
            'enabled': self.config.get('email_enabled', False),
            'smtp_server': self.config.get('smtp_server', ''),
            'smtp_port': self.config.get('smtp_port', 587),
            'smtp_username': self.config.get('smtp_username', ''),
            'smtp_password': self.config.get('smtp_password', ''),
            'from_email': self.config.get('from_email', ''),
            'to_emails': self.config.get('to_emails', []),
            'subject': self.config.get('email_subject', '股票价格提醒')
        }
        
        if email_config['enabled']:
            self.notifiers.append(EmailNotifier(email_config))
        
        # 微信通知器
        wechat_config = {
            'enabled': self.config.get('wechat_enabled', False),
            'wechat_type': self.config.get('wechat_type', 'server_chan'),
            'server_chan_sendkey': self.config.get('server_chan_sendkey', ''),
            'wecom_webhook': self.config.get('wecom_webhook', '')
        }
        
        if wechat_config['enabled']:
            self.notifiers.append(WeChatNotifier(wechat_config))
        
        # 记录启用的通知器
        enabled_notifiers = [n.notifier_type for n in self.notifiers if n.enabled]
        logger.info(f"已启用通知器: {', '.join(enabled_notifiers)}")
    
    def send_alert(self, alert_data: Dict) -> bool:
        """
        发送警报通知（通过所有启用的通知器）
        
        Args:
            alert_data: 警报数据
            
        Returns:
            至少有一个通知器发送成功返回True，否则False
        """
        self.stats['total_alerts'] += 1
        
        success_count = 0
        total_attempts = 0
        
        for notifier in self.notifiers:
            if notifier.enabled:
                total_attempts += 1
                if notifier.send(alert_data):
                    success_count += 1
                    # 记录通知方式
                    alert_data['notified_via'] = notifier.notifier_type
        
        success = success_count > 0
        if success:
            self.stats['total_notifications_sent'] += 1
        
        logger.info(f"警报通知结果: {success_count}/{total_attempts} 个通知器发送成功")
        return success
    
    def get_stats(self) -> Dict:
        """获取统计信息"""
        notifier_stats = {}
        for notifier in self.notifiers:
            if notifier.enabled:
                notifier_stats[notifier.notifier_type] = notifier.get_stats()
        
        return {
            'total_alerts': self.stats['total_alerts'],
            'total_notifications_sent': self.stats['total_notifications_sent'],
            'notifiers': notifier_stats
        }


# 测试代码
if __name__ == "__main__":
    import sys
    import os
    
    # 添加项目根目录到Python路径
    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    
    # 配置日志
    logging.basicConfig(level=logging.INFO)
    
    # 测试数据
    test_alert_data = {
        'stock_code': '600519.SH',
        'stock_name': '贵州茅台',
        'alert_type': 'ma5',
        'current_price': 1795.0,
        'current_low': 1790.0,
        'trigger_price': 1800.0,
        'monthly_ma5': 1800.0,
        'monthly_ma10': 1750.0,
        'trigger_price_ma5': 1800.0,
        'trigger_price_ma10': 1750.0,
        'check_time': datetime.now()
    }
    
    # 测试配置
    test_config = {
        'email_enabled': False,
        'smtp_server': 'smtp.example.com',
        'smtp_port': 587,
        'smtp_username': 'user@example.com',
        'smtp_password': 'password',
        'from_email': 'alert@example.com',
        'to_emails': ['test@example.com'],
        'email_subject': '测试警报',
        
        'wechat_enabled': True,
        'wechat_type': 'server_chan',
        'server_chan_sendkey': 'SCT313463TwOTPWCq3LfWKjc5zy7kCiKkc'
    }
    
    print("测试通知管理器:")
    manager = NotificationManager(test_config)
    
    print("\n发送测试警报...")
    success = manager.send_alert(test_alert_data)
    print(f"发送结果: {'成功' if success else '失败'}")
    
    print("\n通知统计:")
    stats = manager.get_stats()
    for key, value in stats.items():
        if key == 'notifiers':
            print(f"  {key}:")
            for notifier_type, notifier_stats in value.items():
                print(f"    {notifier_type}: {notifier_stats}")
        else:
            print(f"  {key}: {value}")
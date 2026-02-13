# scripts/test_notification.py
#!/usr/bin/env python3
"""
测试通知功能
"""

import sys
import os
from datetime import datetime
from pathlib import Path

# 添加项目根目录到Python路径
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.monitor.notifier import NotificationManager
from src.monitor.config_manager import ConfigManager

def test_email_notification():
    """测试邮件通知"""
    print("测试邮件通知...")
    
    # 加载配置
    config_manager = ConfigManager()
    notification_config = config_manager.get_notification_config()
    
    if not notification_config['email_enabled']:
        print("邮件通知未启用，请在config.ini中启用")
        return False
    
    # 创建测试数据
    test_alert_data = {
        'stock_code': '600519.SH',
        'stock_name': '贵州茅台(测试)',
        'alert_type': 'ma5',
        'current_price': 1795.50,
        'current_low': 1790.00,
        'trigger_price': 1800.00,
        'monthly_ma5': 1800.00,
        'monthly_ma10': 1750.00,
        'trigger_price_ma5': 1800.00,
        'trigger_price_ma10': 1750.00,
        'check_time': datetime.now()
    }
    
    # 发送测试通知
    manager = NotificationManager(notification_config)
    success = manager.send_alert(test_alert_data)
    
    if success:
        print("✓ 邮件通知测试成功")
        return True
    else:
        print("✗ 邮件通知测试失败")
        return False

def test_wechat_notification():
    """测试微信通知"""
    print("测试微信通知...")
    
    # 加载配置
    config_manager = ConfigManager()
    notification_config = config_manager.get_notification_config()
    
    if not notification_config['wechat_enabled']:
        print("微信通知未启用，请在config.ini中启用")
        return False
    
    # 创建测试数据
    test_alert_data = {
        'stock_code': '000001.SZ',
        'stock_name': '平安银行(测试)',
        'alert_type': 'ma10',
        'current_price': 12.50,
        'current_low': 12.30,
        'trigger_price': 12.80,
        'monthly_ma5': 13.00,
        'monthly_ma10': 12.80,
        'trigger_price_ma5': 13.00,
        'trigger_price_ma10': 12.80,
        'check_time': datetime.now()
    }
    
    # 发送测试通知
    manager = NotificationManager(notification_config)
    success = manager.send_alert(test_alert_data)
    
    if success:
        print("✓ 微信通知测试成功")
        return True
    else:
        print("✗ 微信通知测试失败")
        return False

def test_console_notification():
    """测试控制台通知"""
    print("测试控制台通知...")
    
    # 创建测试数据
    test_alert_data = {
        'stock_code': '300750.SZ',
        'stock_name': '宁德时代(测试)',
        'alert_type': 'ma5',
        'current_price': 210.50,
        'current_low': 208.00,
        'trigger_price': 215.00,
        'monthly_ma5': 215.00,
        'monthly_ma10': 200.00,
        'trigger_price_ma5': 215.00,
        'trigger_price_ma10': 200.00,
        'check_time': datetime.now()
    }
    
    # 发送测试通知
    manager = NotificationManager({'email_enabled': False, 'wechat_enabled': False})
    success = manager.send_alert(test_alert_data)
    
    if success:
        print("✓ 控制台通知测试成功")
        return True
    else:
        print("✗ 控制台通知测试失败")
        return False

def main():
    """主测试函数"""
    print("=" * 60)
    print("通知功能测试")
    print("=" * 60)
    
    results = []
    
    # 测试控制台通知（总是运行）
    results.append(('控制台通知', test_console_notification()))
    
    print("\n" + "-" * 60)
    
    # 测试邮件通知
    email_test = input("测试邮件通知？(y/n): ").lower() == 'y'
    if email_test:
        results.append(('邮件通知', test_email_notification()))
    
    print("\n" + "-" * 60)
    
    # 测试微信通知
    wechat_test = input("测试微信通知？(y/n): ").lower() == 'y'
    if wechat_test:
        results.append(('微信通知', test_wechat_notification()))
    
    # 显示结果
    print("\n" + "=" * 60)
    print("测试结果:")
    print("-" * 60)
    
    all_passed = True
    for name, passed in results:
        status = "✓ 通过" if passed else "✗ 失败"
        print(f"{name}: {status}")
        if not passed:
            all_passed = False
    
    print("-" * 60)
    print(f"总体结果: {'✓ 全部通过' if all_passed else '✗ 部分失败'}")
    
    return 0 if all_passed else 1

if __name__ == "__main__":
    sys.exit(main())
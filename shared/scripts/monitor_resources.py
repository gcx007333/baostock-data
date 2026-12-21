#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
资源监控脚本 - 可选，用于监控系统资源使用
"""

import psutil
import time
import os
from datetime import datetime

def monitor_resources(log_dir, interval=30, duration=3600):
    """监控系统资源"""
    log_file = os.path.join(log_dir, f'resource_monitor_{datetime.now().strftime("%Y%m%d")}.log')
    
    with open(log_file, 'w', encoding='utf-8') as f:
        f.write(f"Resource Monitor Started: {datetime.now()}\n")
        f.write(f"{'='*60}\n")
        f.write(f"{'Time':<10} {'CPU%':<8} {'Mem%':<8} {'MemAvail(MB)':<15} {'Swap%':<8}\n")
        f.write(f"{'-'*60}\n")
        
        start_time = time.time()
        while time.time() - start_time < duration:
            cpu_percent = psutil.cpu_percent(interval=1)
            memory = psutil.virtual_memory()
            swap = psutil.swap_memory()
            
            f.write(f"{datetime.now().strftime('%H:%M:%S'):<10} "
                   f"{cpu_percent:<8.1f} "
                   f"{memory.percent:<8.1f} "
                   f"{memory.available/1024/1024:<15.0f} "
                   f"{swap.percent:<8.1f}\n")
            f.flush()
            
            # 告警
            if memory.percent > 85:
                print(f"⚠️ Memory usage high: {memory.percent}%")
            if cpu_percent > 90:
                print(f"⚠️ CPU usage high: {cpu_percent}%")
            
            time.sleep(interval)

if __name__ == '__main__':
    log_dir = r'D:\projects\Baostock-data\shared\logs'
    os.makedirs(log_dir, exist_ok=True)
    monitor_resources(log_dir)
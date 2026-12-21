#scripts/download_kline_parallel.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分组并行下载K线数据脚本 - Windows兼容版
详细日志写文件，进度条显示在控制台
"""

import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from src.data.database import BaoStockDatabase
import argparse
from datetime import datetime
import subprocess
import time
import threading
import tempfile
from tqdm import tqdm
import signal
import re

from src.utils.logger import logger

running_processes = []
shutdown_flag = False

def signal_handler(sig, frame):
    global shutdown_flag, running_processes
    print("\n\n⚠️  接收到中断信号，正在终止所有子进程...")
    shutdown_flag = True
    
    for proc in running_processes:
        if proc.poll() is None:
            proc.terminate()
    
    time.sleep(2)
    for proc in running_processes:
        if proc.poll() is None:
            if hasattr(proc, '_log_file'):
                try:
                    proc._log_file.close()
                except:
                    pass
            proc.kill()
    
    print("所有进程已终止")
    sys.exit(0)

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

def parse_args():
    parser = argparse.ArgumentParser(description='分组并行下载K线数据')
    parser.add_argument('--all-stocks', action='store_true', required=True)
    parser.add_argument('--end-date', type=str, default=datetime.now().strftime('%Y-%m-%d'))
    parser.add_argument('--start-date', type=str, default=None)
    parser.add_argument('--frequency', type=str, default='d',
                       choices=['d', 'w', 'm', '5', '15', '30', '60'])
    parser.add_argument('--mode', type=str, default='incremental',
                       choices=['initial', 'incremental'])
    parser.add_argument('--groups', type=int, default=4)
    parser.add_argument('--group-index', type=int)
    parser.add_argument('--single-window', action='store_true')
    parser.add_argument('--no-wait', action='store_true')
    return parser.parse_args()

def get_stock_list(mode='incremental', frequency='d'):
    db = BaoStockDatabase()
    print(f"数据库: {db.database}, 服务器: {db.server}")
    try:
        cursor = db.conn.cursor()
        cursor.execute("SELECT [code] FROM stock_basic WHERE [status] = 1 ORDER BY [code]")
        all_stocks = [row['code'] for row in cursor.fetchall()]
        
        if mode == 'initial':
            table_name_map = {
                'd': 'kline_daily', 'w': 'kline_weekly', 'm': 'kline_monthly',
                '5': 'kline_5min', '15': 'kline_15min', '30': 'kline_30min', '60': 'kline_60min'
            }
            table_name = table_name_map.get(frequency, 'kline_daily')
            cursor.execute(f"SELECT DISTINCT [code] FROM {table_name}")
            existing_codes = {row['code'] for row in cursor.fetchall()}
            filtered = [c for c in all_stocks if c not in existing_codes]
            print(f"全量模式：总{len(all_stocks)}，已有{len(existing_codes)}，待下载{len(filtered)}")
            db.conn.close()
            return filtered
        db.conn.close()
        return all_stocks
    except Exception as e:
        print(f"获取股票列表失败: {e}")
        return []

def split_stocks_equally(stocks, total_groups):
    if not stocks:
        return []
    total = len(stocks)
    base_size = total // total_groups
    remainder = total % total_groups
    groups = []
    start = 0
    for i in range(total_groups):
        size = base_size + (1 if i < remainder else 0)
        group = stocks[start:start + size]
        groups.append(group)
        if group:
            print(f"  组 {i}: {len(group)} 只, {group[0]} ~ {group[-1]}")
        start += size
    return groups

def create_stock_file(stocks, group_idx):
    fd, temp_file = tempfile.mkstemp(suffix=f'_group_{group_idx}.txt', prefix='baostock_', text=True)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        for stock in stocks:
            f.write(f"{stock}\n")
    return temp_file

def run_group_process(group_stocks, group_idx, total_groups, end_date, frequency, mode, start_date=None):
    temp_file = create_stock_file(group_stocks, group_idx)
    
    python_exe = sys.executable
    script_path = os.path.join(os.path.dirname(__file__), 'download_kline.py')
    
    cmd = [
        python_exe, '-u',
        script_path,
        '--stock-file', temp_file,
        '--end-date', end_date,
        '--frequency', frequency,
        '--mode', mode,
        '--group-index', str(group_idx),
        '--total-groups', str(total_groups),
        '--single-window'
    ]
    if start_date:
        cmd.extend(['--start-date', start_date])
    
    log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'logs')
    os.makedirs(log_dir, exist_ok=True)
    
    env = os.environ.copy()
    env['PYTHONPATH'] = os.path.dirname(os.path.dirname(__file__))
    env['BAOSTOCK_GROUP_INDEX'] = str(group_idx)
    env['PYTHONUNBUFFERED'] = '1'
    env['BAOSTOCK_LOG_DIR'] = log_dir  # ✅ 统一日志目录
    
    log_filename = os.path.join(log_dir, f'download_group_{group_idx}.log')
    log_file = open(log_filename, 'w', encoding='utf-8', buffering=1)
    
    log_file.write(f"启动时间: {datetime.now()}\n")
    log_file.write(f"股票数量: {len(group_stocks)}\n")
    log_file.write(f"频率: {frequency}\n")
    log_file.write(f"{'='*60}\n\n")
    log_file.flush()
    
    process = subprocess.Popen(
        cmd, env=env,
        stdout=log_file, stderr=subprocess.STDOUT,
        universal_newlines=True, bufsize=1,
        cwd=os.path.dirname(os.path.dirname(__file__))
    )
    
    process._log_file = log_file
    process._log_filename = log_filename
    process._total_stocks = len(group_stocks)
    
    return process, temp_file

def read_progress_from_log(log_path):
    """从日志文件读取最新的 [PROGRESS]"""
    try:
        if not os.path.exists(log_path):
            return None
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            f.seek(0, 2)
            size = f.tell()
            if size == 0:
                return None
            read_size = min(8192, size)
            f.seek(max(0, size - read_size))
            content = f.read()
        
        matches = re.findall(r'\[PROGRESS\]\s*(\d+)/(\d+)', content)
        if matches:
            return int(matches[-1][0]), int(matches[-1][1])
    except:
        pass
    return None

def launch_group_windows(total_groups, end_date, frequency, mode, start_date=None, wait=True):
    project_root = os.path.dirname(os.path.dirname(__file__))
    
    print(f"\n{'='*60}")
    print(f"🚀 启动 {total_groups} 个下载进程")
    print(f"{'='*60}")
    
    print("\n1. 获取股票列表...")
    all_stocks = get_stock_list(mode=mode, frequency=frequency)
    if not all_stocks:
        print("❌ 没有需要下载的股票")
        return False
    
    print(f"总股票数: {len(all_stocks)}")
    
    print("\n2. 分配股票到各组...")
    groups = split_stocks_equally(all_stocks, total_groups)
    
    print(f"\n3. 启动 {total_groups} 个进程...")
    
    processes = []
    for group_idx, group_stocks in enumerate(groups):
        if not group_stocks:
            continue
        
        process, temp_file = run_group_process(
            group_stocks, group_idx, total_groups,
            end_date, frequency, mode, start_date
        )
        
        processes.append({
            'process': process,
            'group_idx': group_idx,
            'temp_file': temp_file,
            'pid': process.pid,
            'log_path': process._log_filename,
            'total': len(group_stocks)
        })
        running_processes.append(process)
        
        print(f"  组 {group_idx} 已启动 (PID: {process.pid})")
        time.sleep(2)
    
    print(f"\n✅ 所有 {len(processes)} 组已启动")
    print(f"📁 日志: {os.path.join(project_root, 'logs')}")
    
    if wait:
        print(f"\n⏳ 等待完成...\n")
        
        pbars = {}
        for p in processes:
            g_idx = p['group_idx']
            pbars[g_idx] = tqdm(
                total=p['total'], desc=f"组{g_idx}", position=g_idx, unit="只",
                bar_format='{desc}: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]'
            )
        
        completed = set()
        
        while processes and not shutdown_flag:
            for p in processes:
                g_idx = p['group_idx']
                if g_idx in completed:
                    continue
                progress = read_progress_from_log(p['log_path'])
                if progress:
                    current, total = progress
                    if g_idx in pbars and current > pbars[g_idx].n:
                        pbars[g_idx].n = current
                        pbars[g_idx].refresh()
            
            for p in processes[:]:
                if p['process'].poll() is not None:
                    g_idx = p['group_idx']
                    
                    progress = read_progress_from_log(p['log_path'])
                    if progress:
                        current, _ = progress
                        if g_idx in pbars:
                            pbars[g_idx].n = max(pbars[g_idx].n, current)
                            pbars[g_idx].refresh()
                    
                    if g_idx in pbars:
                        pbars[g_idx].close()
                    
                    returncode = p['process'].returncode
                    completed.add(g_idx)
                    status = "✅" if returncode == 0 else "❌"
                    tqdm.write(f"{status} 组 {g_idx} 完成 (PID: {p['pid']})")
                    
                    if hasattr(p['process'], '_log_file'):
                        try:
                            p['process']._log_file.close()
                        except:
                            pass
                    
                    running_processes.remove(p['process'])
                    processes.remove(p)
                    
                    try:
                        os.remove(p['temp_file'])
                    except:
                        pass
            
            time.sleep(0.5)
        
        if shutdown_flag:
            for p in processes:
                if hasattr(p['process'], '_log_file'):
                    try:
                        p['process']._log_file.close()
                    except:
                        pass
            print(f"\n⚠️ 中断，已完成 {len(completed)} 个进程")
        else:
            print(f"\n✅ 所有 {len(completed)} 个进程已完成")
        
        print(f"\n🎉 完成！日志: {os.path.join(project_root, 'logs')}")
    else:
        print(f"\nℹ️ 后台运行中")
    
    return True

def main():
    args = parse_args()
    
    if not args.all_stocks:
        logger.error("请使用 --all-stocks 参数")
        return

    if args.groups >= 1 and args.group_index is None and not args.single_window:
        if os.environ.get('BAOSTOCK_GROUP_LAUNCHED') != '1':
            os.environ['BAOSTOCK_GROUP_LAUNCHED'] = '1'
            launch_group_windows(
                args.groups, args.end_date, args.frequency, args.mode,
                start_date=args.start_date, wait=not args.no_wait
            )
            return
        else:
            os.environ.pop('BAOSTOCK_GROUP_LAUNCHED', None)

    if args.group_index is not None:
        logger.info(f"单组模式 - 组 {args.group_index}/{args.groups}")
        stocks_to_update = get_stock_list(mode=args.mode, frequency=args.frequency)
        if not stocks_to_update:
            return
        groups = split_stocks_equally(stocks_to_update, args.groups)
        group_stocks = groups[args.group_index]
        temp_file = create_stock_file(group_stocks, args.group_index)
        
        log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'logs')
        os.makedirs(log_dir, exist_ok=True)
        
        env = os.environ.copy()
        env['BAOSTOCK_GROUP_INDEX'] = str(args.group_index)
        env['BAOSTOCK_LOG_DIR'] = log_dir
        
        cmd = [sys.executable, '-u', os.path.join(os.path.dirname(__file__), 'download_kline.py'),
               '--stock-file', temp_file, '--end-date', args.end_date,
               '--frequency', args.frequency, '--mode', args.mode,
               '--group-index', str(args.group_index), '--total-groups', str(args.groups)]
        if args.start_date:
            cmd.extend(['--start-date', args.start_date])
        
        log_filename = os.path.join(log_dir, f'download_single_group_{args.group_index}.log')
        with open(log_filename, 'w', encoding='utf-8', buffering=1) as lf:
            subprocess.Popen(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT, 
                           universal_newlines=True, bufsize=1).wait()
        
        try:
            os.remove(temp_file)
        except:
            pass
        logger.info(f"✅ 完成")
        return

    # 单进程模式
    logger.info("单进程模式")
    stocks = get_stock_list(mode=args.mode, frequency=args.frequency)
    if not stocks:
        return
    temp_file = create_stock_file(stocks, 0)
    
    log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'logs')
    os.makedirs(log_dir, exist_ok=True)
    
    env = os.environ.copy()
    env['BAOSTOCK_LOG_DIR'] = log_dir
    
    cmd = [sys.executable, '-u', os.path.join(os.path.dirname(__file__), 'download_kline.py'),
           '--stock-file', temp_file, '--end-date', args.end_date,
           '--frequency', args.frequency, '--mode', args.mode]
    if args.start_date:
        cmd.extend(['--start-date', args.start_date])
    
    log_filename = os.path.join(log_dir, 'download_single_process.log')
    with open(log_filename, 'w', encoding='utf-8', buffering=1) as lf:
        subprocess.Popen(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT,
                       universal_newlines=True, bufsize=1).wait()
    
    try:
        os.remove(temp_file)
    except:
        pass

if __name__ == '__main__':
    main()
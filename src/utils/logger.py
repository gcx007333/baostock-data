#src/utils/logger.py
#!/usr/bin/env python3
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

_configured_loggers = {}

def get_process_info():
    try:
        import multiprocessing
        process_id = os.getpid()
        group_idx = os.environ.get('BAOSTOCK_GROUP_INDEX', 'main')
        current = multiprocessing.current_process()
        process_name = current.name
        return {'pid': process_id, 'group': group_idx, 'name': process_name}
    except:
        return {'pid': 0, 'group': 'main', 'name': 'unknown'}

def setup_logger(name='baostock', log_file=None, level=logging.INFO,
                 max_size=10*1024*1024, backup_count=5, process_safe=True):
    
    if name in _configured_loggers:
        return _configured_loggers[name]
    
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    if logger.handlers:
        _configured_loggers[name] = logger
        return logger
    
    custom_log_dir = os.environ.get('BAOSTOCK_LOG_DIR', None)
    
    if log_file is None:
        if process_safe:
            proc_info = get_process_info()
            base_name = 'baostock' if name == 'baostock' else name
            if custom_log_dir:
                log_file = os.path.join(custom_log_dir, 
                    f'{base_name}_group{proc_info["group"]}_pid{proc_info["pid"]}.log')
            else:
                log_file = f'results/logs/{base_name}_group{proc_info["group"]}_pid{proc_info["pid"]}.log'
        else:
            if custom_log_dir:
                log_file = os.path.join(custom_log_dir, f'{name}.log')
            else:
                log_file = f'results/logs/{name}.log'
    
    log_dir = os.path.dirname(log_file)
    if log_dir and not os.path.exists(log_dir):
        os.makedirs(log_dir, exist_ok=True)
    
    use_rotating = not process_safe
    
    if use_rotating:
        file_handler = RotatingFileHandler(log_file, maxBytes=max_size, backupCount=backup_count, encoding='utf-8')
    else:
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
    
    file_handler.setLevel(level)
    
    proc_info = get_process_info()
    file_formatter = logging.Formatter(
        f'%(asctime)s - %(levelname)s - [组{proc_info["group"]}:PID{proc_info["pid"]}] - %(message)s'
    )
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    
    if os.name == 'nt':
        console_formatter = logging.Formatter(
            f'%(asctime)s - %(levelname)s - [组{proc_info["group"]}] - %(message)s'
        )
    else:
        console_formatter = logging.Formatter(
            f'%(asctime)s - %(levelname)s - [组{proc_info["group"]}:PID{proc_info["pid"]}] - %(message)s'
        )
    
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)
    
    logger.propagate = False
    _configured_loggers[name] = logger
    return logger

def get_logger(name='baostock', process_safe=True):
    return setup_logger(name, process_safe=process_safe)

logger = get_logger(process_safe=True)
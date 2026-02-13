# src/utils/logger.py
import logging
import os
from logging.handlers import RotatingFileHandler
from typing import Optional, Dict

# 全局变量存储已创建的日志记录器
_configured_loggers = {}

def setup_logger(name: str = 'baostock', 
                 log_file: str = None,
                 level: int = logging.INFO,
                 max_size: int = 10*1024*1024,
                 backup_count: int = 5) -> logging.Logger:
    """
    设置日志记录器（单例模式，避免重复配置）
    
    Args:
        name: 日志记录器名称
        log_file: 日志文件路径
        level: 日志级别
        max_size: 最大文件大小（字节）
        backup_count: 备份文件数量
    
    Returns:
        logging.Logger: 配置好的日志记录器
    """
    # 如果已经配置过，直接返回
    if name in _configured_loggers:
        return _configured_loggers[name]
    
    # 创建日志记录器
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # 避免重复添加处理器
    if logger.handlers:
        _configured_loggers[name] = logger
        return logger
    
    # 默认日志文件路径
    if log_file is None:
        if name == 'monitor':
            log_file = 'results/logs/monitor.log'
        elif name == 'baostock':
            log_file = 'results/logs/baostock.log'
        else:
            log_file = f'results/logs/{name}.log'
    
    # 创建日志目录
    log_dir = os.path.dirname(log_file)
    if log_dir and not os.path.exists(log_dir):
        os.makedirs(log_dir, exist_ok=True)
    
    # 文件处理器（按大小轮转）
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=max_size,
        backupCount=backup_count,
        encoding='utf-8'
    )
    file_handler.setLevel(level)
    
    # 格式化器
    file_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s'
    )
    file_handler.setFormatter(file_formatter)
    
    # 控制台处理器
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s'
    )
    console_handler.setFormatter(console_formatter)
    
    # 添加处理器
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    # 避免传递给父记录器（防止重复输出）
    logger.propagate = False
    
    # 缓存记录器
    _configured_loggers[name] = logger
    
    return logger


# 快捷函数
def get_logger(name: str = 'baostock') -> logging.Logger:
    """获取或创建日志记录器"""
    return setup_logger(name)


logger = setup_logger()
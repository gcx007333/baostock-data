"""
Scripts for command-line operations
"""

from .download_kline import main as download_kline_main
from .update_indicators import main as update_indicators_main
from .update_all import main as update_all_indicators_main
from .start_monitor import main as start_monitor_main
from .download_kline_parallel import main as download_kline_parallel_main

__all__ = ["download_kline_main", "download_kline_parallel_main", "update_indicators_main", "update_all_indicators_main", "start_monitor_main"]
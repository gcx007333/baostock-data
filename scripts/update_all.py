#!/usr/bin/env python3
"""
Baostock数据完整更新脚本 - 解决编码问题版
按顺序执行：日K线 → 周K线 → 月K线 → 日均线 → 周均线 → 月均线
"""

import sys
import os
import subprocess
import time
from datetime import datetime
import logging

# 设置logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

def setup_path():
    """设置Python路径"""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    return project_root

def print_header():
    """打印头部信息"""
    logger.info("=" * 80)
    logger.info("Baostock数据完整更新脚本")
    logger.info(f"开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"Python版本: {sys.version}")
    logger.info(f"工作目录: {os.getcwd()}")
    logger.info("=" * 80)

def run_command_simple(description, command, allow_failure=False):
    """运行命令（简单方式，避免编码问题）"""
    logger.info(f"{description}")
    logger.info(f"执行命令: {command}")
    
    start_time = time.time()
    
    try:
        # 直接运行命令，不捕获输出（让输出直接到控制台）
        result = subprocess.run(
            command,
            shell=True,
            # 不捕获输出，让输出直接显示在控制台
            # 这样可以避免编码问题
        )
        
        elapsed_time = time.time() - start_time
        
        if result.returncode == 0:
            logger.info(f"✓ {description} 完成 (用时: {elapsed_time:.1f}秒)")
            return True
        else:
            logger.error(f"✗ {description} 失败 (返回码: {result.returncode}, 用时: {elapsed_time:.1f}秒)")
            
            if allow_failure:
                logger.warning("此步骤允许失败，继续执行后续任务...")
                return True
            else:
                logger.error("此步骤不允许失败，停止执行!")
                return False
                
    except Exception as e:
        logger.error(f"执行过程中发生异常: {str(e)}")
        if allow_failure:
            logger.warning("此步骤允许失败，继续执行后续任务...")
            return True
        else:
            return False

def run_command_with_popen(description, command, allow_failure=False):
    """运行命令（使用Popen，处理编码问题）"""
    logger.info(f"{description}")
    logger.info(f"执行命令: {command}")
    
    start_time = time.time()
    
    try:
        # 使用Popen并指定编码
        process = subprocess.Popen(
            command,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
            universal_newlines=False,  # 不使用universal_newlines，手动处理编码
        )
        
        # 实时读取输出
        output_lines = []
        while True:
            # 读取原始字节
            output = process.stdout.readline()
            if output == b'' and process.poll() is not None:
                break
            if output:
                try:
                    # 尝试UTF-8解码
                    line = output.decode('utf-8').rstrip('\n')
                except UnicodeDecodeError:
                    try:
                        # 如果UTF-8失败，尝试GBK（Windows中文系统默认）
                        line = output.decode('gbk').rstrip('\n')
                    except UnicodeDecodeError:
                        # 如果都失败，使用错误替代字符
                        line = output.decode('utf-8', errors='replace').rstrip('\n')
                
                # 打印到控制台
                print(line)
                sys.stdout.flush()
                output_lines.append(line)
        
        # 获取返回码
        returncode = process.wait()
        
        elapsed_time = time.time() - start_time
        
        if returncode == 0:
            logger.info(f"✓ {description} 完成 (用时: {elapsed_time:.1f}秒)")
            return True
        else:
            logger.error(f"✗ {description} 失败 (返回码: {returncode}, 用时: {elapsed_time:.1f}秒)")
            
            if allow_failure:
                logger.warning("此步骤允许失败，继续执行后续任务...")
                return True
            else:
                logger.error("此步骤不允许失败，停止执行!")
                return False
                
    except Exception as e:
        logger.error(f"执行过程中发生异常: {str(e)}")
        if allow_failure:
            logger.warning("此步骤允许失败，继续执行后续任务...")
            return True
        else:
            return False

def main():
    """主函数"""
    # 设置路径
    project_root = setup_path()
    
    # 切换到项目根目录
    if os.getcwd() != project_root:
        logger.info(f"切换到项目根目录: {project_root}")
        os.chdir(project_root)
    
    # 打印头部信息
    print_header()
    
    # 获取当前日期作为结束日期
    today = datetime.now().strftime('%Y-%m-%d')
    
    # 定义更新任务
    tasks = [
        {
            "description": "[1/6] 更新日K线数据",
            "command": f"python scripts/download_kline.py --all-stocks --end-date {today} --frequency d --mode incremental",
            "allow_failure": False
        },
        {
            "description": "[2/6] 更新周K线数据",
            "command": f"python scripts/download_kline.py --all-stocks --end-date {today} --frequency w --mode incremental",
            "allow_failure": True
        },
        {
            "description": "[3/6] 更新月K线数据",
            "command": f"python scripts/download_kline.py --all-stocks --end-date {today} --frequency m --mode incremental",
            "allow_failure": True
        },
        {
            "description": "[4/6] 更新日K线均线指标",
            "command": "python scripts/update_indicators.py --frequency d --mode efficient",
            "allow_failure": True
        },
        {
            "description": "[5/6] 更新周K线均线指标",
            "command": "python scripts/update_indicators.py --frequency w --mode efficient",
            "allow_failure": True
        },
        {
            "description": "[6/6] 更新月K线均线指标",
            "command": "python scripts/update_indicators.py --frequency m --mode efficient",
            "allow_failure": True
        }
    ]
    
    # 执行所有任务
    failed_tasks = []
    
    for i, task in enumerate(tasks, 1):
        logger.info(f"\n任务 {i}/{len(tasks)}")
        success = run_command_with_popen(
            task["description"],
            task["command"],
            task["allow_failure"]
        )
        
        if not success:
            failed_tasks.append(task["description"])
        
        # 任务间短暂延迟
        if i < len(tasks):
            logger.info(f"等待3秒后继续下一个任务...")
            time.sleep(3)
    
    # 输出总结
    logger.info("\n" + "="*80)
    logger.info("更新任务总结")
    logger.info("="*80)
    logger.info(f"总任务数: {len(tasks)}")
    logger.info(f"成功任务数: {len(tasks) - len(failed_tasks)}")
    logger.info(f"失败任务数: {len(failed_tasks)}")
    
    if failed_tasks:
        logger.info("\n失败的任务:")
        for task in failed_tasks:
            logger.info(f"  - {task}")
        logger.info("\n注意：有些任务被设置为允许失败（如周K线、月K线可能没有新数据）")
    else:
        logger.info("\n✓ 所有任务均成功完成！")
    
    logger.info("="*80)
    
    if failed_tasks:
        sys.exit(1)
    else:
        sys.exit(0)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n用户中断了程序执行")
        sys.exit(1)
    except Exception as e:
        print(f"\n\n程序发生未预期的错误: {str(e)}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
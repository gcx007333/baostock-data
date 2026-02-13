#!/usr/bin/env python3
"""
安装脚本 - 用于设置项目环境
"""

import os
import sys
import subprocess
import platform

def check_python_version():
    """检查Python版本"""
    if sys.version_info < (3, 7):
        print("错误: 需要Python 3.7或更高版本")
        sys.exit(1)
    print(f"Python版本: {sys.version}")

def install_requirements():
    """安装依赖包"""
    print("安装依赖包...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])
        print("依赖包安装成功")
    except subprocess.CalledProcessError as e:
        print(f"安装依赖包失败: {e}")
        sys.exit(1)

def setup_directories():
    """创建必要的目录"""
    directories = [
        "data/database",
        "results/logs",
        "results/configs",
        "tests"
    ]
    
    for directory in directories:
        os.makedirs(directory, exist_ok=True)
        print(f"创建目录: {directory}")
    
    # 创建.gitkeep文件
    for directory in ["data/database", "results/logs", "results/configs"]:
        gitkeep = os.path.join(directory, ".gitkeep")
        if not os.path.exists(gitkeep):
            with open(gitkeep, "w") as f:
                f.write("")
    
    print("目录结构创建完成")

def main():
    """主安装函数"""
    print("=" * 50)
    print("Baostock Data Downloader 安装程序")
    print("=" * 50)
    
    # 检查Python版本
    check_python_version()
    
    # 安装依赖
    install_requirements()
    
    # 设置目录
    setup_directories()
    
    print("\n" + "=" * 50)
    print("安装完成！")
    print("\n使用方法:")
    print("  1. 更新股票基本信息:")
    print("     python scripts/download_kline.py --update-basic")
    print("  2. 下载单只股票数据:")
    print('     python scripts/download_kline.py --code sh.600000 --end-date "2024-12-31" --frequency d')
    print("  3. 下载所有股票数据:")
    print('     python scripts/download_kline.py --all-stocks --end-date "2024-12-31" --frequency d')
    print("=" * 50)

if __name__ == "__main__":
    main()
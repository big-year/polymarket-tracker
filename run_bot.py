"""
Polymarket 智能钱包追踪系统 - 主启动入口
============================================

功能:
  - 自动扫描 Polymarket 热门市场
  - 分析持仓者钱包，识别聪明钱
  - 通过 Telegram Bot 推送预警

使用方法:
  python run_bot.py

配置:
  请在 .env 文件中配置必要参数（参考 .env.example）
"""
import asyncio
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from src.bot.telegram_bot import main
from src.utils.logger import setup_logger


if __name__ == "__main__":
    # 初始化日志系统
    setup_logger()

    # 运行 Bot
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 再见！")

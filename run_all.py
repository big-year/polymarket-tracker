"""
统一启动脚本 - 同时运行 Bot 和 Web Dashboard
============================================

功能:
  - 启动 Telegram Bot (包含扫描器和监控器)
  - 启动 Web Dashboard (数据可视化)

使用方法:
  python run_all.py          # 同时运行 Bot 和 Web
  python run_all.py --bot    # 只运行 Bot
  python run_all.py --web    # 只运行 Web

配置:
  请在 .env 文件中配置必要参数（参考 .env.example）
"""
import asyncio
import sys
import argparse
from pathlib import Path
import threading

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from src.utils.logger import setup_logger, get_logger

logger = get_logger(__name__)


def run_web_server():
    """在单独线程中运行 Web 服务"""
    import uvicorn
    uvicorn.run(
        "src.web.app:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="warning"  # 减少日志输出
    )


async def run_bot_main():
    """运行 Bot 主函数"""
    from src.bot.telegram_bot import main
    await main()


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='Polymarket Smart Wallet Tracker')
    parser.add_argument('--bot', action='store_true', help='只运行 Telegram Bot')
    parser.add_argument('--web', action='store_true', help='只运行 Web Dashboard')
    args = parser.parse_args()

    setup_logger()

    print("\n" + "=" * 60)
    print("  Polymarket 智能钱包追踪系统")
    print("=" * 60)

    # 默认同时运行
    run_both = not args.bot and not args.web

    if args.web or run_both:
        print("\n  🌐 Web Dashboard: http://localhost:8000")

    if args.bot or run_both:
        print("  🤖 Telegram Bot: 启动中...")

    print("\n  按 Ctrl+C 停止所有服务\n")
    print("-" * 60 + "\n")

    try:
        if args.web and not args.bot:
            # 只运行 Web
            import uvicorn
            uvicorn.run(
                "src.web.app:app",
                host="0.0.0.0",
                port=8000,
                reload=False,
                log_level="info"
            )

        elif args.bot and not args.web:
            # 只运行 Bot
            asyncio.run(run_bot_main())

        else:
            # 同时运行 Bot 和 Web
            # Web 在单独线程中运行
            web_thread = threading.Thread(target=run_web_server, daemon=True)
            web_thread.start()

            # Bot 在主线程中运行
            asyncio.run(run_bot_main())

    except KeyboardInterrupt:
        print("\n\n👋 系统已停止！")


if __name__ == "__main__":
    main()

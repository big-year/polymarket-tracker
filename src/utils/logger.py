"""
日志工具模块
提供统一的日志格式和输出配置
"""
import sys
from loguru import logger
from config.settings import get_settings


def setup_logger():
    """
    配置日志系统
    - 控制台输出：简洁格式，带颜色
    - 文件输出：详细格式，每日轮转
    """
    settings = get_settings()

    # 移除默认处理器
    logger.remove()

    # 控制台输出 - 简洁格式
    logger.add(
        sys.stdout,
        level=settings.log_level,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | <level>{message}</level>",
        colorize=True,
        filter=lambda record: "sqlalchemy" not in record["name"]  # 过滤 SQLAlchemy 日志
    )

    # 文件输出 - 详细格式
    logger.add(
        "logs/app_{time:YYYY-MM-DD}.log",
        level="DEBUG",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
        rotation="00:00",  # 每天轮转
        retention="30 days",  # 保留30天
        compression="zip",  # 压缩旧日志
        encoding="utf-8",
    )

    # 禁用 SQLAlchemy 的控制台日志（太吵了）
    import logging
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    return logger


def get_logger(name: str = None):
    """获取 logger 实例"""
    if name:
        return logger.bind(name=name)
    return logger


# ==================== 美化输出工具 ====================

def print_banner():
    """打印启动横幅"""
    banner = """
╔═══════════════════════════════════════════════════════════════╗
║       🎯 Polymarket 智能钱包追踪系统 v1.0                      ║
║       Smart Wallet Tracker for Polymarket                     ║
╚═══════════════════════════════════════════════════════════════╝
"""
    print(banner)


def print_status(title: str, items: dict):
    """打印状态信息"""
    print(f"\n{'─' * 50}")
    print(f"  {title}")
    print(f"{'─' * 50}")
    for key, value in items.items():
        print(f"  • {key}: {value}")
    print(f"{'─' * 50}\n")


def print_scan_result(markets: int, wallets: int, alerts: int):
    """打印扫描结果"""
    print(f"""
┌──────────────────────────────────────┐
│           📊 扫描完成                 │
├──────────────────────────────────────┤
│  扫描市场:  {markets:>6} 个              │
│  分析钱包:  {wallets:>6} 个              │
│  生成预警:  {alerts:>6} 个              │
└──────────────────────────────────────┘
""")


def print_alert(level: int, wallet: str, market: str, score: float):
    """打印预警信息"""
    level_icons = {1: "🚨", 2: "⚠️", 3: "📢"}
    level_names = {1: "一级", 2: "二级", 3: "三级"}
    icon = level_icons.get(level, "📢")
    name = level_names.get(level, "三级")

    print(f"""
{icon} [{name}预警] 评分: {score:.1f}
   钱包: {wallet[:10]}...{wallet[-6:]}
   市场: {market[:40]}{'...' if len(market) > 40 else ''}
""")

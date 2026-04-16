"""
Web Dashboard 启动脚本
============================================

功能:
  - 启动 Web 数据可视化面板
  - 提供 REST API 接口
  - 实时显示钱包、预警、市场数据

使用方法:
  python run_web.py

访问地址:
  http://localhost:8000
"""
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

import uvicorn
from src.utils.logger import setup_logger, get_logger

logger = get_logger(__name__)


def run_web():
    """运行 Web Dashboard"""
    setup_logger()

    print("\n" + "=" * 50)
    print("  Polymarket Smart Wallet Tracker - Web Dashboard")
    print("=" * 50)
    print("\n  访问地址: http://localhost:8000")
    print("  按 Ctrl+C 停止服务\n")

    uvicorn.run(
        "src.web.app:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info"
    )


if __name__ == "__main__":
    try:
        run_web()
    except KeyboardInterrupt:
        print("\n\n👋 Web Dashboard 已停止！")

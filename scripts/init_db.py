"""
初始化数据库脚本
"""
import asyncio
import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.db.database import init_db, drop_db, engine
from src.utils.logger import setup_logger, get_logger

logger = get_logger(__name__)


async def main():
    setup_logger()

    # 检查命令行参数
    reset = "--reset" in sys.argv or "-r" in sys.argv

    if reset:
        print("⚠️  正在删除所有表...")
        await drop_db()
        print("✅ 表已删除")

    print("正在初始化数据库...")

    try:
        await init_db()
        print("✅ 数据库表创建成功!")

        # 显示创建的表
        from src.db.models import Base
        print("\n已创建的表:")
        for table_name in Base.metadata.tables.keys():
            print(f"  - {table_name}")

    except Exception as e:
        print(f"❌ 数据库初始化失败: {e}")
        print("\n💡 提示: 如果是索引/表已存在，可以使用 --reset 参数重置数据库")
        print("   python scripts/init_db.py --reset")
        raise


if __name__ == "__main__":
    asyncio.run(main())

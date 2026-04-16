"""
数据库迁移脚本 - 添加会员系统相关字段 + event_slug + 系统配置
运行: python scripts/migrate_membership.py
"""
import asyncio
import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from src.db.database import engine
from src.utils.logger import setup_logger, get_logger

setup_logger()
logger = get_logger(__name__)


async def migrate():
    """执行迁移"""
    async with engine.begin() as conn:
        # ==================== user_subscriptions 表 ====================

        # 检查并添加 member_level 列
        try:
            await conn.execute(text("""
                ALTER TABLE user_subscriptions
                ADD COLUMN IF NOT EXISTS member_level INTEGER DEFAULT 0
            """))
            logger.info("✅ 已添加 member_level 列")
        except Exception as e:
            logger.info(f"member_level 列可能已存在: {e}")

        # 检查并添加 member_expires 列
        try:
            await conn.execute(text("""
                ALTER TABLE user_subscriptions
                ADD COLUMN IF NOT EXISTS member_expires TIMESTAMP NULL
            """))
            logger.info("✅ 已添加 member_expires 列")
        except Exception as e:
            logger.info(f"member_expires 列可能已存在: {e}")

        # 检查并添加 daily_wallet_queries 列
        try:
            await conn.execute(text("""
                ALTER TABLE user_subscriptions
                ADD COLUMN IF NOT EXISTS daily_wallet_queries INTEGER DEFAULT 0
            """))
            logger.info("✅ 已添加 daily_wallet_queries 列")
        except Exception as e:
            logger.info(f"daily_wallet_queries 列可能已存在: {e}")

        # 检查并添加 daily_scan_count 列
        try:
            await conn.execute(text("""
                ALTER TABLE user_subscriptions
                ADD COLUMN IF NOT EXISTS daily_scan_count INTEGER DEFAULT 0
            """))
            logger.info("✅ 已添加 daily_scan_count 列")
        except Exception as e:
            logger.info(f"daily_scan_count 列可能已存在: {e}")

        # 检查并添加 last_usage_date 列
        try:
            await conn.execute(text("""
                ALTER TABLE user_subscriptions
                ADD COLUMN IF NOT EXISTS last_usage_date VARCHAR(10) NULL
            """))
            logger.info("✅ 已添加 last_usage_date 列")
        except Exception as e:
            logger.info(f"last_usage_date 列可能已存在: {e}")

        # 检查并添加 follow_min_amount 列 (用户关注钱包的交易阈值)
        try:
            await conn.execute(text("""
                ALTER TABLE user_subscriptions
                ADD COLUMN IF NOT EXISTS follow_min_amount FLOAT DEFAULT 0
            """))
            logger.info("✅ 已添加 follow_min_amount 列")
        except Exception as e:
            logger.info(f"follow_min_amount 列可能已存在: {e}")

        # ==================== markets 表 ====================

        # 检查并添加 event_slug 列 (用于正确的 Polymarket URL)
        try:
            await conn.execute(text("""
                ALTER TABLE markets
                ADD COLUMN IF NOT EXISTS event_slug VARCHAR(500) NULL
            """))
            logger.info("✅ 已添加 event_slug 列")
        except Exception as e:
            logger.info(f"event_slug 列可能已存在: {e}")

        # ==================== system_config 表 ====================

        # 创建系统配置表
        try:
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS system_config (
                    key VARCHAR(100) PRIMARY KEY,
                    value VARCHAR(500),
                    description VARCHAR(200) NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))
            logger.info("✅ 已创建 system_config 表")
        except Exception as e:
            logger.info(f"system_config 表可能已存在: {e}")

    logger.info("🎉 数据库迁移完成！")


if __name__ == "__main__":
    print("=" * 50)
    print("Polymarket 智能钱包追踪系统 - 数据库迁移")
    print("添加会员系统相关字段 + 系统配置表")
    print("=" * 50)

    asyncio.run(migrate())

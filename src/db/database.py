"""
数据库连接和会话管理
使用 SQLAlchemy 异步引擎连接 PostgreSQL
"""
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool
from contextlib import asynccontextmanager

from config.settings import get_settings
from src.db.models import Base
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

# 创建异步引擎（关闭 SQL echo，减少日志噪音）
engine = create_async_engine(
    settings.database_url,
    echo=False,  # 关闭 SQL 日志输出
    poolclass=NullPool,
)

# 创建异步会话工厂
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def init_db():
    """初始化数据库，创建所有表"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("数据库表创建完成")


async def drop_db():
    """删除所有表"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    logger.info("数据库表已删除")


@asynccontextmanager
async def get_session() -> AsyncSession:
    """获取数据库会话的上下文管理器"""
    session = async_session_factory()
    try:
        yield session
        # 只有在有待提交的更改时才提交
        if session.new or session.dirty or session.deleted:
            await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def get_db_session() -> AsyncSession:
    """获取数据库会话 (用于依赖注入)"""
    async with get_session() as session:
        yield session

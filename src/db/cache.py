"""
Redis 缓存管理
"""
import json
from typing import Optional, Any
from datetime import timedelta
import redis.asyncio as redis

from config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class RedisCache:
    """Redis 缓存客户端"""

    def __init__(self):
        self.redis: Optional[redis.Redis] = None

    async def connect(self):
        """连接 Redis"""
        try:
            self.redis = redis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True
            )
            await self.redis.ping()
            logger.info("Redis 连接成功")
            return True
        except Exception as e:
            logger.warning(f"Redis 连接失败: {e}")
            logger.warning("⚠️ Bot 将在无 Redis 缓存模式下运行（功能受限：无法缓存钱包数据、无法去重扫描）")
            self.redis = None
            return False

    def is_connected(self) -> bool:
        """检查 Redis 是否已连接"""
        return self.redis is not None

    async def disconnect(self):
        """断开 Redis 连接"""
        if self.redis:
            await self.redis.close()
            logger.info("Redis 连接已关闭")

    async def get(self, key: str) -> Optional[Any]:
        """获取缓存值"""
        if not self.redis:
            return None
        try:
            value = await self.redis.get(key)
            if value:
                return json.loads(value)
            return None
        except Exception as e:
            logger.warning(f"Redis 获取失败 {key}: {e}")
            return None

    async def set(
        self,
        key: str,
        value: Any,
        expire: int = 300  # 默认 5 分钟
    ) -> bool:
        """设置缓存值"""
        if not self.redis:
            return False
        try:
            await self.redis.set(
                key,
                json.dumps(value),
                ex=expire
            )
            return True
        except Exception as e:
            logger.warning(f"Redis 设置失败 {key}: {e}")
            return False

    async def delete(self, key: str) -> bool:
        """删除缓存"""
        if not self.redis:
            return False
        try:
            await self.redis.delete(key)
            return True
        except Exception as e:
            logger.warning(f"Redis 删除失败 {key}: {e}")
            return False

    async def exists(self, key: str) -> bool:
        """检查 key 是否存在"""
        if not self.redis:
            return False
        try:
            return await self.redis.exists(key) > 0
        except Exception:
            return False

    # ==================== 业务方法 ====================

    async def get_wallet_profile(self, address: str) -> Optional[dict]:
        """获取钱包档案缓存"""
        return await self.get(f"wallet:{address}")

    async def set_wallet_profile(self, address: str, profile: dict, expire: int = 300):
        """设置钱包档案缓存"""
        return await self.set(f"wallet:{address}", profile, expire)

    async def get_market_info(self, condition_id: str) -> Optional[dict]:
        """获取市场信息缓存"""
        return await self.get(f"market:{condition_id}")

    async def set_market_info(self, condition_id: str, info: dict, expire: int = 600):
        """设置市场信息缓存 (10分钟)"""
        return await self.set(f"market:{condition_id}", info, expire)

    async def add_scanned_wallet(self, address: str, expire: int = 3600):
        """标记钱包已扫描 (1小时内不重复扫描)"""
        return await self.set(f"scanned:{address}", 1, expire)

    async def is_wallet_scanned(self, address: str) -> bool:
        """检查钱包是否已扫描"""
        return await self.exists(f"scanned:{address}")

    async def add_to_alert_queue(self, alert: dict):
        """添加预警到队列"""
        if not self.redis:
            return False
        try:
            await self.redis.lpush("alert_queue", json.dumps(alert))
            return True
        except Exception as e:
            logger.warning(f"添加预警到队列失败: {e}")
            return False

    async def get_from_alert_queue(self) -> Optional[dict]:
        """从队列获取预警"""
        if not self.redis:
            return None
        try:
            value = await self.redis.rpop("alert_queue")
            if value:
                return json.loads(value)
            return None
        except Exception as e:
            logger.warning(f"获取预警队列失败: {e}")
            return None

    async def get_alert_queue_length(self) -> int:
        """获取预警队列长度"""
        if not self.redis:
            return 0
        try:
            return await self.redis.llen("alert_queue")
        except Exception:
            return 0

    # ==================== 聪明钱包监控方法 ====================

    async def get_wallet_last_check(self, address: str) -> Optional[int]:
        """获取钱包上次检查的最新交易时间戳"""
        result = await self.get(f"wallet_last_check:{address}")
        return result if result else None

    async def set_wallet_last_check(self, address: str, timestamp: int):
        """设置钱包最后检查的时间戳（7天过期）"""
        return await self.set(f"wallet_last_check:{address}", timestamp, expire=604800)


# 创建全局缓存实例
cache = RedisCache()

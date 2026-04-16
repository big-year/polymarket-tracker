"""
系统配置服务
管理动态配置的读取和更新
"""
from typing import Optional, Dict, Any
from sqlalchemy import select
from src.db.database import get_session
from src.db.models import SystemConfig
from src.utils.logger import get_logger

logger = get_logger(__name__)


# 默认配置值
DEFAULT_CONFIG = {
    # 聪明钱包监控阈值
    "smart_min_score": ("50", "聪明钱包最低评分"),
    "smart_min_amount": ("100", "聪明钱包最低交易额(USDC)"),

    # 预警推送阈值
    "alert_min_amount": ("500", "预警推送最低交易额(USDC)"),

    # 频道推送阈值
    "channel_min_score": ("50", "频道推送最低评分"),
    "channel_min_amount": ("100", "频道推送最低交易额(USDC)"),

    # ==================== 特惠配置 ====================
    "promo_enabled": ("false", "是否开启特惠活动"),
    "promo_vip_price": ("9.9", "VIP特惠价格"),
    "promo_pro_price": ("19.9", "Pro特惠价格"),
    "promo_vip_original": ("9.9", "VIP原价"),
    "promo_pro_original": ("19.9", "Pro原价"),
    "promo_title": ("限时特惠", "特惠活动标题"),
    "promo_end_date": ("", "特惠结束日期(YYYY-MM-DD)"),
}


class ConfigService:
    """系统配置服务"""

    _cache: Dict[str, str] = {}

    async def get(self, key: str, default: str = None) -> Optional[str]:
        """获取配置值"""
        # 先查缓存
        if key in self._cache:
            return self._cache[key]

        # 查数据库
        async with get_session() as session:
            result = await session.execute(
                select(SystemConfig).where(SystemConfig.key == key)
            )
            config = result.scalar_one_or_none()

            if config:
                self._cache[key] = config.value
                return config.value

        # 返回默认值
        if default is not None:
            return default
        if key in DEFAULT_CONFIG:
            return DEFAULT_CONFIG[key][0]
        return None

    async def get_int(self, key: str, default: int = 0) -> int:
        """获取整数配置值"""
        value = await self.get(key)
        try:
            return int(value) if value else default
        except ValueError:
            return default

    async def get_float(self, key: str, default: float = 0.0) -> float:
        """获取浮点数配置值"""
        value = await self.get(key)
        try:
            return float(value) if value else default
        except ValueError:
            return default

    async def get_bool(self, key: str, default: bool = False) -> bool:
        """获取布尔配置值"""
        value = await self.get(key)
        if value is None:
            return default
        return value.lower() in ("true", "1", "yes", "on")

    async def set(self, key: str, value: str, description: str = None) -> bool:
        """设置配置值"""
        async with get_session() as session:
            result = await session.execute(
                select(SystemConfig).where(SystemConfig.key == key)
            )
            config = result.scalar_one_or_none()

            if config:
                config.value = value
                if description:
                    config.description = description
            else:
                desc = description or (DEFAULT_CONFIG.get(key, (None, None))[1])
                config = SystemConfig(key=key, value=value, description=desc)
                session.add(config)

        # 更新缓存
        self._cache[key] = value
        logger.info(f"配置已更新: {key} = {value}")
        return True

    async def get_all(self) -> Dict[str, Dict[str, Any]]:
        """获取所有配置"""
        configs = {}

        async with get_session() as session:
            result = await session.execute(select(SystemConfig))
            db_configs = result.scalars().all()

            for config in db_configs:
                configs[config.key] = {
                    "value": config.value,
                    "description": config.description
                }

        # 补充默认值
        for key, (default_value, description) in DEFAULT_CONFIG.items():
            if key not in configs:
                configs[key] = {
                    "value": default_value,
                    "description": description
                }

        return configs

    async def init_defaults(self):
        """初始化默认配置"""
        async with get_session() as session:
            for key, (value, description) in DEFAULT_CONFIG.items():
                result = await session.execute(
                    select(SystemConfig).where(SystemConfig.key == key)
                )
                if not result.scalar_one_or_none():
                    config = SystemConfig(key=key, value=value, description=description)
                    session.add(config)

        logger.info("默认配置已初始化")

    def clear_cache(self):
        """清除缓存"""
        self._cache.clear()


# 全局配置服务实例
config_service = ConfigService()

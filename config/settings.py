"""
应用配置模块
"""
from pydantic_settings import BaseSettings
from typing import Optional
from functools import lru_cache


class Settings(BaseSettings):
    """应用配置"""

    # 应用基础配置
    app_name: str = "Polymarket Smart Wallet Tracker"
    debug: bool = True
    log_level: str = "INFO"

    # Polymarket API 配置
    gamma_api_url: str = "https://gamma-api.polymarket.com"
    clob_api_url: str = "https://clob.polymarket.com"
    data_api_url: str = "https://data-api.polymarket.com"
    ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    # 数据库配置
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/polymarket_tracker"
    redis_url: str = "redis://localhost:6379/0"

    # Telegram Bot 配置
    telegram_bot_token: Optional[str] = None
    telegram_admin_chat_id: Optional[str] = None
    telegram_channel_id: Optional[str] = None  # 频道 ID，用于推送聪明钱包交易

    # 监控配置
    scan_interval_seconds: int = 60  # 扫描间隔
    hot_markets_limit: int = 50  # 热门市场数量
    holders_limit: int = 100  # 每个市场获取的持有者数量

    # 预警阈值配置
    alert_level1_score: int = 80  # 一级预警分数阈值
    alert_level2_score: int = 60  # 二级预警分数阈值
    alert_level3_score: int = 50  # 三级预警分数阈值

    large_trade_threshold: float = 10000  # 大额交易阈值 (USDC)
    whale_trade_threshold: float = 50000  # 巨鲸交易阈值 (USDC)

    # 评分权重配置
    score_weight_freshness: float = 0.25  # 钱包新鲜度权重
    score_weight_focus: float = 0.20  # 市场专注度权重
    score_weight_trade_size: float = 0.15  # 交易规模权重
    score_weight_win_rate: float = 0.20  # 胜率权重
    score_weight_wc_tx: float = 0.15  # wc/tx比率权重
    score_weight_other: float = 0.05  # 其他因素权重

    # API 限流配置
    api_rate_limit: int = 10  # 每秒请求数
    api_retry_times: int = 3  # 重试次数
    api_retry_delay: float = 1.0  # 重试延迟(秒)

    # 调试输出配置
    show_scan_progress: bool = True  # 是否显示扫描进度（分析第几个钱包）

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache()
def get_settings() -> Settings:
    """获取配置单例"""
    return Settings()
